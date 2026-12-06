"""Pulse-owned chat simulator and conservative, read-only Twixor event projection.

No vendor mutation, callback credential, browser cookie or Slack sender lives here.
Synthetic commands and observed live events use separate encrypted durable rows.
"""
import hashlib
import hmac
import json
import os
import re
import ssl
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from source_clients import DUBAI
from cloud_runtime import seal, unseal

SCHEMA=['CREATE TABLE IF NOT EXISTS pulse_whatsapp (scope TEXT PRIMARY KEY, revision INTEGER NOT NULL, value TEXT NOT NULL)']
LIMITS={'pickup':60,'first_response':120,'reply':180}
KINDS={'queued','accepted','customer','agent','bot','note','transfer','closed','reopened'}

@contextmanager
def event_lease(db):
    ident=uuid.uuid4().hex;now=int(time.time())
    with db.transaction() as q:
        changed=q.execute('INSERT INTO pulse_leases VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET token=excluded.token,expires=excluded.expires WHERE pulse_leases.expires<=?',('whatsapp-events',ident,now+150,now)).rowcount
        if not changed:raise ValueError('Another event refresh is still running. Wait for it to finish.')
    try:yield
    finally:
        with db.transaction() as q:q.execute('DELETE FROM pulse_leases WHERE name=? AND token=?',('whatsapp-events',ident))


def stamp(value):
    if isinstance(value,dict):value=value.get('$date')
    if isinstance(value,(int,float)) or isinstance(value,str) and re.fullmatch(r'\d+(?:\.\d+)?',value):
        n=float(value);return n/1000 if n>100_000_000_000 else n
    if isinstance(value,str):
        d=datetime.fromisoformat(value.replace('Z','+00:00'))
        if d.tzinfo:return d.timestamp()
    raise ValueError('An explicit UTC event timestamp is required')


def event(ident,chat,kind,at,**values):
    if kind not in KINDS:raise ValueError('Unsupported event type')
    return {'id':str(ident),'chat':str(chat),'kind':kind,'at':stamp(at),**values}


def normalize_twixor(frame):
    """Only observed message frames; typing/monitor counters never create clocks."""
    action=frame.get('action')
    if action not in ('customerReplyChat','agentReplyChat'):return []
    rows=[]
    for part in frame.get('content',[]):
        response=part.get('response') or {};chat=response.get('chat') or {}
        people={str(u.get('uId',u.get('id'))):u for u in response.get('users',[]) if u.get('type')=='MOC_ENTERPRISE'}
        for msg in chat.get('messages',[]):
            kind='customer' if action=='customerReplyChat' and msg.get('actionType')==1 else 'agent' if action=='agentReplyChat' and msg.get('actionType')==3 and str(msg.get('actionBy')) in people else None
            if not kind or not chat.get('chatId') or not msg.get('actionId'):continue
            rows.append(event(msg['actionId'],chat['chatId'],kind,msg.get('actedOn') or msg.get('actedDateTime'),actor=str(msg.get('actionBy','')),body=msg.get('message','') if isinstance(msg.get('message'),str) else '',evidence='observed_message'))
    return rows


def normalize_karix(payload):
    """Documented callback schema parser only. No public receiver is enabled."""
    if payload.get('channel')!='WABA':raise ValueError('Unexpected message channel')
    meta=payload.get('events') or {};msg=(payload.get('eventContent') or {}).get('message') or {}
    if meta.get('eventType')=='User initiated':
        # A message is not evidence of human-queue entry or a Twixor assignment.
        if not msg.get('id') or not msg.get('from') or not msg.get('to'):raise ValueError('Incomplete incoming message')
        return {'kind':'customer','id':msg['id'],'at':stamp(meta['timestamp']),'queue_confirmed':False}
    if meta.get('eventType')=='DELIVERY EVENTS':
        status=(payload.get('notificationAttributes') or {}).get('status','').lower()
        if status not in ('sent','delivered','read','failed') or not meta.get('mid'):raise ValueError('Incomplete delivery receipt')
        return {'kind':'receipt','id':str(meta['mid']),'at':stamp(meta['timestamp']),'status':status}
    raise ValueError('Unsupported callback type')


