import concurrent.futures
import importlib.util
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('workspace_app',Path(__file__).resolve().parents[1]/'app.py')
app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        app.STOP.clear()
        self.tmp=tempfile.TemporaryDirectory()
        self.s=app.Store(Path(self.tmp.name))
        self.pid=self.s.rows('SELECT id FROM projects')[0]['id']
        self.tid=self.s.add_task(self.pid,'Onderzoek een onderwerp en schrijf een rapport.',team=3,budget=1)
    def tearDown(self): self.tmp.cleanup()
    def test_file_access_stays_within_the_task(self):
        e=app.Engine(self.s,None)
        for path in ['../secret','/etc/passwd','../../context/current.md']:
            with self.assertRaises(ValueError):e.path(self.tid,path)
        other=self.s.add_task(self.pid,'Andere opdracht')
        e.tools(other,'write_file',{'path':'private.txt','content':'ander projectresultaat'})
        with self.assertRaises(ValueError):e.path(self.tid,'../../'+other+'/results/private.txt')
        e.tools(self.tid,'write_file',{'path':'rapport.txt','content':'v1'})
        e.tools(self.tid,'write_file',{'path':'rapport.txt','content':'v2'})
        self.assertEqual(e.tools(self.tid,'read_file',{'path':'rapport.txt'}),'v2')
        self.assertTrue(list(e.workroot(self.tid).parent.joinpath('versions').iterdir()))
    def test_learning_improves_memory_without_rewriting_user_rules(self):
        original=self.s.context(self.pid)['content']
        e=app.Engine(self.s,None)
        notes=[{'text':'Gebruik broncontrole bij dit onderwerp.','evidence':'Opdrachtresultaat '+self.tid}]
        e.learn(self.tid,notes);e.learn(self.tid,notes)
        self.assertEqual(self.s.context(self.pid)['content'],original)
        self.assertIn('Gebruik broncontrole',self.s.bundle(self.pid))
        self.assertIn('werkhypothesen',self.s.bundle(self.pid))
        self.assertEqual(len(self.s.rows('SELECT * FROM suggestions')),1)
        activity=json.loads((self.s.root/'projects'/self.pid/'context/activity.json').read_text())
        self.assertEqual(len(activity),1)
        self.s.set_context(self.pid,'Nieuwe vaste regel','Gebruikerscorrectie')
        self.assertEqual(self.s.context(self.pid)['content'],'Nieuwe vaste regel')
        self.assertEqual(len(self.s.rows('SELECT * FROM contexts')),2)
    def test_interrupted_work_is_resumed_and_potential_cost_is_retained(self):
        self.s.state(self.tid,'working')
        with self.s.db() as c:c.execute('UPDATE tasks SET reserved=.25 WHERE id=?',(self.tid,))
        self.s.recover();t=self.s.task(self.tid)
        self.assertEqual(t['status'],'queued');self.assertEqual(t['cost'],.25);self.assertEqual(t['reserved'],0)
        self.s.recover();self.assertEqual(self.s.task(self.tid)['cost'],.25)
    def test_unapproved_or_non_tool_models_are_rejected(self):
        v=app.Venice(self.s)
        with self.assertRaises(ValueError):v.spec('unapproved-provider-model')
        with patch.object(v,'models',return_value={app.MODELS[0]:{'model_spec':{'uncensored':False}}}):
            with self.assertRaises(ValueError):v.spec(app.MODELS[0])
        with patch.object(v,'models',return_value={app.MODELS[0]:{'model_spec':{'uncensored':True,'capabilities':{'supportsFunctionCalling':False}}}}):
            with self.assertRaises(ValueError):v.spec(app.MODELS[0],True)
    def test_concurrent_calls_cannot_bypass_token_budget(self):
        v=app.Venice(self.s)
        with self.s.db() as c:c.execute('UPDATE tasks SET budget=.05 WHERE id=?',(self.tid,))
        with patch.object(v,'spec',return_value=[100,100]),patch.object(v,'raw') as raw:
            with self.assertRaises(ValueError):v.call(self.tid,app.MODELS[0],[{'role':'user','content':'hello'}],max_tokens=8000)
            raw.assert_not_called()
        with self.s.db() as c:c.execute('UPDATE tasks SET budget=.5 WHERE id=?',(self.tid,))
        def backend(*args):
            return {'usage':{'prompt_tokens':100,'completion_tokens':100},'choices':[{'message':{'role':'assistant','content':'ok'}}]}
        with patch.object(v,'spec',return_value=[100,100]),patch.object(v,'raw',side_effect=backend):
            def run(_):
                try:v.call(self.tid,app.MODELS[0],[{'role':'user','content':'hello'}],max_tokens=100);return True
                except ValueError:return False
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool: list(pool.map(run,range(20)))
        t=self.s.task(self.tid);self.assertLessEqual(t['cost']+t['reserved'],t['budget']+.000001)
    def test_invalid_budget_and_team_size_are_rejected(self):
        for budget in [float('nan'),float('inf'),-1]:
            with self.assertRaises(ValueError):self.s.add_task(self.pid,'Werk',budget=budget)
        for team in [0,13]:
            with self.assertRaises(ValueError):self.s.add_task(self.pid,'Werk',team=team)
    def test_history_pages_retain_more_than_one_hundred_tasks_without_duplicates(self):
        with self.s.db() as c:
            c.executemany('INSERT INTO tasks(id,project_id,prompt,status,team_limit,budget,created,updated) VALUES(?,?,?,?,?,?,?,?)',[(f'history-{i:04}',self.pid,'Opdracht','done',1,1,100,100) for i in range(235)])
        seen=[];cursor=None
        while True:
            page=self.s.tasks_page(self.pid,cursor,40)
            seen.extend(t['id'] for t in page['tasks'])
            if not page['has_more']:break
            cursor=page['next']
        self.assertEqual(len(seen),236)
        self.assertEqual(len(set(seen)),236)
        for cursor in ['invalid','[1]','["nan","test"]']:
            with self.assertRaises(ValueError):self.s.tasks_page(self.pid,cursor)
    def test_external_action_is_queued_and_never_executed(self):
        e=app.Engine(self.s,None)
        result=e.tools(self.tid,'request_approval',{'action':'send','details':'Verstuur een concept'})
        self.assertFalse(result['executed']);self.assertFalse(result['integration_available'])
        self.assertEqual(self.s.rows('SELECT * FROM approvals')[0]['status'],'pending')
        with self.assertRaises(ValueError):e.tools(self.tid,'execute_shell',{'command':'anything'})
    def test_team_dependencies_and_review_complete_end_to_end(self):
        s=self.s;tid=self.tid
        class FakeVenice:
            def call(self,_tid,model,messages,tools=None,**kwargs):
                if 'uitvoerbaar teamplan' in messages[0]['content']:
                    data={'agents':[{'role':'Onderzoeker','assignment':'Verzamel bronnen','depends_on':[]},{'role':'Schrijver','assignment':'Schrijf op basis van het onderzoek','depends_on':[0]}]}
                    return {'role':'assistant','content':json.dumps(data)}
                if tools:
                    payload=json.loads(messages[1]['content'])
                    if 'Schrijf op basis' in payload['jouw_deel']:
                        assert payload['voorwerk'][0]['output']=='Bronnen verzameld'
                        return {'role':'assistant','content':'Rapport geschreven'}
                    return {'role':'assistant','content':'Bronnen verzameld'}
                return {'role':'assistant','content':json.dumps({'answer':'Het gecontroleerde rapport','learnings':[{'text':'Controleer bronnen','evidence':'Teamresultaat'}]})}
        e=app.Engine(s,FakeVenice());e.run(tid)
        self.assertEqual(s.task(tid)['status'],'done')
        self.assertEqual(s.task(tid)['answer'],'Het gecontroleerde rapport')
        self.assertEqual([x['status'] for x in s.rows('SELECT * FROM agents')],['done','done'])
        self.assertIn('Controleer bronnen',s.bundle(self.pid))
    def test_production_requires_password(self):
        with patch.dict(app.os.environ,{'PLATFORM_PASSWORD':''}):
            with self.assertRaises(ValueError):app.Server(('127.0.0.1',0),self.s,None,dev=False)
    def test_review_receives_actual_browser_evidence_separate_from_agent_claims(self):
        received=[]
        class FakeVenice:
            def call(inner,_tid,model,messages,tools=None,**kwargs):
                if 'uitvoerbaar teamplan' in messages[0]['content']:
                    return {'role':'assistant','content':json.dumps({'agents':[{'role':'Browserbeheerder','assignment':'Lees de testpagina','depends_on':[]}]})}
                if tools:
                    if not any(m['role']=='tool' for m in messages):
                        return {'role':'assistant','content':None,'tool_calls':[{'id':'test-call','type':'function','function':{'name':'browseros_call','arguments':json.dumps({'tool':'read','arguments':{'page':2}})}}]}
                    return {'role':'assistant','content':'Agentclaim met afwijkende tekst'}
                evidence=json.loads(messages[1]['content'])['browsercontroles']
                received.extend(evidence)
                return {'role':'assistant','content':json.dumps({'answer':'Gecontroleerd resultaat','learnings':[]})}
        e=app.Engine(self.s,FakeVenice())
        with patch.object(e.browser,'call',return_value={'content':[{'text':'Werkelijk gelezen testinhoud'}]}):e.run(self.tid)
        self.assertEqual(self.s.task(self.tid)['status'],'done')
        self.assertEqual(received[0]['tool'],'read')
        self.assertIn('Werkelijk gelezen testinhoud',received[0]['response'])
        self.assertNotIn('Agentclaim',received[0]['response'])
    def test_specialists_keep_memory_and_are_scoped_per_project(self):
        a=self.s.specialist(self.pid,'Onderzoeker','Controleer bronnen')
        again=self.s.specialist(self.pid,'Onderzoeker','Overschrijf mij niet')
        self.assertEqual(a['id'],again['id'])
        self.assertEqual(again['instructions'],'Controleer bronnen')
        self.s.remember_agent(a['id'],self.tid,'Een eerder deelresultaat')
        self.assertIn('Een eerder deelresultaat',self.s.agent_memory(a['id']))
        other=app.uid()
        with self.s.db() as c:c.execute('INSERT INTO projects VALUES(?,?,?)',(other,'Ander project',0))
        self.s.set_context(other,'Andere context','Nieuw project')
        b=self.s.specialist(other,'Onderzoeker','Andere afspraken')
        self.assertNotEqual(a['id'],b['id'])
        self.assertNotIn('Een eerder deelresultaat',self.s.agent_memory(b['id']))
    def test_farm_runs_two_jobs_in_parallel_and_keeps_the_rest_queued(self):
        self.s.add_task(self.pid,'Tweede opdracht')
        third=self.s.add_task(self.pid,'Derde opdracht')
        started=threading.Event();release=threading.Event();lock=threading.Lock();seen=[]
        class FakeVenice:
            def key(self):return 'test-only'
        e=app.Engine(self.s,FakeVenice())
        def run(tid):
            with lock:
                seen.append(tid)
                if len(seen)==2:started.set()
            release.wait(5)
            self.s.state(tid,'done')
        with patch.object(e,'run',side_effect=run):
            thread=threading.Thread(target=e.loop)
            thread.start()
            try:
                self.assertTrue(started.wait(4),'Opdrachten werden niet gelijktijdig gestart')
                self.assertEqual(len(seen),2)
                self.assertEqual(self.s.task(third)['status'],'queued')
            finally:
                app.STOP.set();release.set();thread.join(5);app.STOP.clear()
    def test_context_retrieval_selects_relevant_sources_and_keeps_versions(self):
        wanted=self.s.document(self.pid,'sources','Telegram-handleiding','Telegram bot groepen kanalen berichten','https://core.telegram.org/bots')
        other=self.s.document(self.pid,'sources','Recept','Aardappels koken en groenten snijden','Gebruiker')
        self.s.document(self.pid,'rules','Privacy','Bewaar toestemming en bronnen','Gebruiker')
        selected=self.s.selected_context(self.pid,'Telegram berichten voorbereiden')
        self.assertIn(wanted,[x['id'] for x in selected]);self.assertNotIn(other,[x['id'] for x in selected])
        self.assertTrue(any(x['kind']=='rules' for x in selected))
        self.s.document(self.pid,'sources','Telegram-handleiding','Gecorrigeerde bron','Nieuwe bron',wanted)
        self.assertEqual(len(self.s.rows('SELECT * FROM document_versions WHERE document_id=?',(wanted,))),2)

if __name__=='__main__':unittest.main()
