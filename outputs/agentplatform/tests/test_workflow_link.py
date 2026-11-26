import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from workflow_link import WorkflowLink


class WorkflowLinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.module=self.root/'existing';self.module.mkdir()
        (self.module/'workflow.py').write_text('# Test-only placeholder')
        self.link=WorkflowLink(self.root)
        self.link.config.write_text(json.dumps({'python':sys.executable,'module_dir':str(self.module),'expected_id':'7654321'}))

    def tearDown(self):self.tmp.cleanup()

    def test_only_status_operation_and_identity_are_accepted(self):
        response=SimpleNamespace(returncode=0,stdout=json.dumps({'connected':True,'account_id':7654321,'paused':True}))
        with patch('workflow_link.subprocess.run',return_value=response) as run:
            self.assertTrue(self.link.status()['paused'])
        args,kwargs=run.call_args
        self.assertEqual(args[0][-2:],["--status",str(self.module)])
        self.assertFalse(kwargs.get('shell',False))
        self.assertNotIn('VENICE_API_KEY',kwargs['env'])
        response.stdout=json.dumps({'connected':True,'account_id':9999999,'paused':False})
        with patch('workflow_link.subprocess.run',return_value=response):
            with self.assertRaises(ValueError):self.link.status()

    def test_provider_errors_are_not_exposed(self):
        response=SimpleNamespace(returncode=1,stdout='private test fixture',stderr='private error fixture')
        with patch('workflow_link.subprocess.run',return_value=response):
            with self.assertRaises(ValueError) as error:self.link.status()
        self.assertNotIn('private',str(error.exception))

    def test_missing_local_workflow_does_not_report_a_live_connection(self):
        (self.module/'workflow.py').unlink()
        with patch('workflow_link.subprocess.run') as run:
            with self.assertRaises(ValueError):self.link.status()
            run.assert_not_called()


if __name__=='__main__':unittest.main()
