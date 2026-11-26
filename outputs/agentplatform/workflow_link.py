"""Status and contact-list bridge to an already configured Telegram workflow.

The existing workflow owns its credentials, session, delivery history and stops.
This bridge never exports credentials and offers no send or resume operation.
"""
import json
import os
from pathlib import Path
import subprocess


class WorkflowLink:
    def __init__(self, root):
        self.config = Path(root) / 'telegram-workflow-link.json'

    def configured(self):
        return self.config.is_file()

    def run(self,operation,payload=None):
        if not self.configured():
            raise ValueError('Er is nog geen bestaande Telegram-workflow aangesloten')
        config = json.loads(self.config.read_text())
        python = Path(config['python'])
        module_dir = Path(config['module_dir'])
        if not python.is_file() or not (module_dir / 'workflow.py').is_file():
            raise ValueError('De bestaande Telegram-workflow is niet beschikbaar op deze computer')
        try:
            result = subprocess.run(
                [str(python), '-I', str(Path(__file__).resolve()), operation, str(module_dir)],
                env={k: v for k, v in os.environ.items() if k in ('PATH', 'HOME', 'LANG', 'LC_ALL')},
                input=json.dumps(payload) if payload is not None else None,
                capture_output=True, text=True, timeout=30, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError('De bestaande Telegram-workflow kon niet worden gecontroleerd. Probeer later opnieuw.') from None
        if result.returncode:
            raise ValueError('De bestaande Telegram-workflow kon niet worden gecontroleerd. Er is niets hervat.')
        try:
            data = json.loads(result.stdout)
            if data.get('connected') and str(data['account_id']) != str(config['expected_id']):
                raise ValueError('De bestaande koppeling hoort bij een ander Telegram-account. Er is niets overgenomen.')
            return data
        except (KeyError, json.JSONDecodeError):
            raise ValueError('De bestaande koppeling gaf geen geldige accountstatus terug') from None

    def status(self):return self.run('--status')
    def campaign(self):return self.run('--campaign-status')
    def append_contacts(self,recipients):return self.run('--append-contacts',recipients)


def probe(module_dir):
    import asyncio
    import sys
    import time
    sys.path.insert(0, str(Path(module_dir).resolve()))
    from workflow import Workflow

    workflow = Workflow()
    data = asyncio.run(workflow.account_status())
    result = {k: data.get(k) for k in ('connected', 'account_id', 'username', 'name')}
    if not result['connected']:
        return result
    with workflow.db() as db:
        restriction = db.execute('SELECT blocked_until,needs_review FROM account_limits WHERE account_id=?', (result['account_id'],)).fetchone()
        uncertain = db.execute("SELECT COUNT(*) FROM messages m JOIN batches b ON b.id=m.batch_id WHERE b.account_id=? AND m.state IN ('sending','unknown')", (result['account_id'],)).fetchone()[0]
    result['paused'] = bool(uncertain or restriction and (restriction['needs_review'] or restriction['blocked_until'] > time.time()))
    return result


def campaign_operation(module_dir,operation):
    import fcntl
    import sys
    sys.path.insert(0,str(Path(module_dir).resolve()))
    import campaign
    from workflow import Workflow
    if not campaign.STATE.exists():raise ValueError('Geen bestaande campagne')
    with (campaign.STATE.parent/'campaign.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        data=json.loads(campaign.STATE.read_text())
        if operation=='--append-contacts':
            return campaign.append_contacts(data,json.load(sys.stdin))
        result=campaign.reconcile(data,Workflow())
        return {'summary':result,'contacts':[{k:r.get(k) for k in ('recipient','state','source_row')} for r in data['records']]}


if __name__ == '__main__':
    import sys
    if len(sys.argv) != 3 or sys.argv[1] not in ('--status','--campaign-status','--append-contacts'):
        raise SystemExit(2)
    try:
        result=probe(sys.argv[2]) if sys.argv[1]=='--status' else campaign_operation(sys.argv[2],sys.argv[1])
        print(json.dumps(result, ensure_ascii=False))
    except Exception:
        # Never expose exception details, session data, paths or provider output.
        raise SystemExit(1) from None