def project(events,now,partial=False):
    chats={};seen={}
    order={'queued':0,'reopened':0,'accepted':1,'transfer':1,'customer':2,'agent':3,'bot':3,'note':4,'closed':5}
    for e in sorted(events,key=lambda e:(e['at'],order[e['kind']],e['id'])):
        if e['id'] in seen:
            if seen[e['id']]!=e:raise ValueError('Conflicting duplicate event; reconciliation required')
            continue
        seen[e['id']]=e
        c=chats.setdefault(e['chat'],{'id':e['chat'],'owner':None,'duty_owner':None,'messages':[],'obligations':[],'ownership':[],'closed':False,'queue_confirmed':False,'human_replied':False,'version':0,'title':e.get('title','Conversation '+str(e['chat'])[-4:]),'language':e.get('language','English'),'department':e.get('department','Customer service')})
        c['version']+=1;c['updated']=e['at'];kind=e['kind'];at=e['at']
        def open_clock(kind):c['obligations'].append({'id':e['id']+':'+kind,'kind':kind,'started':at,'deadline':at+LIMITS[kind],'escalation':at+300,'resolved':None})
        def resolve(kinds,reason='human_reply'):
            for ob in c['obligations']:
                if ob['kind'] in kinds and ob['resolved'] is None:ob.update(resolved=at,resolution=reason)
        if kind in ('queued','reopened'):
            c.update(closed=False,queue_confirmed=True,human_replied=False,duty_owner=e.get('duty_owner'),owner=None)
            open_clock('pickup');open_clock('first_response')
        if kind in ('accepted','transfer'):
            c['owner']=e.get('actor');c['ownership'].append({'at':at,'owner':c['owner'],'kind':kind})
            if kind=='accepted':resolve(['pickup'],'acceptance')
        if kind in ('customer','agent','bot','note'):
            c['messages'].append({'id':e['id'],'kind':kind,'at':at,'body':e.get('body',''),'actor':e.get('actor'),'state':'sent' if kind=='agent' else None})
            if kind=='agent':
                c['human_replied']=True;resolve(['first_response','reply'])
                if e.get('actor'):c['owner']=e['actor']
            if kind=='customer' and c['human_replied'] and not c['closed'] and not any(ob['kind']=='reply' and ob['resolved'] is None for ob in c['obligations']):open_clock('reply')
        if kind=='closed':c['closed']=True;resolve(LIMITS,'closed_unanswered')
    for c in chats.values():
        for ob in c['obligations']:
            t=ob['resolved'] if ob['resolved'] is not None else now
            ob['wait_seconds']=max(0,t-ob['started']);ob['breached']=t>ob['deadline'];ob['escalated']=ob['resolved'] is None and now>=ob['escalation'] and not c['closed']
            ob['status']='resolved' if ob['resolved'] is not None else 'escalated' if ob['escalated'] else 'breached' if now>=ob['deadline'] else 'warning' if now>=ob['started']+LIMITS[ob['kind']]*2/3 else 'on_time'
        open_obs=[o for o in c['obligations'] if o['resolved'] is None]
        c['state']='closed' if c['closed'] else 'waiting_pickup' if any(o['kind']=='pickup' for o in open_obs) else 'waiting_reply' if open_obs else 'waiting_customer' if c['human_replied'] else 'evidence_incomplete'
        c['partial']=partial;c['next_deadline']=min((o['deadline'] for o in open_obs),default=None)
    return sorted(chats.values(),key=lambda c:(c['closed'],c['next_deadline'] or float('inf'),c['id']))


class SimulatorProvider:
    def capabilities(self):return dict.fromkeys(('send','receive','claim','transfer','close','notes','reopen'),True)


