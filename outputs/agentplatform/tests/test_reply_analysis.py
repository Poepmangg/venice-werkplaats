from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from reply_analysis import VeniceReplyAnalyzer,redacted_context


class AnalysisTests(unittest.TestCase):
    def test_context_preserves_speakers_but_removes_credentials_and_link_tokens(self):
        now=datetime.now(timezone.utc)
        messages=[SimpleNamespace(id=1,out=True,date=now,raw_text='How can I register?'),SimpleNamespace(id=2,out=False,date=now,raw_text='https://example.com/invite/private-test-token?secret=test-only'),SimpleNamespace(id=3,out=False,date=now,raw_text='密码: test-only-password')]
        context=redacted_context(messages,now.timestamp()-1)
        self.assertEqual(context[0]['speaker'],'seller')
        self.assertNotIn('private-test-token',str(context));self.assertNotIn('test-only-password',str(context))
        self.assertIn('example.com',context[1]['text'])
    def test_only_configured_venice_route_receives_relevant_context(self):
        calls=[]
        class Provider:
            def spec(self,model):self.model=model;return (1,2)
            def raw(self,path,body):
                calls.append((path,body));return {'usage':{'prompt_tokens':100,'completion_tokens':100},'choices':[{'message':{'content':json.dumps({'action':'custom','confidence':0.98,'summary_nl':'Testvraag','latest_question_nl':'Aansluiten?','reason_nl':'Geen prijs gevraagd','draft_zh':'可以说明接入方式吗？'})}}]}
        store=SimpleNamespace(settings=lambda:{'planner':'test-venice-model','telegram_reply_ai_daily_budget':5})
        with tempfile.TemporaryDirectory() as tmp:
            analyzer=VeniceReplyAnalyzer(Path(tmp),Provider(),store)
            report=analyzer.analyze([{'speaker':'other_person','text':'Not the price; how do I connect?'}],{'stage':'platform','count':1,'platform_known':True,'used_templates':['price'],'conversation_memory':{'summary':'Platform eerder besproken'}},{'templates':{'platform':'Test template'}})
        self.assertEqual(report['action'],'custom')
        self.assertEqual(calls[0][0],'/chat/completions')
        self.assertEqual(calls[0][1]['model'],'test-venice-model')
        self.assertEqual(calls[0][1]['venice_parameters']['enable_web_search'],'off')
        self.assertIn('Not the price',calls[0][1]['messages'][1]['content'])
        payload=json.loads(calls[0][1]['messages'][1]['content'])
        self.assertTrue(payload['platform_already_known'])
        self.assertEqual(payload['already_used_templates'],['price'])
        self.assertEqual(payload['previous_conversation_notes_unverified']['summary'],'Platform eerder besproken')


if __name__=='__main__':unittest.main()
