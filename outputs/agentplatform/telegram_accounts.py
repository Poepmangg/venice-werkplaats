"""Separate sessions for the owner's existing accounts. No account rotation."""
import asyncio
import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import functools
import threading
import time
import uuid
from pathlib import Path
from telegram_channel import Telegram
from workflow_link import WorkflowLink
from reply_flow import policy as reply_policy, ReplyState

AWS_DRAFT=('AWS Bedrock Claude keys, Fable 5.2 and Mythos 5.2, 13k RPM, 4M ITPM each, '
           '40% of AWS list. Interested?')

try:
    from telethon import TelegramClient,errors
except ImportError:
    TelegramClient=None;errors=None

def private_json(path,data):
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:json.dump(data,f)
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)

def account_operation(fn):
    @functools.wraps(fn)
    def serialized(self,*args,**kwargs):
        with self.account_ops:return fn(self,*args,**kwargs)
    return serialized

class Accounts(Telegram):
    def __init__(self,store):
        super().__init__(store)
        self.account_ops=threading.RLock()
        self.workflow=WorkflowLink(store.root)
        self.outreach_cache=None;self.outreach_cached_at=0
        with store.db() as c:
            c.execute('CREATE TABLE IF NOT EXISTS telegram_accounts(id TEXT PRIMARY KEY,label TEXT NOT NULL,telegram_id TEXT,username TEXT,name TEXT,status TEXT NOT NULL,error TEXT,created REAL NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS telegram_workflow_links(account_id TEXT PRIMARY KEY,telegram_id TEXT NOT NULL,checked REAL NOT NULL)')
        self.loop=asyncio.new_event_loop();self.clients={};self.pending={}
        self.thread=threading.Thread(target=self.loop.run_forever,daemon=True);self.thread.start()
    def close(self):
        async def stop():
            for c in self.clients.values():await c.disconnect()
        try:self.call(stop())
        except Exception:pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=2)
        if not self.thread.is_alive():self.loop.close()
    def call(self,coro):
        f=asyncio.run_coroutine_threadsafe(coro,self.loop)
        try:return f.result(timeout=30)
        except concurrent.futures.TimeoutError:
            f.cancel();raise ValueError('Telegram antwoordt niet. De status moet worden gecontroleerd voordat je opnieuw probeert.') from None
    def status(self):
        default=(self.s.root/'telegram-application.json').exists()
        accounts=self.s.rows("SELECT * FROM telegram_accounts WHERE status!='removed' ORDER BY created")
        links={row['account_id']:row for row in self.s.rows('SELECT * FROM telegram_workflow_links')}
        for a in accounts:
            if a['id'] in links:
                a.update(connection_type='workflow',application_configured=True,application_source='workflow',connection_checked=links[a['id']]['checked'])
                continue
            own=self.application_path(a['id']).exists()
            a['connection_type']='local'
            a['application_configured']=own or default
            a['application_source']='own' if own else 'default' if default else None
        return {'available':TelegramClient is not None,'application_configured':default,'workflow_available':self.workflow.configured(),
                'accounts':accounts}
    def workflow_account(self,aid):
        return bool(self.s.rows('SELECT account_id FROM telegram_workflow_links WHERE account_id=?',(aid,)))
    def outreach(self):
        path=self.s.root/'telegram-outreach-plan.json'
        plan=json.loads(path.read_text()) if path.exists() else {'message':AWS_DRAFT,'send_at':'10:00','daily_limit':20,'min_interval_seconds':60,'timezone':'Europe/Amsterdam','status':'awaiting_approval','sender':'Tegridy','price_included':False}
        source=None;error=None
        if self.workflow.configured():
            try:
                if self.outreach_cache is None or time.time()-self.outreach_cached_at>30:
                    self.outreach_cache=self.workflow.campaign();self.outreach_cached_at=time.time()
                source=self.outreach_cache
            except ValueError as exc:error=str(exc)
        return {'plan':plan,'source':source,'source_error':error,'configured':self.workflow.configured()}
    @account_operation
    def save_outreach(self,message,send_at='10:00'):
        if not isinstance(message,str) or not 1<=len(message)<=4096:raise ValueError('Geef een bericht van maximaal 4096 tekens')
        if not isinstance(send_at,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',send_at):raise ValueError('Geef een geldige dagelijkse starttijd')
        plan={'message':message,'send_at':send_at,'daily_limit':20,'min_interval_seconds':60,'timezone':'Europe/Amsterdam','status':'awaiting_approval','sender':'Tegridy','price_included':False,'updated':time.time()}
        private_json(self.s.root/'telegram-outreach-plan.json',plan)
        return {'ok':True,'plan':plan}
    @account_operation
    def append_outreach_contacts(self,recipients):
        if not isinstance(recipients,list) or not 1<=len(recipients)<=500 or any(not isinstance(r,str) or not re.fullmatch(r'@[A-Za-z][A-Za-z0-9_]{3,31}',r.strip()) for r in recipients):raise ValueError('Geef 1 tot 500 eigen Telegram-gebruikersnamen met @')
        result=self.workflow.append_contacts(recipients)
        self.outreach_cache=None
        return result
    def reply_flow(self):
        if not (self.s.root/'telegram-outreach-plan.json').exists():return {'configured':False}
        replies=ReplyState(self.s.root)
        return {'configured':True,'policy':reply_policy(self.s.root),'activity':replies.summary(),'accesses':replies.accesses()}
    @account_operation
    def approve_reply_flow(self,digest,confirmed=False):
        if confirmed is not True:raise ValueError('Bevestig eerst deze exacte vervolgteksten en ontvangersgroep')
        rules=reply_policy(self.s.root)
        if not isinstance(digest,str) or not hmac.compare_digest(digest,rules['hash']):raise ValueError('De tekst of instellingen zijn gewijzigd. Bekijk opnieuw het volledige voorbeeld.')
        private_json(self.s.root/'telegram-reply-approval.json',{'hash':rules['hash'],'approved_at':time.time()})
        return {'ok':True,'approved':True,'scheduler_active':False}
    @account_operation
    def link_workflow(self):
        data=self.workflow.status()
        if not data.get('connected'):raise ValueError('De bestaande Telegram-workflow is niet aangemeld')
        telegram_id=str(data['account_id'])
        existing=self.s.rows("SELECT id FROM telegram_accounts WHERE telegram_id=? AND status!='removed'",(telegram_id,))
        if existing:
            aid=existing[0]['id']
            if not self.workflow_account(aid):raise ValueError('Verwijder eerst de mislukte lokale koppeling voor dit account')
        else:
            aid=uuid.uuid4().hex
            with self.s.db() as c:
                c.execute('INSERT INTO telegram_accounts VALUES(?,?,?,?,?,?,?,?)',(aid,'Tegridy AI',telegram_id,None,None,'workflow_offline',None,time.time()))
                c.execute('INSERT INTO telegram_workflow_links VALUES(?,?,?)',(aid,telegram_id,0))
        return self.record_workflow_status(aid,data)
    def record_workflow_status(self,aid,data):
        row=self.s.one('SELECT * FROM telegram_workflow_links WHERE account_id=?',(aid,))
        if not data.get('connected') or str(data.get('account_id'))!=row['telegram_id']:
            self.update(aid,'workflow_offline',error='De bestaande koppeling kon niet als dit account worden bevestigd. Er is niets hervat.')
            raise ValueError('De bestaande koppeling kon niet als dit account worden bevestigd')
        status='workflow_paused' if data.get('paused') else 'workflow_connected'
        self.update(aid,status,name=data.get('name'),username=data.get('username'),error='Je bestaande Telegram-workflow is verbonden. Verzending blijft gepauzeerd na de eerdere beperking; er is niets hervat.' if data.get('paused') else None)
        with self.s.db() as c:c.execute('UPDATE telegram_workflow_links SET checked=? WHERE account_id=?',(time.time(),aid))
        return {'id':aid,'status':status,'connected':True}
    @account_operation
    def check_workflow(self,aid):
        account=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(aid,))
        if account['status']=='removed' or not self.workflow_account(aid):raise ValueError('Dit account gebruikt geen bestaande koppeling')
        try:return self.record_workflow_status(aid,self.workflow.status())
        except ValueError:
            self.update(aid,'workflow_offline',error='De bestaande koppeling kon niet worden gecontroleerd. Er is niets hervat.')
            raise
    def application_path(self,aid):
        if not isinstance(aid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',aid):raise ValueError('Ongeldig account')
        return self.s.root/'telegram-applications'/(aid+'.json')
    @account_operation
    def check_account(self,aid):
        if self.workflow_account(aid):return self.check_workflow(aid)
        account=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(aid,))
        if account['status'] not in {'connected','session_saved','limited','login_required','login_failed'}:
            raise ValueError('Rond eerst de lokale aanmelding of verwijdering af')
        async def run():
            client=await self.client(aid)
            if not await client.is_user_authorized():
                if account['status']!='limited':self.update(aid,'login_required',error='De opgeslagen aanmelding is niet meer geldig')
                return {'id':aid,'connected':False,'status':account['status'] if account['status']=='limited' else 'login_required'}
            me=await client.get_me()
            if not me or me.bot or str(me.id)!=account['telegram_id']:
                raise ValueError('De opgeslagen sessie kon niet als dit persoonlijke account worden bevestigd')
            if account['status']!='limited':
                self.update(aid,'connected',username=me.username,name=' '.join(x for x in [me.first_name,me.last_name] if x),error=None)
            return {'id':aid,'connected':True,'status':'limited' if account['status']=='limited' else 'connected','telegram_id':str(me.id),'name':' '.join(x for x in [me.first_name,me.last_name] if x),'send_tested':False}
        try:return self.call(run())
        except ValueError:raise
        except Exception:raise ValueError('Telegram kon de verbinding niet bevestigen. Er is niets hervat; probeer later opnieuw.') from None
    @account_operation
    def application(self,api_id,api_hash,account_id=None):
        if not TelegramClient:raise ValueError('De Telegram-clientbibliotheek is nog niet geïnstalleerd')
        api_id=int(api_id);api_hash=str(api_hash).strip()
        if api_id<=0 or len(api_hash)!=32 or not all(c in '0123456789abcdefABCDEF' for c in api_hash):raise ValueError('Controleer de Telegram API-ID en API-hash')
        if account_id is None:
            if any(not self.application_path(aid).exists() for aid in self.clients):raise ValueError('Herstart de Telegram-koppeling voordat je de standaardapplicatie vervangt')
            path=self.s.root/'telegram-application.json'
        else:
            path=self.application_path(account_id)
            if self.workflow_account(account_id):raise ValueError('Dit account gebruikt de applicatie van de bestaande Telegram-workflow')
            account=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(account_id,))
            if account['status'] in ['removed','removing','remove_failed','limited']:raise ValueError('Dit account is geblokkeerd; de applicatie kan niet worden gewijzigd')
            if account_id in self.pending or account['status'] in ['connecting','code_needed','password_needed']:raise ValueError('Rond eerst de lopende inlogstap af voordat je de applicatie wijzigt')
            if self.s.rows("SELECT id FROM telegram_campaigns WHERE bot_id=? AND status='queued'",(account_id,)):raise ValueError('Pauzeer eerst de verzendlijsten van dit account voordat je de applicatie wijzigt')
            async def disconnect():
                client=self.clients.get(account_id)
                if client:
                    await client.disconnect()
                    session=getattr(client,'session',None)
                    if session:session.close()
                    self.clients.pop(account_id,None)
            self.call(disconnect())
            path.parent.mkdir(mode=0o700,exist_ok=True)
            if account['status']=='connected':self.update(account_id,'session_saved')
        private_json(path,{'api_id':api_id,'api_hash':api_hash})
        return {'ok':True}
    async def client(self,aid):
        if self.workflow_account(aid):raise ValueError('Dit account wordt uitsluitend door de bestaande Telegram-workflow beheerd')
        if not TelegramClient:raise ValueError('Telegram-client ontbreekt')
        if aid not in self.clients:
            config=self.application_path(aid)
            if not config.exists():config=self.s.root/'telegram-application.json'
            if not config.exists():raise ValueError('Stel eerst lokaal de Telegram API-ID en API-hash in')
            data=json.loads(config.read_text());folder=self.s.root/'telegram-sessions';folder.mkdir(mode=0o700,exist_ok=True)
            client=TelegramClient(str(folder/aid),data['api_id'],data['api_hash'],request_retries=0,connection_retries=0,flood_sleep_threshold=0,raise_last_call_error=True)
            self.clients[aid]=client
        client=self.clients[aid]
        if not client.is_connected():await client.connect()
        for p in (self.s.root/'telegram-sessions').glob('*'):os.chmod(p,0o600)
        return client
    def update(self,aid,status,**fields):
        fields={'status':status,**fields}
        with self.s.db() as c:c.execute('UPDATE telegram_accounts SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',(*fields.values(),aid))
    async def login_request(self,client,operation,**kwargs):
        # With request_retries=0 Telethon switches DC but then raises the migration.
        # Only resume a rejected login request after that switch actually succeeded.
        # Keep delivery requests and ambiguous network failures free of retries.
        for attempt in range(3):
            try:return await operation(**kwargs)
            except Exception as exc:
                migration=errors and isinstance(exc,(errors.PhoneMigrateError,errors.NetworkMigrateError,errors.UserMigrateError))
                if not migration or attempt==2 or getattr(getattr(client,'session',None),'dc_id',None)!=exc.new_dc:
                    raise
    async def accepted(self,aid,client):
        me=await client.get_me()
        if not me or me.bot:raise ValueError('Voeg een eigen bestaand persoonlijk account toe')
        expected=self.s.one('SELECT telegram_id FROM telegram_accounts WHERE id=?',(aid,))['telegram_id']
        if expected and expected!=str(me.id):raise ValueError('Dit is een ander Telegram-account dan de gekozen accountkaart. Kies het juiste account.')
        duplicate=self.s.rows("SELECT id FROM telegram_accounts WHERE telegram_id=? AND id!=? AND status!='removed'",(str(me.id),aid))
        if duplicate:raise ValueError('Dit account staat al in de accountlijst')
        self.update(aid,'connected',telegram_id=str(me.id),username=me.username,name=' '.join(x for x in [me.first_name,me.last_name] if x),error=None)
        self.pending.pop(aid,None)
        return {'id':aid,'status':'connected'}
    @account_operation
    def begin(self,label,phone,account_id=None):
        phone=str(phone).strip()
        if not phone.startswith('+') or not phone[1:].isdigit() or not 7<len(phone)<18:raise ValueError('Geef je eigen telefoonnummer met landcode op')
        if account_id:
            if self.workflow_account(account_id):raise ValueError('Dit account gebruikt de bestaande Telegram-workflow; een nieuwe lokale inlog is niet nodig')
            row=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(account_id,))
            if row['status'] in ['removed','removing','remove_failed']:raise ValueError('Dit account is lokaal verwijderd of geblokkeerd voor verwijdering. Rond het verwijderen af voordat je het opnieuw toevoegt.')
            if row['status']=='limited':raise ValueError('Dit account is beperkt. Een nieuwe inlog wordt niet gebruikt om die beperking te omzeilen.')
            aid=row['id'];self.update(aid,'connecting',error=None)
        else:
            aid=uuid.uuid4().hex
            with self.s.db() as c:c.execute('INSERT INTO telegram_accounts VALUES(?,?,?,?,?,?,?,?)',(aid,str(label).strip()[:100] or 'Mijn account',None,None,None,'connecting',None,time.time()))
        async def run():
            try:
                client=await self.client(aid)
                if await client.is_user_authorized():return await self.accepted(aid,client)
                sent=await self.login_request(client,client.send_code_request,phone=phone)
                self.pending[aid]={'phone':phone,'hash':sent.phone_code_hash,'created':time.time()}
                self.update(aid,'code_needed');return {'id':aid,'status':'code_needed'}
            except Exception as exc:return self.failure(aid,exc)
        return self.call(run())
    @account_operation
    def confirm(self,aid,code='',password=''):
        if self.workflow_account(aid):raise ValueError('Dit account gebruikt de bestaande Telegram-workflow')
        account=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(aid,))
        if account['status'] in ['removed','removing','remove_failed']:raise ValueError('Deze lokale koppeling is verwijderd of wordt verwijderd. Begin geen nieuwe inlog via deze accountkaart.')
        async def run():
            try:
                pending=self.pending.get(aid)
                if not pending or time.time()-pending['created']>600:raise ValueError('De lokale inlogstap is verlopen. Begin opnieuw.')
                client=await self.client(aid)
                if password:await self.login_request(client,client.sign_in,password=password)
                else:await self.login_request(client,client.sign_in,phone=pending['phone'],code=str(code).strip(),phone_code_hash=pending['hash'])
                return await self.accepted(aid,client)
            except Exception as exc:
                if errors and isinstance(exc,errors.SessionPasswordNeededError):
                    self.update(aid,'password_needed');return {'id':aid,'status':'password_needed'}
                return self.failure(aid,exc)
        return self.call(run())
    def failure(self,aid,exc):
        if errors and isinstance(exc,errors.FloodWaitError):
            text='Telegram vraagt '+str(exc.seconds)+' seconden wachttijd. Dit account is gepauzeerd.';self.update(aid,'limited',error=text)
        elif errors and isinstance(exc,(errors.PhoneMigrateError,errors.NetworkMigrateError,errors.UserMigrateError)):
            text='Telegram verwijst deze aanmelding naar een andere server, maar de verbinding is nog niet bevestigd. Probeer later opnieuw via Lokaal koppelen op deze accountkaart.'
            self.update(aid,'login_failed',error=text)
        elif isinstance(exc,ValueError):text=str(exc);self.update(aid,'login_failed',error=text)
        else:
            text='Telegram kon deze stap niet bevestigen ('+type(exc).__name__+'). Controleer je gegevens lokaal.'
            self.update(aid,'login_failed',error=text)
        raise ValueError(text) from None
    @account_operation
    def prepare_account(self,aid,name,recipients,text):
        if self.workflow_account(aid):raise ValueError('Dit account gebruikt de bestaande Telegram-workflow. Voorbereiden en versturen verlopen daar; bestaande pauzes blijven behouden.')
        account=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(aid,))
        if account['status'] not in ['connected','session_saved']:raise ValueError('Log eerst in met dit eigen account')
        if not isinstance(text,str) or not 1<=len(text)<=4096:raise ValueError('Geef de exacte berichttekst van maximaal 4096 tekens')
        if not isinstance(recipients,list) or not 1<=len(recipients)<=20:raise ValueError('Kies 1 tot 20 eigen ontvangers per expliciet goedgekeurde lijst')
        people=[str(x).strip() for x in recipients]
        if any(not x or len(x)>100 for x in people) or len(set(people))!=len(people):raise ValueError('Controleer de ontvangers en verwijder dubbele vermeldingen')
        digest=hashlib.sha256(json.dumps({'account':aid,'recipients':people,'text':text},sort_keys=True,ensure_ascii=False).encode()).hexdigest();cid=uuid.uuid4().hex
        with self.s.db() as c:
            c.execute('INSERT INTO telegram_campaigns VALUES(?,?,?,?,?,?,?)',(cid,str(name)[:120] or 'Nieuwe verzendlijst',aid,digest,'draft',time.time(),None))
            for person in people:c.execute('INSERT INTO telegram_messages VALUES(?,?,?,?,?,?,?,?)',(uuid.uuid4().hex,cid,person,text,'pending',None,None,time.time()))
        return self.campaign(cid)
    @account_operation
    def resolve_recipient(self,aid,recipient):
        if self.workflow_account(aid):raise ValueError('Gebruik de bestaande workflow voor dit account')
        account=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(aid,))
        if account['status'] not in {'connected','session_saved'}:raise ValueError('Het account is niet beschikbaar')
        if not isinstance(recipient,str) or not re.fullmatch(r'@[A-Za-z][A-Za-z0-9_]{3,31}',recipient):raise ValueError('Geef één zelf opgegeven gebruikersnaam')
        async def run():
            from telethon.tl.types import User
            client=await self.client(aid)
            if not await client.is_user_authorized():raise ValueError('Meld dit account opnieuw lokaal aan')
            person=await client.get_entity(recipient)
            eligible=isinstance(person,User) and not person.bot and not person.deleted and str(person.id)!=account['telegram_id']
            return {'recipient':recipient,'user_id':str(person.id),'eligible':bool(eligible)}
        try:return self.call(run())
        except Exception as exc:
            if errors and isinstance(exc,(errors.UsernameInvalidError,errors.UsernameNotOccupiedError)):
                return {'recipient':recipient,'eligible':False,'reason':'Niet gevonden'}
            if errors and isinstance(exc,(errors.FloodWaitError,errors.PeerFloodError)):
                self.update(aid,'limited',error='Telegram-beperking bij profielcontrole; verzending gestopt')
            raise ValueError('Profielcontrole niet bevestigd; niet verder versturen') from None
    @account_operation
    def start(self,cid,digest):
        row=self.campaign(cid)['campaign'];account=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(row['bot_id'],))
        if account['status'] not in ['connected','session_saved']:raise ValueError('Dit account is niet beschikbaar')
        if row['status']!='draft' or not hmac.compare_digest(row['preview_hash'],str(digest)):raise ValueError('Maak opnieuw een volledig berichtvoorbeeld')
        with self.s.db() as c:c.execute("UPDATE telegram_campaigns SET status='queued' WHERE id=? AND status='draft'",(cid,))
    def recover(self):
        super().recover()
        with self.s.db() as c:
            c.execute("UPDATE telegram_accounts SET status='session_saved' WHERE status='connected'")
            c.execute("UPDATE telegram_accounts SET status='login_required' WHERE status IN ('connecting','code_needed','password_needed')")
    @account_operation
    def remove(self,aid,confirmed=False):
        if confirmed is not True:raise ValueError('Bevestig eerst dat je dit account lokaal wilt verwijderen')
        if not isinstance(aid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',aid):raise ValueError('Ongeldig account')
        row=self.s.one('SELECT * FROM telegram_accounts WHERE id=?',(aid,))
        if row['status']=='removed':return {'ok':True,'removed':aid}
        reason='Account lokaal verwijderd; opnieuw versturen vereist een nieuwe koppeling en een nieuw berichtvoorbeeld.'
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute("UPDATE telegram_accounts SET status='removing' WHERE id=?",(aid,))
            c.execute("UPDATE telegram_campaigns SET status='paused',error=? WHERE bot_id=? AND status IN ('queued','draft')",(reason,aid))
        async def disconnect():
            client=self.clients.get(aid)
            if client:
                await client.disconnect()
                session=getattr(client,'session',None)
                if session:session.close()
            self.clients.pop(aid,None);self.pending.pop(aid,None)
        try:
            self.call(disconnect())
            if self.workflow_account(aid):
                self.update(aid,'removed',error=None)
                return {'ok':True,'removed':aid}
            folder=self.s.root/'telegram-sessions'
            if not folder.resolve().is_relative_to(self.s.root.resolve()):raise ValueError('Sessiemap staat buiten de werkplek')
            for suffix in ['.session','.session-journal','.session-wal','.session-shm']:
                (folder/(aid+suffix)).unlink(missing_ok=True)
            self.application_path(aid).unlink(missing_ok=True)
            # Preserve account/message references as audit history, but revoke local use.
            self.update(aid,'removed',error=None)
        except Exception:
            self.update(aid,'remove_failed',error='De lokale sessie kon niet volledig worden verwijderd. Het account blijft geblokkeerd; probeer opnieuw.')
            raise ValueError('De lokale koppeling kon niet volledig worden verwijderd. Verzendlijsten zijn gepauzeerd.') from None
        return {'ok':True,'removed':aid}

    @account_operation
    def step(self):
        rows=self.s.rows("SELECT m.*,c.bot_id FROM telegram_messages m JOIN telegram_campaigns c ON c.id=m.campaign_id WHERE m.status='pending' AND c.status='queued' ORDER BY c.created,m.rowid LIMIT 1")
        if not rows:return
        m=rows[0];aid=m['bot_id'];a=self.s.rows('SELECT * FROM telegram_accounts WHERE id=?',(aid,))
        if not a or a[0]['status'] not in ['connected','session_saved']:
            with self.s.db() as c:c.execute("UPDATE telegram_campaigns SET status='paused',error='Het gekozen account is niet beschikbaar; er wordt niet gewisseld van account.' WHERE id=?",(m['campaign_id'],))
            return
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute("UPDATE telegram_messages SET status='sending',updated=? WHERE id=? AND status='pending'",(time.time(),m['id'])).rowcount:return
        async def send():
            client=await self.client(aid)
            if not await client.is_user_authorized():raise ValueError('Het account moet opnieuw lokaal worden ingelogd')
            return await client.send_message(m['recipient'],m['text'],parse_mode=None,link_preview=False)
        try:
            result=self.call(send())
            with self.s.db() as c:
                c.execute("UPDATE telegram_messages SET status='sent',message_id=?,updated=? WHERE id=?",(str(result.id),time.time(),m['id']))
                if not c.execute("SELECT 1 FROM telegram_messages WHERE campaign_id=? AND status!='sent'",(m['campaign_id'],)).fetchone():c.execute("UPDATE telegram_campaigns SET status='done' WHERE id=?",(m['campaign_id'],))
        except Exception as exc:
            limited=errors and isinstance(exc,(errors.FloodWaitError,errors.PeerFloodError))
            reason=('Telegram vraagt '+str(exc.seconds)+' seconden wachttijd; dit account is gepauzeerd.') if errors and isinstance(exc,errors.FloodWaitError) else 'Telegram weigert verdere verzending (PeerFlood); dit account is gepauzeerd.' if limited else 'Verzendstatus niet bevestigd. Controleer Telegram; niet automatisch opnieuw versturen.'
            if limited:self.update(aid,'limited',error=reason)
            with self.s.db() as c:
                c.execute("UPDATE telegram_messages SET status=?,error=? WHERE id=?",('failed' if limited else 'unknown',reason,m['id']))
                c.execute("UPDATE telegram_campaigns SET status='paused',error=? WHERE bot_id=? AND status='queued'",(reason,aid))