class TwixorObservedProvider:
    def capabilities(self):return {'receive':'partial','send':False,'claim':False,'transfer':False,'close':False,'notes':False,'reopen':False,'list_queue':False}

    def collect(self,client,connect=None):
        from source_clients import Challenge,SourceError,DUBAI
        from pathlib import Path
        if connect is None:
            from websocket import create_connection
            connect=create_connection
        socket=None;events=[];counts={};verified=False;unknown=set();deadline=time.monotonic()+9
        try:
            socket=connect('wss://twixor.karix.ae/actions',origin='https://twixor.karix.ae',timeout=5,sslopt={'cert_reqs':ssl.CERT_REQUIRED,'ca_certs':str(Path(__file__).parent/'certs/public-roots.pem')})
            socket.send(json.dumps({'action':'auth','token':client.token}))
            for _ in range(100):
                if time.monotonic()>=deadline:break
                socket.settimeout(max(.1,min(2,deadline-time.monotonic())))
                try:raw=socket.recv()
                except Exception as error:
                    if 'Timeout' in type(error).__name__:
                        if verified:continue
                    raise
                if not raw or len(raw)>500_000:raise SourceError('Incomplete event window')
                frame=json.loads(raw)
                if not isinstance(frame,dict):continue
                action=frame.get('action')
                if action in ('auth_reject','unauthorized','forbidden'):raise Challenge('login','Reconnect Twixor on Connections')
                if action=='onOpen':
                    for part in frame.get('content',[]):
                        if part.get('status') is False:raise Challenge('login','Reconnect Twixor on Connections')
                        enterprise=(part.get('response') or {}).get('enterprise') or {}
                        for key in ('assignedCount','unPickedCount','missedCount','transferredCount','invitedCount'):
                            n=enterprise.get(key)
                            if type(n) in (int,float) and 0<=n<=1e9:counts[key]=n
                    verified=True
                    socket.send(json.dumps({'action':'monitorChat','today':datetime.now(DUBAI).strftime('%Y-%m-%dT00:00:000Z')}))
                    socket.send(json.dumps({'action':'ping'}))
                if not verified:continue
                if action=='monitorChat':
                    for key in ('noOfActiveChats','noOfIncomingChats','noOfMissedChats','noOfActiveAgents','noOfTransferredChats'):
                        n=frame.get(key)
                        if type(n) in (int,float) and 0<=n<=1e9:counts[key]=n
                events.extend(normalize_twixor(frame))
                if action not in ('onOpen','monitorChat','pong','chatTyping','customerReplyChat','agentReplyChat') and isinstance(action,str) and re.fullmatch('[A-Za-z_]{1,40}',action):unknown.add(action)
            if not verified:raise SourceError('Twixor did not acknowledge the event connection')
            return {'events':events,'counts':counts,'unknown_actions':sorted(unknown),'captured_at':time.time()}
        finally:
            if socket:
                try:socket.send(json.dumps({'action':'unsubscribeMonitorChat'}));socket.close()
                except Exception:
                    try:socket.close()
                    except Exception:pass


