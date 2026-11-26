"""Bot messaging: frozen previews, explicit start, and no blind retries."""
import hashlib
import hmac
import json
import os
import time
import uuid
import urllib.error
import urllib.request
from pathlib import Path

class Telegram:
    def __init__(self,store):
        self.s=store
        with store.db() as c:c.executescript('''
        CREATE TABLE IF NOT EXISTS telegram_campaigns(id TEXT PRIMARY KEY,name TEXT NOT NULL,bot_id TEXT NOT NULL,preview_hash TEXT NOT NULL,status TEXT NOT NULL,created REAL NOT NULL,error TEXT);
        CREATE TABLE IF NOT EXISTS telegram_messages(id TEXT PRIMARY KEY,campaign_id TEXT NOT NULL,recipient TEXT NOT NULL,text TEXT NOT NULL,status TEXT NOT NULL,message_id TEXT,error TEXT,updated REAL NOT NULL);
        ''')
    def token(self):
        p=self.s.root/'telegram-secret.json'
        return os.environ.get('TELEGRAM_BOT_TOKEN') or (json.loads(p.read_text()).get('token','') if p.exists() else '')
    def api(self,method,payload=None):
        if method not in ['getMe','sendMessage']:raise ValueError('Onbekende Telegram-actie')
        token=self.token()
        if not token:raise ValueError('Voeg eerst je eigen botsleutel lokaal toe')
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        req=urllib.request.Request('https://api.telegram.org/bot'+token+'/'+method,data=json.dumps(payload or {}).encode(),headers={'Content-Type':'application/json'})
        try:
            with urllib.request.build_opener(NoRedirect).open(req,timeout=20) as r:return json.load(r)
        except urllib.error.HTTPError as exc:
            try:return json.loads(exc.read(50000))
            except Exception:return {'ok':False,'error_code':exc.code,'description':'Telegram-verzoek geweigerd'}
        except Exception:raise ValueError('Verzendstatus onbekend door een verbindingsfout. Niet automatisch opnieuw versturen.') from None
    def status(self):
        p=self.s.root/'telegram-profile.json'
        return {'configured':bool(self.token()),'profile':json.loads(p.read_text()) if p.exists() else None}
    def connect(self,token):
        token=str(token).strip()
        if not 20<len(token)<300 or ':' not in token or any(c.isspace() for c in token):raise ValueError('Ongeldige botsleutel')
        if os.environ.get('TELEGRAM_BOT_TOKEN'):raise ValueError('De botsleutel wordt op de server beheerd')
        path=self.s.root/'telegram-secret.json';previous=path.read_bytes() if path.exists() else None
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,'w') as f:json.dump({'token':token},f)
        try:
            response=self.api('getMe')
            if not response.get('ok') or not response.get('result',{}).get('is_bot'):raise ValueError('Telegram kon deze bot niet bevestigen')
            profile={k:response['result'].get(k) for k in ['id','first_name','username']}
            (self.s.root/'telegram-profile.json').write_text(json.dumps(profile))
            return profile
        except BaseException:
            if previous is None:path.unlink(missing_ok=True)
            else:path.write_bytes(previous)
            raise
    def prepare(self,name,recipients,text):
        uid=lambda:uuid.uuid4().hex
        profile=self.status()['profile']
        if not profile:raise ValueError('Sluit eerst je eigen bot aan')
        if not isinstance(text,str) or not 1<=len(text)<=4096:raise ValueError('Geef een bericht van 1 tot 4096 tekens')
        if not isinstance(recipients,list) or not 1<=len(recipients)<=1000:raise ValueError('Geef 1 tot 1000 zelf gekozen chat-ID’s of kanaalnamen')
        people=[str(x).strip() for x in recipients]
        if any(not x or len(x)>100 for x in people):raise ValueError('Ongeldige ontvanger')
        if len(set(people))!=len(people):raise ValueError('Er staan dubbele ontvangers in de lijst')
        frozen=json.dumps({'bot_id':str(profile['id']),'recipients':people,'text':text},ensure_ascii=False,sort_keys=True)
        digest=hashlib.sha256(frozen.encode()).hexdigest();cid=uid()
        with self.s.db() as c:
            c.execute('INSERT INTO telegram_campaigns VALUES(?,?,?,?,?,?,?)',(cid,str(name)[:120] or 'Nieuwe verzendlijst',str(profile['id']),digest,'draft',time.time(),None))
            for person in people:c.execute('INSERT INTO telegram_messages VALUES(?,?,?,?,?,?,?,?)',(uid(),cid,person,text,'pending',None,None,time.time()))
        return self.campaign(cid)
    def campaign(self,cid):
        return {'campaign':self.s.one('SELECT * FROM telegram_campaigns WHERE id=?',(cid,)),'messages':self.s.rows('SELECT * FROM telegram_messages WHERE campaign_id=? ORDER BY rowid',(cid,))}
    def start(self,cid,digest):
        row=self.campaign(cid)['campaign'];profile=self.status()['profile']
        if row['status']!='draft':raise ValueError('Maak een nieuw voorbeeld voordat je opnieuw verstuurt')
        if not profile or str(profile['id'])!=row['bot_id']:raise ValueError('De aangesloten bot is gewijzigd; maak opnieuw een voorbeeld')
        if not hmac.compare_digest(row['preview_hash'],str(digest)):raise ValueError('Het berichtvoorbeeld is gewijzigd')
        with self.s.db() as c:c.execute("UPDATE telegram_campaigns SET status='queued',error=NULL WHERE id=? AND status='draft'",(cid,))
    def recover(self):
        with self.s.db() as c:
            c.execute("UPDATE telegram_campaigns SET status='paused',error='Verzendstatus onbekend na herstart; controleer Telegram voor hervatten.' WHERE id IN (SELECT campaign_id FROM telegram_messages WHERE status='sending')")
            c.execute("UPDATE telegram_messages SET status='unknown' WHERE status='sending'")
    def step(self):
        rows=self.s.rows("SELECT m.*,c.bot_id FROM telegram_messages m JOIN telegram_campaigns c ON c.id=m.campaign_id WHERE m.status='pending' AND c.status='queued' ORDER BY c.created,m.rowid LIMIT 1")
        if not rows:return
        m=rows[0];profile=self.status()['profile']
        if not profile or str(profile['id'])!=m['bot_id']:
            with self.s.db() as c:c.execute("UPDATE telegram_campaigns SET status='paused',error='De aangesloten bot is gewijzigd.' WHERE id=?",(m['campaign_id'],))
            return
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute("UPDATE telegram_messages SET status='sending',updated=? WHERE id=? AND status='pending'",(time.time(),m['id'])).rowcount:return
        try:
            result=self.api('sendMessage',{'chat_id':m['recipient'],'text':m['text']})
            if not result.get('ok'):
                reason=str(result.get('description','Telegram weigerde het bericht'))[:1000]
                retry=result.get('parameters',{}).get('retry_after')
                if retry:reason+=' Wacht minimaal '+str(retry)+' seconden. De lijst is gepauzeerd.'
                with self.s.db() as c:
                    c.execute("UPDATE telegram_messages SET status='failed',error=?,updated=? WHERE id=?",(reason,time.time(),m['id']))
                    c.execute("UPDATE telegram_campaigns SET status='paused',error=? WHERE id=?",(reason,m['campaign_id']))
                return
            with self.s.db() as c:
                c.execute("UPDATE telegram_messages SET status='sent',message_id=?,updated=? WHERE id=?",(str(result['result']['message_id']),time.time(),m['id']))
                pending=c.execute("SELECT 1 FROM telegram_messages WHERE campaign_id=? AND status!='sent'",(m['campaign_id'],)).fetchone()
                if not pending:c.execute("UPDATE telegram_campaigns SET status='done' WHERE id=?",(m['campaign_id'],))
        except Exception:
            with self.s.db() as c:
                c.execute("UPDATE telegram_messages SET status='unknown',error='Status onbekend; controleer Telegram',updated=? WHERE id=?",(time.time(),m['id']))
                c.execute("UPDATE telegram_campaigns SET status='paused',error='Status onbekend; niet automatisch opnieuw versturen.' WHERE id=?",(m['campaign_id'],))
