import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import Store
from telegram_channel import Telegram

class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.s=Store(Path(self.temp.name));self.t=Telegram(self.s)
        (self.s.root/'telegram-profile.json').write_text('{"id":123,"first_name":"Testbot"}')
    def tearDown(self):self.temp.cleanup()
    def draft(self):return self.t.prepare('Test',['111','222'],'Exacte gebruikerstekst')
    def test_preparing_never_sends_and_hash_freezes_the_preview(self):
        with patch.object(self.t,'api') as api:
            d=self.draft();api.assert_not_called()
        self.assertEqual([m['recipient'] for m in d['messages']],['111','222'])
        with self.assertRaises(ValueError):self.t.start(d['campaign']['id'],'gewijzigd')
        self.assertEqual(self.t.campaign(d['campaign']['id'])['campaign']['status'],'draft')
    def test_explicit_start_sends_exactly_the_prepared_message(self):
        d=self.draft();self.t.start(d['campaign']['id'],d['campaign']['preview_hash'])
        with patch.object(self.t,'api',return_value={'ok':True,'result':{'message_id':99}}) as api:
            self.t.step();api.assert_called_once_with('sendMessage',{'chat_id':'111','text':'Exacte gebruikerstekst'})
        self.assertEqual(self.t.campaign(d['campaign']['id'])['messages'][0]['status'],'sent')
    def test_unknown_delivery_pauses_without_automatic_retry(self):
        d=self.draft();self.t.start(d['campaign']['id'],d['campaign']['preview_hash'])
        with patch.object(self.t,'api',side_effect=ValueError('Unknown')) as api:
            self.t.step();self.t.step();self.assertEqual(api.call_count,1)
        self.assertEqual(self.t.campaign(d['campaign']['id'])['campaign']['status'],'paused')
        self.assertEqual(self.t.campaign(d['campaign']['id'])['messages'][0]['status'],'unknown')
    def test_rate_limit_stops_the_entire_list(self):
        d=self.draft();self.t.start(d['campaign']['id'],d['campaign']['preview_hash'])
        with patch.object(self.t,'api',return_value={'ok':False,'error_code':429,'description':'Wacht','parameters':{'retry_after':30}}) as api:
            self.t.step();self.t.step();self.assertEqual(api.call_count,1)
        self.assertIn('30',self.t.campaign(d['campaign']['id'])['campaign']['error'])
    def test_restart_preserves_unknown_status(self):
        d=self.draft();self.t.start(d['campaign']['id'],d['campaign']['preview_hash'])
        with self.s.db() as c:c.execute("UPDATE telegram_messages SET status='sending' WHERE id=?",(d['messages'][0]['id'],))
        self.t.recover();self.assertEqual(self.t.campaign(d['campaign']['id'])['campaign']['status'],'paused')
    def test_changed_bot_cannot_send_an_old_preview(self):
        d=self.draft();(self.s.root/'telegram-profile.json').write_text('{"id":456}')
        with self.assertRaises(ValueError):self.t.start(d['campaign']['id'],d['campaign']['preview_hash'])

if __name__=='__main__':unittest.main()
