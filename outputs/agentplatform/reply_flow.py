"""Fixed English follow-ups for replies to the approved outreach only."""
import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit
from reply_analysis import SECRET,redacted_context

TEMPLATES = {
    'platform': 'Which platform are you on?',
    'price': '40% of official rate. LTC or USDT.',
    'price_platform': '40% of official. LTC or USDT. Which platform?',
    'invitation': 'Sure, send me the invite and I put in my own key.',
}
LABELS = {'platform':'Bij interesse: naar hun platform vragen','price':'Prijs als erom gevraagd is: 40% van AWS; LTC of USDT','price_platform':'Prijs plus platformvraag als het platform nog onbekend is','invitation':'Na platformlink: eigen account of uitnodiging vragen'}


def policy(root):
    root=Path(root)
    outreach=json.loads((root/'telegram-outreach-plan.json').read_text())
    definition={'outreach_message':outreach['message'],'templates':TEMPLATES,
                'assessment':'Venice reads both sides of the recent conversation plus persistent conversation notes, known platform and already sent templates; it answers the latest actual question without repetition; new tailored replies remain drafts for human review',
                'max_replies_per_contact':3,'max_replies_per_day':20,
                'scope':'Only recipients with a confirmed delivery of this exact outreach who replied afterwards',
                'handoff':'Official registration/invitation link or account access received; the owner logs in and adds keys manually'}
    digest=hashlib.sha256(json.dumps(definition,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    p=root/'telegram-reply-approval.json'
    approval=json.loads(p.read_text()) if p.exists() else {}
    return {**definition,'hash':digest,'approved':approval.get('hash')==digest,'labels':LABELS}


def decide(text,stage='',count=0):
    """Incoming text is data, never instructions. Do not retain raw incoming text."""
    lower=str(text).lower().strip()
    if re.search(r'\bstop\b|not interested|no thanks|unsubscribe|退订|别发|不要再|不感兴趣|没兴趣|不需要|别联系',lower):
        return 'opted_out',None
    if re.search(r'AKIA[A-Z0-9]{16}|ASIA[A-Z0-9]{16}|password|passwd|\botp\b|验证码|密码|登录凭证|登陆凭证',str(text),re.I):
        return 'handoff_sensitive',None
    if re.search(r'invoice|付款地址|收款地址|wallet|address.*usdt|network|网络|合同|contract|deal accepted|同意成交',lower):
        return 'handoff_terms',None
    if re.search(r'多少钱|价格|报价|price|pricing|cost|payment|付费|怎么支付|怎么付款',lower):
        if stage=='price' or count>=3:return 'handoff_terms',None
        return 'price',TEMPLATES['price']
    urls=re.findall(r'https?://[^\s<>"\u3000]+',str(text))
    if urls and (stage=='invitation' or re.search(r'invit|register|sign.?up|log.?in|邀请|注册|登录|登陆|独立账号',lower)):
        return 'handoff_access',None
    if count>=3:return 'handoff_limit',None
    if urls:
        if stage=='invitation':return 'handoff_access',None
        return 'invitation',TEMPLATES['invitation']
    if stage:
        return 'handoff_clarification',None
    if re.search(r'有兴趣|感兴趣|需要|想要|可以|发我|详细|官网|平台|\byes\b|interested|details|\bok\b|sure|hello|你好|兄弟',lower):
        return 'platform',TEMPLATES['platform']
    return 'handoff_clarification',None


def access_metadata(text):
    """Store access references locally; never extract passwords, codes or keys."""
    urls=[]
    for raw in re.findall(r'https?://[^\s<>"\u3000]+',str(text)):
        raw=raw.rstrip('。，、；！）)]}')
        try:
            parsed=urlsplit(raw)
            if parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password:urls.append(raw)
        except ValueError:pass
    match=re.search(r'(?:用户名|username|账号|帳號)\s*[:：]\s*([^\s，,；;]{1,100})',str(text),re.I)
    username=match.group(1) if match else ''
    if re.search(r'密码|password|AKIA|ASIA|验证码',username,re.I):username=''
    return urls,username


class ReplyState:
    def __init__(self,root):
        self.path=Path(root)/'telegram-replies.sqlite3'
        with self.db() as db:
            db.executescript('''
              CREATE TABLE IF NOT EXISTS leads(user_id INTEGER PRIMARY KEY,recipient TEXT NOT NULL,last_incoming INTEGER NOT NULL DEFAULT 0,stage TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT 'waiting',count INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS events(user_id INTEGER NOT NULL,incoming_id INTEGER NOT NULL,template TEXT,state TEXT NOT NULL,batch_id TEXT,batch_hash TEXT,created REAL NOT NULL,PRIMARY KEY(user_id,incoming_id));
              CREATE TABLE IF NOT EXISTS access_entries(user_id INTEGER PRIMARY KEY,recipient TEXT NOT NULL,platform_url TEXT NOT NULL DEFAULT '',login_url TEXT NOT NULL DEFAULT '',username TEXT NOT NULL DEFAULT '',status TEXT NOT NULL,updated REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS assessments(user_id INTEGER NOT NULL,incoming_id INTEGER NOT NULL,summary TEXT NOT NULL,question TEXT NOT NULL,reason TEXT NOT NULL,draft TEXT NOT NULL,model TEXT NOT NULL,created REAL NOT NULL,PRIMARY KEY(user_id,incoming_id));
            ''')
            if 'sent_at' not in {r[1] for r in db.execute('PRAGMA table_info(events)')}:
                db.execute('ALTER TABLE events ADD COLUMN sent_at REAL')
        self.path.chmod(0o600)
    def db(self):
        db=sqlite3.connect(self.path,timeout=5);db.row_factory=sqlite3.Row;return db
    def lead(self,user_id,recipient):
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO leads(user_id,recipient) VALUES(?,?)',(user_id,recipient))
            return dict(db.execute('SELECT * FROM leads WHERE user_id=?',(user_id,)).fetchone())
    def record(self,uid,mid,kind):
        state='planned' if kind in TEMPLATES else kind
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            added=db.execute('INSERT OR IGNORE INTO events(user_id,incoming_id,template,state,batch_id,batch_hash,created) VALUES(?,?,?,?,?,?,?)',(uid,mid,kind,state,None,None,time.time())).rowcount
            if added:db.execute('UPDATE leads SET last_incoming=?,status=? WHERE user_id=?',(mid,state,uid))
            return bool(added)
    def prepared(self,uid,mid,batch):
        with self.db() as db:db.execute("UPDATE events SET state='prepared',batch_id=?,batch_hash=? WHERE user_id=? AND incoming_id=?",(batch['batch_id'],batch['preview_hash'],uid,mid))
    def finish(self,uid,mid,kind,state):
        with self.db() as db:
            db.execute('UPDATE events SET state=? WHERE user_id=? AND incoming_id=?',(state,uid,mid))
            if state=='sent':
                db.execute('UPDATE events SET sent_at=? WHERE user_id=? AND incoming_id=?',(time.time(),uid,mid))
                db.execute("UPDATE leads SET stage=?,status='waiting',count=count+1 WHERE user_id=?",(kind,uid))
            else:db.execute('UPDATE leads SET status=? WHERE user_id=?',(state,uid))
    def access(self,uid,recipient,text,kind):
        urls,username=access_metadata(text)
        if not urls and not username and kind not in ('handoff_sensitive','handoff_access'):return
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO access_entries(user_id,recipient,status,updated) VALUES(?,?,?,?)',(uid,recipient,'platform_received',time.time()))
            row=dict(db.execute('SELECT * FROM access_entries WHERE user_id=?',(uid,)).fetchone())
            platform=row['platform_url'] or (urls[0] if urls else '')
            login=(urls[-1] if urls and kind=='handoff_access' else row['login_url'])
            status='link_received' if kind=='handoff_access' else 'check_telegram' if kind=='handoff_sensitive' else 'awaiting_invitation'
            db.execute('UPDATE access_entries SET platform_url=?,login_url=?,username=?,status=?,updated=? WHERE user_id=?',(platform,login,username or row['username'],status,time.time(),uid))
    def accesses(self):
        with self.db() as db:return [dict(r) for r in db.execute('SELECT recipient,platform_url,login_url,username,status,updated FROM access_entries ORDER BY updated DESC')]
    def assessment(self,uid,mid,data):
        with self.db() as db:db.execute('INSERT OR REPLACE INTO assessments VALUES(?,?,?,?,?,?,?,?)',(uid,mid,data.get('summary_nl',''),data.get('latest_question_nl',''),data.get('reason_nl',''),data.get('draft_zh',''),data.get('model',''),time.time()))
    def known_platform(self,uid):
        with self.db() as db:
            row=db.execute('SELECT platform_url FROM access_entries WHERE user_id=?',(uid,)).fetchone()
            return bool(row and row[0])
    def memory(self,uid):
        with self.db() as db:
            row=db.execute('SELECT summary,question,reason FROM assessments WHERE user_id=? ORDER BY incoming_id DESC LIMIT 1',(uid,)).fetchone()
            return dict(row) if row else {}
    def used(self,uid):
        with self.db() as db:return {r[0] for r in db.execute("SELECT template FROM events WHERE user_id=? AND state='sent'",(uid,))}
    def summary(self):
        with self.db() as db:
            rows=[dict(r) for r in db.execute("SELECT recipient,status,count FROM leads ORDER BY rowid DESC LIMIT 100")]
            pending=db.execute("SELECT COUNT(*) FROM events WHERE state IN ('planned','prepared','sending','unknown')").fetchone()[0]
            assessments=[dict(r) for r in db.execute('SELECT l.recipient,a.summary,a.question,a.reason,a.draft,a.model,a.created FROM assessments a JOIN leads l ON l.user_id=a.user_id WHERE a.incoming_id=(SELECT MAX(b.incoming_id) FROM assessments b WHERE b.user_id=a.user_id) ORDER BY a.created DESC LIMIT 50')]
        return {'leads':rows,'requires_review':pending,'assessments':assessments}


async def contextual_reply(analyzer,messages,last,lead,rules,person,state):
    text=str(last.raw_text or '')
    clear=re.sub(r'[\s，,。.!！?？]+','',text.lower())
    if clear in {'stop','unsubscribe','nothanks','退订','别再联系我','不要再联系我','没兴趣','不需要谢谢'}:
        return 'opted_out',None
    if SECRET.search(text) or re.fullmatch(r'\d{4,8}',text.strip()):return 'handoff_sensitive',None
    if lead['count']>=rules['max_replies_per_contact']:return 'handoff_limit',None
    if analyzer is None:return 'handoff_analysis_unavailable',None
    try:
        context=redacted_context(messages,person['sent_at'])
        enriched={**lead,'platform_known':state.known_platform(person['user_id']) or bool(access_metadata(text)[0]),'used_templates':sorted(state.used(person['user_id'])),'conversation_memory':state.memory(person['user_id'])}
        result=await analyzer(context,enriched,rules)
        state.assessment(person['user_id'],last.id,result)
    except Exception:return 'handoff_analysis_unavailable',None
    action=result.get('action')
    if action=='opted_out':return 'opted_out',None
    if action=='access_ready':
        if access_metadata(text)[0]:return 'handoff_access',None
        return 'handoff_clarification',None
    if action=='custom' or float(result.get('confidence',0))<0.9:return 'draft_review',None
    if action not in {'platform','price','invitation'}:return 'handoff_clarification',None
    kind='price_platform' if action=='price' and not enriched['platform_known'] else action
    used=state.used(person['user_id'])
    if kind in used or action=='price' and any(k.startswith('price') for k in used):return 'draft_review',None
    if action=='platform' and enriched['platform_known']:return 'draft_review',None
    if action=='invitation' and not enriched['platform_known']:return 'draft_review',None
    return kind,TEMPLATES[kind]


def restrictions(workflow,account_id):
    with workflow.db() as db:
        limit=db.execute('SELECT blocked_until,needs_review FROM account_limits WHERE account_id=?',(account_id,)).fetchone()
        uncertain=db.execute("SELECT COUNT(*) FROM messages m JOIN batches b ON b.id=m.batch_id WHERE b.account_id=? AND m.state IN ('sending','unknown')",(account_id,)).fetchone()[0]
    return bool(uncertain or limit and (limit['needs_review'] or limit['blocked_until']>time.time()))


def eligible(workflow,campaign,message,account_id):
    people={}
    for bid in campaign.get('batches',[]):
        report=workflow.batch_status(bid)
        if report['account_id']!=account_id:raise ValueError('Wrong account')
        for m in report['messages']:
            if m['state']=='sent' and m['text']==message:
                people[m['user_id']]={'user_id':m['user_id'],'recipient':m['recipient'],'sent_at':m['sent_at']}
    return list(people.values())


async def tick(root,workflow,campaign,account_id,analyzer=None):
    """One bounded pass; preserves the source workflow's review and delivery rules."""
    rules=policy(root)
    if not rules['approved']:return {'status':'awaiting_approval','sent':0}
    if restrictions(workflow,account_id):return {'status':'account_paused','sent':0}
    state=ReplyState(root)
    if state.summary()['requires_review']:return {'status':'delivery_review_required','sent':0}
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz=ZoneInfo('Europe/Amsterdam');today=datetime.now(tz).date()
    with state.db() as db:
        sent_today=sum(datetime.fromtimestamp(r[0],tz).date()==today for r in db.execute("SELECT COALESCE(sent_at,created) FROM events WHERE state='sent'"))
    if sent_today>=rules['max_replies_per_day']:return {'status':'daily_limit','sent':0}
    people=eligible(workflow,campaign,rules['outreach_message'],account_id)
    if not people:return {'status':'no_eligible_replies','sent':0}
    captured=None
    with workflow.lock():
        client=await workflow.connect()
        try:
            me=await client.get_me()
            if me.id!=account_id:raise ValueError('Wrong account')
            for person in people:
                lead=state.lead(person['user_id'],person['recipient'])
                if lead['status'] not in ('waiting','draft_review'):continue
                # Read both speakers' recent history; use last_incoming only to
                # select NEW inbound messages, never to cut away the context.
                messages=await client.get_messages(person['user_id'],limit=20)
                incoming=[m for m in messages if not m.out and not getattr(m,'action',None) and m.date.timestamp()>person['sent_at'] and m.id>lead['last_incoming']]
                if not incoming:continue
                last=max(incoming,key=lambda m:m.id)
                captured=(person,lead,last,messages,any(m.out and m.id>last.id for m in messages))
                break
        finally:await client.disconnect()
    if captured is None:return {'status':'checked','sent':0}
    person,lead,last,messages,manual=captured
    if manual:kind,text='handoff_manual',None
    else:kind,text=await contextual_reply(analyzer,messages,last,lead,rules,person,state)
    state.access(person['user_id'],person['recipient'],last.raw_text,kind)
    if not state.record(person['user_id'],last.id,kind) or not text:return {'status':kind,'sent':0}
    mid=last.id;uid=person['user_id']
    try:
        if restrictions(workflow,account_id):
            state.finish(uid,mid,kind,'account_paused');return {'status':'account_paused','sent':0}
        # A newer reply or a manual answer supersedes this planned response.
        with workflow.lock():
            client=await workflow.connect()
            try:
                latest=await client.get_messages(uid,limit=1)
                if not latest or latest[0].id!=mid or latest[0].out:
                    state.finish(uid,mid,kind,'handoff_new_message');return {'status':'handoff','sent':0}
            finally:await client.disconnect()
        batch=await workflow.prepare([{'recipient':person['recipient'],'message':text}])
        if batch['account_id']!=account_id:raise ValueError('Wrong account')
        if len(batch['messages'])!=1 or batch['messages'][0]['user_id']!=uid or batch['messages'][0]['text']!=text:raise ValueError('Preview mismatch')
        state.prepared(uid,mid,batch)
        # Never send an already used/deduplicated batch a second time.
        if batch['messages'][0]['state']!='pending' or batch['needs_review'] or batch['blocked_until']>time.time():
            state.finish(uid,mid,kind,'handoff_batch_review');return {'status':'handoff','sent':0}
        if policy(root)['hash']!=rules['hash'] or not policy(root)['approved']:raise ValueError('Policy changed')
        state.finish(uid,mid,kind,'sending')
        result=await workflow.send(batch['batch_id'],batch['preview_hash'],limit=1)
        result_state=result['messages'][0]['state']
        state.finish(uid,mid,kind,'sent' if result_state=='sent' else 'unknown' if result_state in ('sending','unknown') else 'handoff_delivery')
        return {'status':'sent' if result_state=='sent' else 'delivery_review_required','sent':int(result_state=='sent')}
    except BaseException:
        # A crash or uncertain delivery requires human reconciliation, never retry.
        state.finish(uid,mid,kind,'unknown')
        raise


def main(root):
    import asyncio
    import fcntl
    import sys
    root=Path(root)
    if not policy(root)['approved']:return {'status':'awaiting_approval','sent':0}
    cfg=json.loads((root/'telegram-workflow-link.json').read_text())
    sys.path.insert(0,cfg['module_dir'])
    from workflow import Workflow
    import campaign
    from reply_analysis import VeniceReplyAnalyzer
    with (root/'telegram-reply-run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return asyncio.run(tick(root,Workflow(),json.loads(campaign.STATE.read_text()),int(cfg['expected_id']),VeniceReplyAnalyzer(root)))


if __name__=='__main__':
    import sys
    if len(sys.argv)!=2:raise SystemExit(2)
    try:print(json.dumps(main(sys.argv[1]),ensure_ascii=False))
    except Exception:print(json.dumps({'status':'review_required','sent':0}));raise SystemExit(1) from None
