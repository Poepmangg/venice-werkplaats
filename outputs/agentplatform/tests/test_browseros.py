import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from browseros import BrowserOS,LocalMCP,endpoint,page_url,safe_result


class BrowserOSTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.store=SimpleNamespace(root=self.root,rows=lambda sql:[])
    def tearDown(self):self.tmp.cleanup()
    def test_only_explicit_local_mcp_endpoints_are_accepted(self):
        self.assertEqual(endpoint('http://127.0.0.1:9010/mcp'),'http://127.0.0.1:9010/mcp')
        for url in ['https://example.com/mcp','http://127.0.0.1.evil.com:9010/mcp','http://user:password@localhost:9010/mcp','http://127.0.0.1:9010/mcp?token=abc','http://localhost/mcp']:
            with self.assertRaises(ValueError):endpoint(url)
    def test_sensitive_invitation_or_credential_urls_require_human_handoff(self):
        page_url('https://example.com/pricing');page_url('about:blank')
        for url in ['javascript:alert(1)','file:///etc/passwd','https://user:password@example.com','https://example.com/invite?token=test-only']:
            with self.assertRaises(ValueError):page_url(url)
    def test_empty_sse_keepalive_does_not_break_initialize(self):
        class Response:
            status=200
            headers={'Content-Type':'text/event-stream','Mcp-Session-Id':'test-only-session'}
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def __iter__(self):return iter([b'data: \n',b'id: 0\n',b'\n',b'data: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n'])
        client=LocalMCP('http://127.0.0.1:9010/mcp')
        client.opener=SimpleNamespace(open=lambda request,timeout:Response())
        self.assertEqual(client.rpc('initialize'),{'ok':True})
        self.assertEqual(client.session,'test-only-session')
    def test_wrong_server_identity_is_not_accepted(self):
        client=LocalMCP('http://127.0.0.1:9010/mcp')
        with patch.object(client,'rpc',return_value={'serverInfo':{'name':'other'}}):
            with self.assertRaises(ValueError):client.connect()
        self.assertFalse(client.tools)
    def test_page_secrets_and_personal_links_are_removed_before_review(self):
        data={'content':[{'text':'Example Domain\npassword: fake-test-only\nhttps://example.com/invite?token=private-test-only'}]}
        text=safe_result(data)['content'][0]['text']
        self.assertIn('Example Domain',text)
        self.assertNotIn('fake-test-only',text)
        self.assertNotIn('private-test-only',text)
    def test_manager_catalog_and_per_task_limits_exclude_unapproved_actions(self):
        calls=[]
        class Client:
            def __init__(self,url):
                self.url=url;self.server={'name':'browseros-neo','version':'test'}
                self.tools={name:{'name':name,'inputSchema':{'type':'object','properties':{'session':{'type':'string'},'action':{'enum':['list','new','close']}}}} for name in ['tabs','snapshot','read','run','act','credentials']}
            def connect(self):pass
            def rpc(self,*args,**kwargs):return {}
            def call(self,name,args):calls.append((name,args));return {'content':[]}
        with patch('browseros.LocalMCP',Client):
            browser=BrowserOS(self.store)
            browser.configure('http://127.0.0.1:9010/mcp')
            self.assertTrue(browser.status()['connected'])
            names={t['name'] for t in browser.catalog('task')['tools']}
            self.assertEqual(names,{'tabs','snapshot','read'})
            with self.assertRaises(ValueError):browser.call('task','tabs',{'action':'new','url':'https://example.com'})
            browser.call('task','tabs',{'action':'list'})
            for i in range(5):browser.call('task','tabs',{'action':'new','url':'https://example.com'})
            with self.assertRaises(ValueError):browser.call('task','tabs',{'action':'new','url':'https://example.com'})
            for tool,args in [('run',{'code':'unsafe'}),('act',{'kind':'click'}),('credentials',{}),('tabs',{'action':'close','page':1}),('read',{'page':1,'session':'another-task'})]:
                with self.assertRaises(ValueError):browser.call('task',tool,args)
            browser.call('other-task','tabs',{'action':'list'})
            self.assertEqual(sum(name=='tabs' and args['action']=='new' for name,args in calls),5)


if __name__=='__main__':unittest.main()
