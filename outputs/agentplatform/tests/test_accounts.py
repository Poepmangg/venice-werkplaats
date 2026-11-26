import tempfile
import asyncio
import json
import stat
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import Store
from telegram_accounts import Accounts

class AccountTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name));self.a=Accounts(self.s)
        with self.s.db() as c:
            for aid in ['account-a','account-b']:
                c.execute('INSERT INTO telegram_accounts VALUES(?,?,?,?,?,?,?,?)',(aid,aid,'123'+aid,None,'Testpersoon','connected',None,0))
    def tearDown(self):self.a.close();self.tmp.cleanup()
    def test_account_and_text_are_frozen_in_the_preview(self):
        d=self.a.prepare_account('account-a','Test',['@gekozen'],'Exacte tekst')
        self.assertEqual(d['campaign']['bot_id'],'account-a')
        with self.assertRaises(ValueError):self.a.start(d['campaign']['id'],'andere-hash')
        self.assertEqual(self.a.campaign(d['campaign']['id'])['campaign']['status'],'draft')
    def test_personal_account_batch_has_an_explicit_upper_bound(self):
        with self.assertRaises(ValueError):self.a.prepare_account('account-a','Te groot',[str(x) for x in range(21)],'Tekst')
    def test_limit_on_one_account_does_not_switch_to_another(self):
        d=self.a.prepare_account('account-a','Test',['@gekozen'],'Exacte tekst')
        self.a.start(d['campaign']['id'],d['campaign']['preview_hash'])
        with self.s.db() as c:c.execute("UPDATE telegram_accounts SET status='limited' WHERE id='account-a'")
        with patch.object(self.a,'client') as client:self.a.step();client.assert_not_called()
        self.assertEqual(self.a.campaign(d['campaign']['id'])['campaign']['status'],'paused')
        self.assertEqual(self.a.campaign(d['campaign']['id'])['campaign']['bot_id'],'account-a')
    def test_one_explicit_delivery_uses_only_its_own_account(self):
        d=self.a.prepare_account('account-b','Test',['@gekozen'],'Exacte tekst')
        self.a.start(d['campaign']['id'],d['campaign']['preview_hash']);calls=[]
        class Client:
            async def is_user_authorized(self):return True
            async def send_message(self,recipient,text,**kwargs):calls.append((recipient,text));return SimpleNamespace(id=321)
        async def client(aid):
            self.assertEqual(aid,'account-b');return Client()
        with patch.object(self.a,'client',side_effect=client):self.a.step()
        self.assertEqual(calls,[('@gekozen','Exacte tekst')])
        self.assertEqual(self.a.campaign(d['campaign']['id'])['campaign']['status'],'done')
    def test_restart_does_not_mark_sessions_live_without_checking(self):
        self.a.recover();self.assertEqual({a['status'] for a in self.a.status()['accounts']},{'session_saved'})
    def test_account_inventory_has_no_fixed_product_cap(self):
        with self.s.db() as c:
            c.executemany('INSERT INTO telegram_accounts VALUES(?,?,?,?,?,?,?,?)',[(f'additional-{i}',f'Account {i}',str(1000+i),None,None,'session_saved',None,i) for i in range(150)])
        self.assertEqual(len(self.a.status()['accounts']),152)
    def test_explicit_peerflood_is_failed_and_pauses_without_another_account(self):
        from telethon import errors
        d=self.a.prepare_account('account-a','Test',['@gekozen'],'Exacte tekst')
        self.a.start(d['campaign']['id'],d['campaign']['preview_hash'])
        calls=[]
        class Client:
            async def is_user_authorized(self):return True
            async def send_message(self,*args,**kwargs):raise errors.PeerFloodError(request=None)
        async def client(aid):calls.append(aid);return Client()
        with patch.object(self.a,'client',side_effect=client):self.a.step();self.a.step()
        report=self.a.campaign(d['campaign']['id'])
        self.assertEqual(calls,['account-a'])
        self.assertEqual(report['campaign']['status'],'paused')
        self.assertEqual(report['messages'][0]['status'],'failed')
        self.assertEqual(self.s.one("SELECT status FROM telegram_accounts WHERE id='account-a'")['status'],'limited')
    def test_connection_check_confirms_identity_without_sending_or_clearing_limits(self):
        class Client:
            async def is_user_authorized(self):return True
            async def get_me(self):return SimpleNamespace(id='123account-a',bot=False,username=None,first_name='Test',last_name=None)
        async def client(aid):return Client()
        with patch.object(self.a,'client',side_effect=client):
            self.a.update('account-a','session_saved')
            self.assertTrue(self.a.check_account('account-a')['connected'])
            self.a.update('account-a','limited',error='Bestaande stop')
            checked=self.a.check_account('account-a')
            self.assertEqual(checked['status'],'limited')
            self.assertFalse(checked['send_tested'])
            self.assertEqual(self.s.one("SELECT error FROM telegram_accounts WHERE id='account-a'")['error'],'Bestaande stop')
    def test_connection_check_rejects_wrong_identity_and_expired_session(self):
        class Client:
            authorized=True
            async def is_user_authorized(self):return self.authorized
            async def get_me(self):return SimpleNamespace(id=999,bot=False)
        instance=Client()
        async def client(aid):return instance
        with patch.object(self.a,'client',side_effect=client):
            with self.assertRaises(ValueError):self.a.check_account('account-a')
            self.assertEqual(self.s.one("SELECT telegram_id FROM telegram_accounts WHERE id='account-a'")['telegram_id'],'123account-a')
            instance.authorized=False
            self.assertFalse(self.a.check_account('account-a')['connected'])
            self.assertEqual(self.s.one("SELECT status FROM telegram_accounts WHERE id='account-a'")['status'],'login_required')
    def test_existing_account_login_keeps_codes_local_and_uses_own_session(self):
        parent=self
        class Client:
            async def is_user_authorized(self):return False
            async def send_code_request(self,phone):return SimpleNamespace(phone_code_hash='test-hash')
            async def sign_in(self,**kwargs):parent.assertEqual(kwargs['code'],'test-code')
            async def get_me(self):return SimpleNamespace(id=987654,bot=False,username='test_user',first_name='Test',last_name=None)
        async def client(aid):return Client()
        with patch.object(self.a,'client',side_effect=client):
            flow=self.a.begin('Mijn derde account','+31000000000')
            self.assertEqual(flow['status'],'code_needed')
            self.assertNotIn('hash',flow)
            done=self.a.confirm(flow['id'],'test-code')
            self.assertEqual(done['status'],'connected')
        row=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(flow['id'],))
        self.assertEqual(row['label'],'Mijn derde account')
        self.assertNotIn('test-code',str(row));self.assertNotIn('test-hash',str(row))
    def test_real_telethon_login_follows_dc_redirect_without_delivery_retries(self):
        from telethon import TelegramClient, errors
        from telethon.sessions import MemorySession
        from telethon.tl import types
        client=TelegramClient(MemorySession(),12345,'a'*32,request_retries=0,
                              connection_retries=0,flood_sleep_threshold=0,raise_last_call_error=True)
        requests=[]
        def send(request,**kwargs):
            requests.append(request)
            result=asyncio.get_running_loop().create_future()
            if len(requests)==1:result.set_exception(errors.PhoneMigrateError(request=request,capture=4))
            else:result.set_result(types.auth.SentCode(types.auth.SentCodeTypeApp(5),'test-only-hash'))
            return result
        async def switch(dc):client.session.set_dc(dc,'test-only',443)
        client._sender=SimpleNamespace(send=send)
        client._switch_dc=AsyncMock(side_effect=switch)
        client.is_user_authorized=AsyncMock(return_value=False)
        with patch.object(self.a,'client',new=AsyncMock(return_value=client)):
            flow=self.a.begin('Mijn derde account','+31000000000')
        self.assertEqual(flow['status'],'code_needed')
        self.assertEqual(len(requests),2)
        client._switch_dc.assert_awaited_once_with(4)
        self.assertEqual(client._request_retries,0)
        self.assertEqual(self.a.pending[flow['id']]['hash'],'test-only-hash')
        self.assertNotIn('test-only-hash',str(self.a.status()))
    def test_login_migration_is_bounded_and_requires_completed_dc_switch(self):
        from telethon import errors
        for dc,expected_calls in [(2,1),(4,3)]:
            with self.subTest(dc=dc):
                client=SimpleNamespace(session=SimpleNamespace(dc_id=dc))
                operation=AsyncMock(side_effect=errors.PhoneMigrateError(request=None,capture=4))
                with self.assertRaises(errors.PhoneMigrateError):
                    self.a.call(self.a.login_request(client,operation))
                self.assertEqual(operation.await_count,expected_calls)
    def test_login_does_not_repeat_unknown_errors_or_telegram_limits(self):
        from telethon import errors
        for error in [OSError('connection lost'),errors.FloodWaitError(request=None,capture=60),errors.PeerFloodError(request=None)]:
            with self.subTest(error=type(error).__name__):
                operation=AsyncMock(side_effect=error)
                with self.assertRaises(type(error)):
                    self.a.call(self.a.login_request(SimpleNamespace(),operation))
                operation.assert_awaited_once()
    def test_login_confirmation_can_follow_migration_and_then_request_2fa(self):
        from telethon import errors
        import time
        self.a.pending['account-a']={'phone':'+31000000000','hash':'test-only','created':time.time()}
        client=SimpleNamespace(session=SimpleNamespace(dc_id=4),sign_in=AsyncMock(side_effect=[
            errors.UserMigrateError(request=None,capture=4),errors.SessionPasswordNeededError(request=None)]))
        with patch.object(self.a,'client',new=AsyncMock(return_value=client)):
            flow=self.a.confirm('account-a','test-code')
        self.assertEqual(flow['status'],'password_needed')
        self.assertEqual(client.sign_in.await_count,2)
        self.assertIn('account-a',self.a.pending)
    def test_expired_login_needs_a_new_local_login(self):
        self.a.pending['account-a']={'phone':'+31000000000','hash':'test','created':0}
        with self.assertRaises(ValueError):self.a.confirm('account-a','test-code')
    def test_existing_account_card_is_reused_during_local_login(self):
        with self.s.db() as c:c.execute("UPDATE telegram_accounts SET status='login_required' WHERE id='account-a'")
        class Client:
            async def is_user_authorized(self):return False
            async def send_code_request(self,phone):return SimpleNamespace(phone_code_hash='test-hash')
        async def client(aid):return Client()
        with patch.object(self.a,'client',side_effect=client):flow=self.a.begin('Account A','+31000000000','account-a')
        self.assertEqual(flow['id'],'account-a')
        self.assertEqual(len(self.a.status()['accounts']),2)
    def test_different_telegram_identity_cannot_replace_existing_account(self):
        class Client:
            async def get_me(self):return SimpleNamespace(id=999,bot=False)
        with self.assertRaises(ValueError):self.a.call(self.a.accepted('account-a',Client()))
        self.assertEqual(self.s.one("SELECT telegram_id FROM telegram_accounts WHERE id='account-a'")['telegram_id'],'123account-a')
    def test_remove_requires_explicit_confirmation(self):
        with self.assertRaises(ValueError):self.a.remove('account-a')
        self.assertEqual(len(self.a.status()['accounts']),2)
    def test_remove_disconnects_only_selected_session_and_blocks_its_queue(self):
        d=self.a.prepare_account('account-a','Test',['@gekozen'],'Exacte tekst')
        self.a.start(d['campaign']['id'],d['campaign']['preview_hash'])
        sessions=self.s.root/'telegram-sessions';sessions.mkdir()
        for suffix in ['.session','.session-journal','.session-wal','.session-shm']:(sessions/('account-a'+suffix)).write_text('test-only')
        (sessions/'account-b.session').write_text('keep')
        applications=self.s.root/'telegram-applications';applications.mkdir()
        (applications/'account-a.json').write_text('test-only')
        (applications/'account-b.json').write_text('keep')
        calls=[]
        class Session:
            def close(self):calls.append('closed')
        class Client:
            session=Session()
            async def disconnect(self):calls.append('disconnected')
        self.a.clients['account-a']=Client();self.a.pending['account-a']={'hash':'test-only'}
        self.a.remove('account-a',True)
        self.assertEqual(calls,['disconnected','closed'])
        self.assertNotIn('account-a',self.a.clients);self.assertNotIn('account-a',self.a.pending)
        self.assertEqual([a['id'] for a in self.a.status()['accounts']],['account-b'])
        self.assertFalse(any(sessions.glob('account-a*')))
        self.assertEqual((sessions/'account-b.session').read_text(),'keep')
        self.assertFalse((applications/'account-a.json').exists())
        self.assertEqual((applications/'account-b.json').read_text(),'keep')
        self.assertEqual(self.a.campaign(d['campaign']['id'])['campaign']['status'],'paused')
        with patch.object(self.a,'client') as client:self.a.step();client.assert_not_called()
        with self.assertRaises(ValueError):self.a.start(d['campaign']['id'],d['campaign']['preview_hash'])
    def test_removed_account_is_idempotent_and_cannot_resume_old_login(self):
        self.a.remove('account-a',True);self.a.remove('account-a',True)
        with self.assertRaises(ValueError):self.a.confirm('account-a','test-only')
        with self.assertRaises(ValueError):self.a.begin('Account A','+31000000000','account-a')
        self.assertEqual(self.s.one("SELECT status FROM telegram_accounts WHERE id='account-a'")['status'],'removed')
    def test_failed_disconnect_keeps_session_and_blocks_account(self):
        sessions=self.s.root/'telegram-sessions';sessions.mkdir();(sessions/'account-a.session').write_text('keep-until-cleanup')
        class Client:
            async def disconnect(self):raise OSError('test-only failure')
        self.a.clients['account-a']=Client()
        with self.assertRaises(ValueError):self.a.remove('account-a',True)
        self.assertEqual(self.s.one("SELECT status FROM telegram_accounts WHERE id='account-a'")['status'],'remove_failed')
        self.assertTrue((sessions/'account-a.session').exists())
        self.a.clients.clear()
    def test_remove_rejects_paths_outside_session_directory(self):
        with self.assertRaises(ValueError):self.a.remove('../outside',True)
        self.assertEqual(len(self.a.status()['accounts']),2)
    def test_applications_are_private_and_scoped_to_one_account(self):
        with patch('telegram_accounts.TelegramClient',object()):
            self.a.application(12345,'a'*32)
            self.a.application(67890,'b'*32,'account-b')
        default=self.s.root/'telegram-application.json';own=self.a.application_path('account-b')
        self.assertEqual(json.loads(default.read_text())['api_id'],12345)
        self.assertEqual(json.loads(own.read_text())['api_id'],67890)
        self.assertEqual(stat.S_IMODE(own.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(own.parent.stat().st_mode),0o700)
        accounts={x['id']:x for x in self.a.status()['accounts']}
        self.assertEqual(accounts['account-a']['application_source'],'default')
        self.assertEqual(accounts['account-b']['application_source'],'own')
        self.assertNotIn('b'*32,str(self.a.status()))
    def test_client_uses_own_application_then_legacy_default(self):
        calls=[]
        class Client:
            def __init__(self,session,api_id,api_hash,**kwargs):calls.append((Path(session).name,api_id,api_hash))
            def is_connected(self):return True
            async def disconnect(self):pass
        with patch('telegram_accounts.TelegramClient',Client):
            self.a.application(12345,'a'*32)
            self.a.application(67890,'b'*32,'account-b')
            self.a.call(self.a.client('account-a'));self.a.call(self.a.client('account-b'))
        self.assertEqual(calls,[('account-a',12345,'a'*32),('account-b',67890,'b'*32)])
    def test_application_change_disconnects_only_selected_client(self):
        calls=[]
        class Session:
            def close(self):calls.append('closed')
        class Client:
            session=Session()
            async def disconnect(self):calls.append('disconnected')
        self.a.clients['account-a']=Client();self.a.clients['account-b']=Client()
        with patch('telegram_accounts.TelegramClient',object()):self.a.application(12345,'a'*32,'account-a')
        self.assertEqual(calls,['disconnected','closed'])
        self.assertNotIn('account-a',self.a.clients)
        self.assertIn('account-b',self.a.clients)
        self.assertEqual(self.s.one("SELECT status FROM telegram_accounts WHERE id='account-a'")['status'],'session_saved')
    def test_application_change_cannot_interrupt_login_or_approved_queue(self):
        with patch('telegram_accounts.TelegramClient',object()):
            self.a.pending['account-a']={'hash':'test-only'}
            with self.assertRaises(ValueError):self.a.application(12345,'a'*32,'account-a')
            self.a.pending.clear()
            d=self.a.prepare_account('account-a','Test',['@chosen'],'Test only')
            self.a.start(d['campaign']['id'],d['campaign']['preview_hash'])
            with self.assertRaises(ValueError):self.a.application(12345,'a'*32,'account-a')
        self.assertFalse(self.a.application_path('account-a').exists())
    def test_application_change_cannot_bypass_a_limit_or_restore_removed_account(self):
        with self.s.db() as c:c.execute("UPDATE telegram_accounts SET status='limited' WHERE id='account-a'")
        self.a.remove('account-b',True)
        with patch('telegram_accounts.TelegramClient',object()):
            for aid in ['account-a','account-b','../outside','unknown']:
                with self.assertRaises(ValueError):self.a.application(12345,'a'*32,aid)
        self.assertFalse(self.a.application_path('account-a').exists())
    def test_own_application_works_without_a_default(self):
        with patch('telegram_accounts.TelegramClient',object()):self.a.application(12345,'a'*32,'account-b')
        status=self.a.status();accounts={x['id']:x for x in status['accounts']}
        self.assertFalse(status['application_configured'])
        self.assertFalse(accounts['account-a']['application_configured'])
        self.assertTrue(accounts['account-b']['application_configured'])
    def test_existing_workflow_keeps_its_identity_and_pause(self):
        data={'connected':True,'account_id':7654321,'name':'Tegridy','username':None,'paused':True}
        with patch.object(self.a.workflow,'status',return_value=data):linked=self.a.link_workflow()
        self.assertEqual(linked['status'],'workflow_paused')
        row=next(a for a in self.a.status()['accounts'] if a['id']==linked['id'])
        self.assertEqual(row['telegram_id'],'7654321')
        self.assertEqual(row['connection_type'],'workflow')
        self.assertEqual(row['application_source'],'workflow')
        self.assertGreater(row['connection_checked'],0)
        self.assertFalse(self.a.application_path(linked['id']).exists())
        self.assertFalse((self.s.root/'telegram-sessions').exists())
        with self.assertRaises(ValueError):self.a.prepare_account(linked['id'],'Test',['@chosen'],'Test only')
        with self.assertRaises(ValueError):self.a.begin('Test','+31000000000',linked['id'])
        with self.assertRaises(ValueError):self.a.call(self.a.client(linked['id']))
    def test_outreach_changes_are_draft_only_and_cannot_change_account_stop(self):
        self.a.update('account-a','limited',error='Test-only pause')
        result=self.a.save_outreach('中文测试','10:00')
        self.assertEqual(result['plan']['status'],'awaiting_approval')
        self.assertEqual(result['plan']['daily_limit'],20)
        self.assertEqual(result['plan']['min_interval_seconds'],60)
        self.assertEqual(self.s.one("SELECT status FROM telegram_accounts WHERE id='account-a'")['status'],'limited')
        for value in ['25:00','10:70','bad']:
            with self.assertRaises(ValueError):self.a.save_outreach('Test',value)
        with patch.object(self.a.workflow,'append_contacts') as add:
            with self.assertRaises(ValueError):self.a.append_outreach_contacts(['not-a-handle'])
            add.assert_not_called()
    def test_existing_workflow_never_silently_changes_account(self):
        with patch.object(self.a.workflow,'status',return_value={'connected':True,'account_id':7654321,'paused':False}):linked=self.a.link_workflow()
        with patch.object(self.a.workflow,'status',return_value={'connected':True,'account_id':9999999,'paused':False}):
            with self.assertRaises(ValueError):self.a.check_workflow(linked['id'])
        row=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(linked['id'],))
        self.assertEqual(row['telegram_id'],'7654321')
        self.assertEqual(row['status'],'workflow_offline')
    def test_reply_approval_requires_exact_preview_and_changes_invalidate_it(self):
        self.a.save_outreach('Test-only outreach')
        rules=self.a.reply_flow()['policy']
        self.assertFalse(rules['approved'])
        with self.assertRaises(ValueError):self.a.approve_reply_flow(rules['hash'])
        with self.assertRaises(ValueError):self.a.approve_reply_flow('wrong',True)
        self.assertFalse(self.a.approve_reply_flow(rules['hash'],True)['scheduler_active'])
        self.assertTrue(self.a.reply_flow()['policy']['approved'])
        self.a.save_outreach('Changed test-only outreach')
        self.assertFalse(self.a.reply_flow()['policy']['approved'])
    def test_removing_workflow_reference_does_not_touch_its_session_or_other_accounts(self):
        with patch.object(self.a.workflow,'status',return_value={'connected':True,'account_id':7654321,'paused':True}):linked=self.a.link_workflow()
        sessions=self.s.root/'telegram-sessions';sessions.mkdir()
        marker=sessions/(linked['id']+'.session');marker.write_text('test-only-external-owned-file')
        self.a.remove(linked['id'],True)
        self.assertTrue(marker.exists())
        self.assertEqual(len(self.a.status()['accounts']),2)
        with patch.object(self.a.workflow,'status') as check:
            with self.assertRaises(ValueError):self.a.check_workflow(linked['id'])
            check.assert_not_called()

if __name__=='__main__':unittest.main()