def history_sample(client,context):
    """Observed Twixor history reads, paginated; no assignment or message writes."""
    from datetime import timedelta
    from urllib.parse import urlencode
    from source_clients import DUBAI,SourceError
    aliases={a.casefold():p['name'] for p in (context or {}).get('people',[]) for a in p['aliases']}
    now=datetime.now(DUBAI);start=(now-timedelta(days=6)).replace(hour=0,minute=0,second=0,microsecond=0)
    end=now.replace(hour=23,minute=59,second=59,microsecond=999000)
    utc=lambda d:d.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','')
    rows=[];events=[];deadline=time.monotonic()+60
    for state in (2,4):
        offset=0
        for page in range(10):
            # Each authenticated HTTP read is bounded at 20 seconds. Do not
            # start another read when it could exceed this 60-second window.
            if time.monotonic()+20>deadline:raise SourceError('Conversation history time limit reached; previous details kept')
            query={'from':offset,'perPage':20,'state':state,'departmentsRequired':'false','startDate':utc(start),'endDate':utc(end),'tagsRequired':'false','channelType':-1}
            value=client.json('/e/enterprise/chat/history?'+urlencode(query),headers={'authentication-token':client.token})
            response=value.get('response') or {}
            if value.get('status') is not True or not isinstance(response.get('chats'),list) or type(response.get('more')) is not bool:raise SourceError('Twixor history coverage was not confirmed; previous details kept')
            users={str(u.get('uId',u.get('id'))):u for u in response.get('users',[]) if u.get('type')=='MOC_ENTERPRISE'}
            for chat in response['chats']:
                if not chat.get('chatId'):continue
                person=users.get(str(chat.get('handlingAgent')),{});name=aliases.get(str(person.get('name','')).casefold())
                # Never infer the assigned owner from the last message's author.
                rows.append({'chat':str(chat['chatId']),'owner':name,'assignment_known':bool(person),'missed':state==4 or chat.get('isMissed') is True,'provider_state':chat.get('state',state),'observed_at':time.time()})
                for action,kind in [('agentReplyChat','agent'),('customerReplyChat','customer')]:
                    frame={'action':action,'content':[{'response':{'chat':chat,'users':response.get('users',[])}}]}
                    for e in normalize_twixor(frame):
                        e['actor']=aliases.get(str(users.get(e.get('actor'),{}).get('name','')).casefold()) if kind=='agent' else None
                        events.append(e)
            offset+=len(response['chats'])
            if not response['more']:break
            if not response['chats'] or page==9:raise SourceError('Conversation history exceeds the bounded window; previous details kept')
    # State 3 is the observed closed-history filter. Only retain references: no
    # customer fields, old messages or invented closure timestamp enters Pulse.
    # This rolling 24-hour query spans at most two Dubai dates. A bounded or
    # failed scan remains partial; positively observed closures are still useful.
    closed=[];closure_start=now-timedelta(hours=24);closure_ok=False;offset=0
    try:
        for page in range(10):
            if time.monotonic()+20>deadline:raise SourceError('Closed history time limit reached')
            query={'from':offset,'perPage':20,'state':3,'departmentsRequired':'false','startDate':utc(closure_start),'endDate':utc(now),'tagsRequired':'false','channelType':-1}
            value=client.json('/e/enterprise/chat/history?'+urlencode(query),headers={'authentication-token':client.token})
            response=value.get('response') or {}
            if value.get('status') is not True or not isinstance(response.get('chats'),list) or type(response.get('more')) is not bool:raise SourceError('Closed history was not confirmed')
            for chat in response['chats']:
                if chat.get('chatId') and chat.get('state',3)==3:
                    closed.append({'chat':str(chat['chatId']),'observed_at':time.time()})
            offset+=len(response['chats'])
            if not response['more']:closure_ok=True;break
            if not response['chats'] or page==9:break
    except Exception:
        # A closed-history failure must not discard accepted/missed evidence or
        # erase earlier verified closure references. No raw provider error leaks.
        pass
    return {'details':rows,'events':events,'closed':closed,'history':{'state':'partial','from':start.date().isoformat(),'to':end.date().isoformat(),'captured_at':time.time(),'closed_reconciliation':{'state':'partial' if closure_ok else 'incomplete','from':closure_start.isoformat(),'to':now.isoformat(),'pagination_finished':closure_ok},'message':'Accepted and missed history for the last seven Dubai dates. Matched closed references are checked over the last 24 hours; '+('that bounded history was read.' if closure_ok else 'closed-history coverage is incomplete; prior matches are kept.')+' Earlier carry-over chats and complete lifecycle coverage are not proven.'}}


class Center:
    def __init__(self,db):self.db=db;db.ensure_schema(SCHEMA)

    def seed(self,user,roster,now):
        people=list(roster)[:20] or ['Demo agent'];owner=user.get('agent') or people[0];other=next((n for n in people if n!=owner),owner)
        rows=[]
        def add(chat,kind,ago,**v):rows.append(event('seed-'+str(len(rows)),chat,kind,now-ago,**v))
        add('demo-001','queued',45,title='Demo · service booking',duty_owner=owner)
        add('demo-001','customer',43,body='Hello, could you help me book a service?')
        add('demo-002','queued',430,title='Demo · parts availability',duty_owner=owner)
        add('demo-002','accepted',412,actor=owner);add('demo-002','agent',405,actor=owner,body='Hello. How can I help?')
        for ago,text in [(205,'Is the part available?'),(202,'For my vehicle.'),(189,'Thank you.')]:add('demo-002','customer',ago,body=text)
        add('demo-003','queued',800,title='Demo · Arabic support',language='Arabic',duty_owner=other)
        add('demo-003','accepted',780,actor=other);add('demo-003','agent',760,actor=other,body='مرحباً، كيف يمكنني مساعدتك؟')
        return {'events':rows,'commands':{},'coverage':{'primary':owner,'backup':other if other!=owner else None},'presence':'available','created':now,'health':{'state':'simulated','captured_at':now}}

    def view(self,user,roster,mode='live',context=None):
        if mode not in ('live','simulator'):raise ValueError('Choose live or simulator')
        if mode=='live' and user['role']!='supervisor':raise ValueError('Live event monitoring requires supervisor access until provider identities are verified')
        scope='live' if mode=='live' else 'sim:'+user['username']
        with self.db.transaction() as q:
            if mode=='simulator':q.execute('INSERT INTO pulse_whatsapp VALUES(?,?,?) ON CONFLICT(scope) DO NOTHING',(scope,0,seal(self.seed(user,roster,time.time()))))
            r=q.execute('SELECT revision,value FROM pulse_whatsapp WHERE scope=?',(scope,)).fetchone()
        state=unseal(r['value']) if r else self.seed(user,roster,time.time()) if mode=='simulator' else {'events':[],'commands':{},'health':{'state':'not_connected'}}
        revision=r['revision'] if r else 0
        if mode=='live' and r:
            cutoff=time.time()-86400
            kept=[e for e in state['events'] if e['at']>=cutoff]
            details={k:v for k,v in state.get('details',{}).items() if v.get('observed_at',0)>=cutoff}
            closed={k:v for k,v in state.get('closed_refs',{}).items() if v.get('observed_at',0)>=cutoff}
            if len(kept)!=len(state['events']) or len(details)!=len(state.get('details',{})) or len(closed)!=len(state.get('closed_refs',{})):
                state.update(events=kept,details=details,closed_refs=closed)
                with self.db.transaction() as q:
                    changed=q.execute('UPDATE pulse_whatsapp SET value=?,revision=? WHERE scope=? AND revision=?',(seal(state),revision+1,'live',revision)).rowcount
                    if changed:revision+=1
        return self.result(state,revision,mode,user,roster,context)

    def result(self,state,rev,mode,user,roster,context=None):
        now=time.time();health=dict(state['health']);chats=project([e for e in state['events'] if mode!='live' or now-86400<=e['at']<=now+60],now,mode=='live')
        if mode=='live':
            if health.get('captured_at') and now-health['captured_at']>30:health['state']='stale'
            if user['role']!='supervisor':chats=[]
        incidents=[]
        if mode=='live':
            people={p['name']:p for p in (context or {}).get('people',[])}
            details={k:v for k,v in state.get('details',{}).items() if now-v.get('observed_at',0)<=86400}
            closed={k:v for k,v in state.get('closed_refs',{}).items() if now-86400<=v.get('observed_at',0)<=now+60}
            # Suppression is an observed current state, not a made-up close event
            # or a passed SLA. Later message evidence may indicate a reopened chat.
            suppressed={c['id'] for c in chats if c['id'] in closed and c['updated']<=closed[c['id']]['observed_at']}
            chats=[c for c in chats if c['id'] not in suppressed]
            existing={c['id'] for c in chats}
            for ident,d in details.items():
                if ident in closed and ident not in existing:
                    suppressed.add(ident);continue
                if ident not in existing:chats.append({'id':ident,'title':'Conversation '+ident[-4:],'messages':[],'obligations':[],'ownership':[],'closed':False,'state':'evidence_incomplete','partial':True,'language':'Unknown','department':'Unknown','updated':d['observed_at'],'next_deadline':None})
            for c in chats:
                detail=details.get(c['id'],{});person=people.get(detail.get('owner'),{})
                c.update(owner=detail.get('owner'),missed=detail.get('missed',False),assignment_observed_at=detail.get('observed_at'),availability=person.get('label','Unknown / unmapped agent'),assignment_known=detail.get('assignment_known',False))
                c['assignment_stale']=now-detail.get('observed_at',0)>75
                c['unavailable_owner']=bool(person.get('unavailable') and detail.get('provider_state')==2 and not c['assignment_stale'])
                if c['missed']:incidents.append({'id':'missed:'+c['id'],'kind':'missed','chat':c['id'],'message':'Twixor marked this conversation missed. Review it in Twixor.','at':c.get('updated',0)})
                if c['unavailable_owner']:incidents.append({'id':'availability:'+c['id']+':'+str(detail.get('owner')),'kind':'availability','chat':c['id'],'message':'Check assignment to '+str(c['owner'])+' · '+c['availability']+'. Accepted history is partial; confirm the live assignment in Twixor.','at':detail.get('observed_at',0)})
                for o in c['obligations']:
                    if o['resolved'] is None and now>=o['deadline'] and not c['missed']:incidents.append({'id':o['id'],'kind':'sla','chat':c['id'],'message':'Observed unanswered reply exceeds '+str(LIMITS[o['kind']])+' seconds. Provisional until the conversation is reconciled.','at':o['deadline']})
            counts=health.get('counts',{});missed=counts.get('noOfMissedChats',counts.get('missedCount'))
            if missed:incidents.insert(0,{'id':'missed-count:'+datetime.now(DUBAI).date().isoformat()+':'+str(missed),'kind':'missed_count','message':str(missed)+' missed chats reported by Twixor. The linked history may cover a different window.','at':health.get('captured_at',0)})
        commands=[{k:v for k,v in cmd.items() if k!='fingerprint'} for cmd in list(state.get('commands',{}).values())[-40:]]
        return {'mode':mode,'revision':rev,'server_time':now,'health':health,'history':{**state.get('history',{}),**({'reconciled_closed_references':len(suppressed)} if mode=='live' else {})},'availability':{'date':(context or {}).get('date'),'fresh':(context or {}).get('fresh',False)},'incidents':incidents,'conversations':chats,'commands':commands,'roster':list(roster),'me':user.get('agent') or next(iter(roster),'Demo agent'),'coverage':state.get('coverage',{}),'presence':state.get('presence','offline'),'capabilities':(SimulatorProvider() if mode=='simulator' else TwixorObservedProvider()).capabilities(),'alerts':[{**o,'chat':c['id'],'owner':c['owner'] or c['duty_owner'],'provisional':mode=='live'} for c in chats for o in c['obligations'] if o['status'] in ('warning','breached','escalated')],'policy':{**LIMITS,'escalation':300},'notifications':'In-app alerts; optional browser notifications while this monitoring tab is open. Twixor handles round robin and all conversation actions.'}

    def command(self,user,roster,body,ident):
        if body.get('mode')!='simulator':raise ValueError('Live chat actions are unavailable: no verified vendor command contract')
        if not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('A unique command identifier is required')
        action=body.get('action');now=time.time();scope='sim:'+user['username'];fingerprint=hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()
        with self.db.transaction() as q:
            # Lock one simulator workspace; concurrent claims cannot both pass.
            q.execute('INSERT INTO pulse_whatsapp VALUES(?,?,?) ON CONFLICT(scope) DO NOTHING',(scope,0,seal(self.seed(user,roster,now))))
            row=q.execute('SELECT revision,value FROM pulse_whatsapp WHERE scope=?'+(' FOR UPDATE' if self.db.url else ''),(scope,)).fetchone();state=unseal(row['value']);rev=row['revision']
            old=state['commands'].get(ident)
            if old:
                if old['fingerprint']!=fingerprint:raise ValueError('This command ID belongs to a different action')
                return self.result(state,rev,'simulator',user,roster)
            if body.get('revision')!=rev:raise ValueError('This workspace changed. Refresh before trying the action again.')
            if len(state['events'])>=2000 or len(state['commands'])>=1000:raise ValueError('This simulator has reached its demo limit. Reset the demo to continue.')
            c=next((c for c in project(state['events'],now) if c['id']==body.get('chat')),None);actor=user.get('agent') or next(iter(roster),'Demo agent');status='acknowledged'
            def add(kind,**v):state['events'].append(event(ident,body['chat'],kind,now,**v))
            if action=='reset':state=self.seed(user,roster,now)
            elif action=='presence':
                if body.get('presence') not in ('available','busy','break','offline'):raise ValueError('Choose a presence state')
                state['presence']=body['presence']
            elif action=='coverage':
                if user['role']!='supervisor':raise ValueError('Supervisor access required')
                a,b=body.get('primary'),body.get('backup')
                if a not in roster or b not in roster or a==b:raise ValueError('Choose different current primary and backup agents')
                state['coverage']={'primary':a,'backup':b,'at':now,'actor':user['username']}
            else:
                if not c:raise ValueError('Conversation not found')
                if c['closed'] and action!='reopen':raise ValueError('Reopen this demo conversation before acting')
                if action=='claim':
                    if c['owner'] and c['owner']!=actor:raise ValueError('Already assigned. Use supervisor transfer in the simulator.')
                    if state['presence']!='available':raise ValueError('Set simulator presence to available before claiming')
                    add('accepted',actor=actor)
                elif action=='transfer':
                    if user['role']!='supervisor' and c['owner']!=actor:raise ValueError('Only the current agent may transfer this conversation')
                    if body.get('to') not in roster or body['to']==c['owner']:raise ValueError('Choose a different current agent')
                    add('transfer',actor=body['to'])
                elif action in ('send','note','receive'):
                    text=body.get('text')
                    if not isinstance(text,str) or not 1<=len(text.strip())<=2000:raise ValueError('Enter 1–2,000 characters')
                    if user['role']=='agent' and c['owner']!=actor and action!='receive':raise ValueError('Claim this conversation first')
                    status=body.get('outcome','sent') if action=='send' else 'acknowledged'
                    if status not in ('sent','pending','failed','unknown','acknowledged'):raise ValueError('Unsupported simulator outcome')
                    if action!='send' or status=='sent':add('agent' if action=='send' else 'note' if action=='note' else 'customer',body=text.strip(),actor=actor)
                elif action in ('close','reopen'):
                    if user['role']=='agent' and c['owner']!=actor:raise ValueError('Only the current agent may close or reopen')
                    add('closed' if action=='close' else 'reopened',actor=actor,duty_owner=state['coverage'].get('primary'))
                else:raise ValueError('Unsupported simulator action')
            state['commands'][ident]={'id':ident,'action':action,'chat':body.get('chat'),'state':status,'at':now,'fingerprint':fingerprint,'actor':user['username']}
            q.execute('UPDATE pulse_whatsapp SET revision=?,value=? WHERE scope=? AND revision=?',(rev+1,seal(state),scope,rev))
        return self.result(state,rev+1,'simulator',user,roster)

    def collect(self,user,roster,sources,context=None):
        if user['role']!='supervisor':raise ValueError('Supervisor access required')
        with event_lease(self.db):
            sample=None;history=None;error=None;history_error=None
            try:
                client=sources.client('twixor')
                sample=TwixorObservedProvider().collect(client)
            except Exception as exc:
                from cloud_live import failure
                code,message=failure(exc);error={'state':'unavailable','code':code,'message':message,'attempted_at':time.time()}
            if sample:
                try:history=history_sample(client,context)
                except Exception:history_error='Conversation history could not be reconciled. Previous details kept; provider counters remain separate.'
            with self.db.transaction() as q:
                q.execute('INSERT INTO pulse_whatsapp VALUES(?,?,?) ON CONFLICT(scope) DO NOTHING',('live',0,seal({'events':[],'commands':{},'health':{'state':'not_connected'}})))
                row=q.execute('SELECT revision,value FROM pulse_whatsapp WHERE scope=?'+(' FOR UPDATE' if self.db.url else ''),('live',)).fetchone();state=unseal(row['value']);now=time.time()
                if sample:
                    secret=os.environ['PULSE_DATA_KEY'].encode()
                    def keyed(s):return hmac.new(secret,str(s).encode(),hashlib.sha256).hexdigest()[:24]
                    known={e['id']:e for e in state['events'] if now-86400<=e['at']<=now+60}
                    for e in sample['events']+(history['events'] if history else []):
                        if not now-86400<=e['at']<=now+60:continue
                        safe={k:e[k] for k in ('kind','at')}
                        safe.update(id=keyed(e['id']),chat=keyed(e['chat']),actor=None,body=str(e.get('body',''))[:2000])
                        old=known.get(safe['id'])
                        if old and any(old[k]!=safe[k] for k in ('kind','at','chat')):raise ValueError('Conflicting observed message ID; previous evidence retained for review')
                        known[safe['id']]=safe
                    details={k:v for k,v in state.get('details',{}).items() if v.get('observed_at',0)>=now-86400}
                    closed={k:v for k,v in state.get('closed_refs',{}).items() if now-86400<=v.get('observed_at',0)<=now+60}
                    if history:
                        for d in history['details']:
                            ident=keyed(d['chat']);details[ident]={k:v for k,v in d.items() if k!='chat'}
                        relevant={e['chat'] for e in known.values()}|set(details)
                        for reference in history.get('closed',[]):
                            ident=keyed(reference['chat'])
                            if ident in relevant:closed[ident]={'observed_at':reference['observed_at']}
                        state['history']=history['history']
                    elif history_error:state['history']={**state.get('history',{}),'state':'stale','message':history_error}
                    # Include metadata-only references without inventing message/queue events.
                    state['details']=details;state['closed_refs']=closed
                    state['events']=sorted(known.values(),key=lambda e:e['at'])[-2000:]
                    state['health']={k:v for k,v in sample.items() if k!='events'}
                    state['health'].update(state='partial',message='Read-only Twixor monitoring. Counters are provider totals; linked conversation evidence is partial. All handling and round robin stay in Twixor.')
                else:state['health']={**state['health'],**error}
                q.execute('UPDATE pulse_whatsapp SET revision=?,value=? WHERE scope=?',(row['revision']+1,seal(state),'live'))
        return self.view(user,roster,'live',context)
