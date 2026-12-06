"""Authenticated cloud dashboard with direct manual operations and migration support."""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import uuid
import logging
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlencode
from auth import Auth, AGENTS, agent_report, digest
from cloud_store import Database

STATIC=Path(__file__).resolve().parent/'static'
DUBAI=timezone(timedelta(hours=4))
READS={'/api/analytics','/api/schedules','/api/schedules/day','/api/supervisor','/api/fair-play','/api/connections','/api/rosters','/api/outbound','/api/zoho/config','/api/zoho/schema'}
WRITES={'/api/operations-policy','/api/crm/refresh','/api/schedules/review','/api/supervisor','/api/fair-play/settings','/api/fair-play/request','/api/fair-play/cancel','/api/fair-play/audit','/api/connections','/api/connections/schedule','/api/live','/api/rosters','/api/career/sync','/api/zoho/config'}
ASSETS={p.name for p in STATIC.iterdir() if p.suffix in ('.js','.css','.png')}

def canonical(path, query):
    if path in ('/api/analytics','/api/podium','/api/outbound'):
        outbound=path=='/api/outbound'
        path='/api/analytics';today=datetime.now(DUBAI).date();end=query.get('to',[(today-timedelta(days=1)).isoformat()])[0];start=query.get('from',[end[:8]+'01'])[0]
        a,b=datetime.fromisoformat(start).date(),datetime.fromisoformat(end).date()
        if a.isoformat()!=start or b.isoformat()!=end or not 0<=(b-a).days<=365:raise ValueError('Choose an ordered range of up to 366 days')
        params={'from':start,'to':end}
        group='outbound' if outbound else query.get('group',['qualifiers'])[0]
        if group not in ('qualifiers','outbound'):raise ValueError('Choose qualifier or outbound reporting')
        if group!='qualifiers':params['group']=group
        if query.get('days'):
            days=sorted(set(query['days'][0].split(',')))
            if len(days)>366 or any(d<start or d>end or datetime.fromisoformat(d).date().isoformat()!=d for d in days):raise ValueError('Invalid selected dates')
            params['days']=','.join(days)
    elif path=='/api/schedules':
        month=query.get('month',[datetime.now(DUBAI).strftime('%Y-%m')])[0]
        if datetime.strptime(month,'%Y-%m').strftime('%Y-%m')!=month:raise ValueError('Invalid month')
        params={'month':month}
    elif path in ('/api/schedules/day','/api/supervisor','/api/fair-play'):
        day=query.get('date',[datetime.now(DUBAI).date().isoformat()])[0]
        if datetime.fromisoformat(day).date().isoformat()!=day:raise ValueError('Invalid date')
        params={'date':day}
    else:params={}
    return path+('?' + urlencode(params) if params else '')

def safe_result(kind, value):
    if not isinstance(value,dict):raise ValueError('Expected a structured worker result')
    # The worker sends aggregate projections, never report files or credentials.
    forbidden={'password','client_secret','access_token','refresh_token','phone','mobile','email','customer_name','customer','callId','caller_phone','callee_phone','detail','credentials','cookie','token','verification','source_ids','employee_id','employee_number','user_id'}
    def scrub(v):
        if isinstance(v,dict):return {k:scrub(x) for k,x in v.items() if k not in forbidden}
        if isinstance(v,list):return [scrub(x) for x in v]
        return v
    # Call numbers have a separate encrypted, short-lived result path.
    if kind=='call-number':return {k:value.get(k) for k in ('number','message')}
    return scrub(value)

def crypt(value, decrypt=False):
    from cryptography.fernet import Fernet
    key=os.environ.get('PULSE_DATA_KEY','')
    if len(key)<32:raise ValueError('Set PULSE_DATA_KEY before enabling call-number lookups')
    cipher=Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))
    return json.loads(cipher.decrypt(value.encode())) if decrypt else cipher.encrypt(json.dumps(value).encode()).decode()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def unavailable(self,error,action=False):
        reference=uuid.uuid4().hex[:12]
        # Never log exception messages: database errors can contain credentials.
        logging.error('Pulse unavailable ref=%s type=%s',reference,type(error).__name__)
        quota='quota' in str(error).lower()
        message='The cloud database has reached its provider quota. A supervisor needs to restore database access.' if quota else 'Pulse cannot reach its cloud storage. Please retry after the database connection is restored.'
        if action:message+=' The action was not confirmed; check its status before submitting it again.'
        return self.send({'error':message,'code':'storage_quota' if quota else 'storage_unavailable','reference':reference},503)

    def send(self,value,status=200,kind='application/json; charset=utf-8',cookie=None,location=None):
        body=value if isinstance(value,bytes) else (json.dumps(value,allow_nan=False) if kind.startswith('application/json') else value).encode()
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if cookie:self.send_header('Set-Cookie',cookie)
        if location:self.send_header('Location',location)
        self.end_headers();self.wfile.write(body)

    def setup(self):
        super().setup();self.db=None;self.auth=None;self.user=None

    def init(self):
        self.db=getattr(self.server,'pulse_db',None) or Database();self.auth=Auth(self.db);self.user=self.auth.session(self.headers.get('Cookie'))
        from cloud_engine import Engine
        self.engine=Engine(self.db)

    def require(self,supervisor=False):
        if not self.user:self.send({'error':'Sign in to Pulse'},401);return False
        if self.user['must_change'] and urlsplit(self.path).path not in ('/api/auth/password','/api/auth/me','/api/bootstrap','/api/auth/logout'):
            self.send({'error':'Change your temporary password before opening reports','change_password':True},403);return False
        if self.user['role']=='agent' and not self.engine.agent_group(self.user.get('agent')) and urlsplit(self.path).path not in ('/api/auth/logout','/api/auth/password','/api/auth/me'):
            self.send({'error':'Your roster identity is archived. Ask your supervisor.'},403);return False
        if supervisor and self.user['role']!='supervisor':self.send({'error':'Supervisor access required'},403);return False
        return True

    def asset(self,name):
        import mimetypes
        return self.send((STATIC/name).read_bytes(),kind=(mimetypes.guess_type(name)[0] or 'application/octet-stream')+('; charset=utf-8' if not name.endswith('.png') else ''))

    def queue_read(self,key):
        # Coalesce the same request while queued/claimed; cache never fabricates zeros.
        ident=digest('read|'+key+'|'+str(int(time.time())//120))[:32]
        # Read-job result ownership is fixed; agents read only sanitized cached data.
        return self.db.enqueue('read',{'key':key},'system',ident)

    def cached(self,key,restricted=False):
        if self.engine.active():
            cache_key=key+'|roster:'+self.engine.roster_revision()
            found=self.db.cache(cache_key);updated=int(time.time())
            try:
                if key not in ('/api/connections','/api/zoho/schema') and found and updated-found['at']<30:value=found['data'];updated=found['at']
                else:
                    value=self.engine.view(key)
                    if key!='/api/connections':value=safe_result('read',value)
                    self.db.put(cache_key,value)
            except Exception:
                found=self.db.cache(cache_key)
                if not found:raise
                value={**found['data'],'cloud_warning':'Cloud report could not be rebuilt; previous snapshot is shown'}
                updated=found['at']
            if restricted:value=agent_report(value,self.user['agent'])
            recovery=self.db.cache('cloud-recovery')
            if recovery and recovery['data'].get('incomplete'):value={**value,'cloud_warning':recovery['data']['message']}
            return self.send({**value,'hosted':{'mode':'cloud-manual','updated_at':updated}})
        found=self.db.cache(key)
        if not found or int(time.time())-found['at']>120:self.queue_read(key)
        if not found:return self.send({'error':'Your connected worker is preparing this view. It will appear automatically when the worker connects.','pending':True},503)
        value=agent_report(found['data'],self.user['agent']) if restricted else found['data']
        value={**value,'hosted':{'updated_at':found['at'],'worker':self.db.cache('worker-status')['data'] if self.db.cache('worker-status') else None}}
        return self.send(value)

    def do_GET(self):
        try:
            path=urlsplit(self.path).path;query=parse_qs(urlsplit(self.path).query)
            if path[1:] in ASSETS:return self.asset(path[1:])
            if path in ('/login','/setup'):return self.asset('login.html')
            if path=='/zoho-return':return self.asset('zoho-return.html')
            self.init()
            if path=='/api/health':return self.send({'ok':True,'mode':'cloud-manual' if self.engine.active() else 'hosted'})
            if path=='/api/zoho/callback':
                from cloud_zoho import Zoho
                try:Zoho(self.engine.runtime).callback(query,self.headers.get('Cookie'));target='/zoho-return?result=connected'
                except Exception:target='/zoho-return?result=review'
                return self.send('',302,kind='text/plain',location=target,cookie='pulse_zoho=; Path=/api/zoho/callback; Secure; HttpOnly; SameSite=Lax; Max-Age=0')
            if path=='/api/auth/setup':return self.send({'needed':self.auth.setup_needed()})
            if path in ('/','/portal','/accounts','/connections','/hosting','/outbound','/whatsapp','/profile','/performance'):
                if not self.user:return self.send('',302,kind='text/plain',location='/login')
                if self.user['must_change']:return self.send('',302,kind='text/plain',location='/login#password')
                if path in ('/profile','/performance'):return self.asset('profile.html' if path=='/profile' else 'performance.html')
                if self.user['role']=='supervisor' and path in ('/whatsapp','/outbound','/connections','/hosting'):
                    target={'/whatsapp':'live','/outbound':'outbound','/connections':'connections','/hosting':'connections'}[path]
                    return self.send('',302,kind='text/plain',location='/'+('?' + urlsplit(self.path).query if urlsplit(self.path).query else '')+'#'+target)
                if self.user['role']=='agent':return self.asset('portal.html') if path in ('/','/portal') else self.send({'error':'Supervisor access required'},403)
                if self.engine.active() and path in ('/connections','/hosting'):return self.asset('cloud-connections.html')
                return self.asset({'/':'daily.html','/portal':'portal.html','/accounts':'accounts.html','/connections':'hosting.html','/hosting':'hosting.html','/outbound':'outbound.html'}[path])
            if not self.require(path not in ('/api/auth/me','/api/bootstrap','/api/podium','/api/coverage','/api/performance','/api/notifications','/api/auth/profile','/api/auth/avatar')):return
            if path in ('/api/auth/me','/api/bootstrap'):return self.send({'user':{k:v for k,v in self.user.items() if k!='csrf'},'csrf':self.user['csrf'],'today':datetime.now(DUBAI).date().isoformat(),'mode':'cloud-manual' if self.engine.active() else 'hosted','roster':self.engine.roster_names(),'group':self.engine.agent_group(self.user.get('agent')) if self.user['role']=='agent' else 'qualifiers'})
            if path=='/api/auth/profile':return self.send(self.auth.profile(self.user))
            if path=='/api/auth/avatar':
                try:photo=self.auth.avatar(self.user,query.get('username',[None])[0])
                except PermissionError:return self.send({'error':'Your own profile photo is available here'},403)
                return self.send(photo,kind='image/png') if photo else self.send({'error':'No profile photo'},404)
            if path=='/api/coverage':return self.send(self.engine.coverage())
            if path=='/api/operations-policy':return self.send(self.engine.operations_policy())
            if path=='/api/notifications':return self.send(self.engine.notifications(self.user))
            if path=='/api/performance':
                today=datetime.now(DUBAI).date();end=query.get('to',[(today-timedelta(days=1)).isoformat()])[0];start=query.get('from',[end[:8]+'01'])[0]
                names=query.get('names',[''])[0].split(',') if query.get('names',[''])[0] else None
                if self.user['role']=='agent':
                    if names and names!=[self.user['agent']]:return self.send({'error':'Use your own performance detail'},403)
                    names=[self.user['agent']]
                return self.send(safe_result('performance',self.engine.performance(start,end,names,query.get('comparison',['day'])[0])))
            if path=='/api/zoho/authorize':
                if not self.engine.active():raise ValueError('Cloud mode must be activated first')
                from cloud_zoho import Zoho
                url,cookie=Zoho(self.engine.runtime).authorize(os.environ['PULSE_PUBLIC_ORIGIN'],self.user['username'])
                return self.send('',302,kind='text/plain',location=url,cookie=cookie)
            if path=='/api/auth/accounts':return self.send({'accounts':self.auth.accounts(),'roster':self.engine.roster_names()})
            if path=='/api/podium':
                if self.user['role']=='agent':
                    group=self.engine.agent_group(self.user['agent'])
                    if not group:return self.send({'error':'Your roster identity is archived; ask your supervisor'},403)
                    if query.get('group',[group])[0]!=group:return self.send({'error':'Use your own team Podium'},403)
                    query['group']=[group]
                return self.cached(canonical(path,query),self.user['role']=='agent')
            if path=='/api/whatsapp':
                from whatsapp_center import Center
                return self.send(Center(self.db).view(self.user,self.engine.roster_names(),'live',self.engine.chat_context()))
            if path in READS:return self.cached(canonical(path,query))
            if path=='/api/operations':return self.send({'operations':self.db.active_jobs(),'now':int(time.time())})
            if path=='/api/hosting':return self.send(self.engine.status() if self.engine.active() else {'mode':'hosted','worker':self.db.cache('worker-status'),'jobs':self.db.jobs(),'numbers_enabled':len(os.environ.get('PULSE_DATA_KEY',''))>=32})
            if path.startswith('/api/jobs/'):
                ident=path.rsplit('/',1)[-1];job=self.db.job(ident)
                if not job:return self.send({'error':'Request not found'},404)
                if job['kind']=='call-number' and job['result'] and 'encrypted' in job['result']:job['result']=crypt(job['result']['encrypted'],True)
                return self.send({k:job.get(k) for k in ('id','state','result','created','expires')})
            if path=='/api/schedules/call-number':
                if len(os.environ.get('PULSE_DATA_KEY',''))<32:raise ValueError('Call-number display awaits encrypted storage setup')
                day=query.get('date',[''])[0];ident=query.get('id',[''])[0]
                datetime.fromisoformat(day)
                if not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('Select a call activity')
                if self.engine.active():
                    with self.engine.runtime.workspace(mutate=True) as (root,persist):return self.send(self.engine.sources.call_number(root,day,ident))
                job=self.db.enqueue('call-number',{'date':day,'id':ident},self.user['username'],uuid.uuid4().hex,120)
                return self.send({'pending':True,'job_id':job['id']},202)
            self.send({'error':'Not found'},404)
        except (ValueError,KeyError,TypeError):self.send({'error':'Invalid request or missing secure configuration'},400)
        except Exception as e:self.unavailable(e)

    def body(self):
        size=int(self.headers.get('Content-Length','0'))
        if not 0<size<=4_000_000 or 'application/json' not in self.headers.get('Content-Type',''):raise ValueError('Expected JSON within the 4 MB request limit')
        value=json.loads(self.rfile.read(size))
        if not isinstance(value,dict):raise ValueError('Expected an object')
        return value

    def worker_valid(self):
        token=self.headers.get('Authorization','').removeprefix('Bearer ')
        with self.db.transaction() as db:
            return db.execute('SELECT token FROM pulse_workers WHERE token=?',(digest(token),)).fetchone() is not None

    def worker(self,path,body):
        if not self.worker_valid():return self.send({'error':'Worker pairing required'},401)
        if path=='/api/worker/import':return self.send(self.engine.import_data(body))
        if self.engine.active():return self.send({'error':'Cloud manual mode is active; the local bridge is disabled'},410)
        self.db.purge()
        if path=='/api/worker/check':return self.send({'ok':True})
        if path=='/api/worker/poll':
            status=safe_result('status',body.get('status',{}));status['last_seen']=int(time.time());self.db.put('worker-status',status)
            return self.send({'job':self.db.claim()})
        if path=='/api/worker/publish':
            key=body.get('key','');p=urlsplit(key).path
            if p not in READS or canonical(p,parse_qs(urlsplit(key).query))!=key:raise ValueError('Unknown report projection')
            self.db.put(key,safe_result('read',body.get('value')))
            return self.send({'saved':True})
        if path=='/api/worker/ack':
            ident=body.get('id','');job=self.db.job(ident)
            if not job or job['state']!='claimed':raise ValueError('Request is not claimed')
            result=safe_result(job['kind'],body.get('result',{}))
            if job['kind']=='call-number' and result.get('number'):
                if not re.fullmatch(r'\+?[0-9 ()-]{5,28}',result['number']):raise ValueError('Invalid number projection')
                result={'encrypted':crypt(result)}
            self.db.finish(ident,result,body.get('state','done'));return self.send({'saved':True})
        return self.send({'error':'Not found'},404)

    def do_POST(self):
        try:
            self.init();path=urlsplit(self.path).path;body=self.body()
            if path in ('/api/worker/check','/api/worker/poll','/api/worker/publish','/api/worker/ack','/api/worker/import'):return self.worker(path,body)
            expected=getattr(self,'expected_origin',None) or os.environ.get('PULSE_PUBLIC_ORIGIN') or ('https://'+os.environ['VERCEL_URL'] if os.environ.get('VERCEL_URL') else getattr(self.server,'pulse_origin',''))
            if not expected or self.headers.get('Origin')!=expected:return self.send({'error':'Origin rejected'},403)
            if path=='/api/auth/setup':return self.send(self.auth.setup(body))
            if path=='/api/recovery/import':
                # One-time recovery into an empty database, authenticated by the
                # existing server-only setup key. Never overwrites an active site.
                key=os.environ.get('PULSE_SETUP_KEY','')
                if len(key)<32 or not secrets.compare_digest(str(body.get('key','')),key):raise ValueError('Recovery authorization required')
                if self.db.url and '.supabase.' not in self.db.url:raise ValueError('Recovery requires the new Supabase destination')
                if self.engine.active():raise ValueError('Recovery is closed; online decisions cannot be overwritten')
                action=body.get('action');staged=self.db.cache('recovery-staging')
                if action=='begin':
                    if not staged and not self.auth.setup_needed():raise ValueError('Recovery requires an empty destination')
                    self.db.put('recovery-staging',{'started':int(time.time())})
                    return self.send({'saved':True})
                if not staged:raise ValueError('Begin recovery before importing')
                if action=='accounts':
                    from auth import clean_username
                    rows=body.get('accounts')
                    if not isinstance(rows,list) or not 1<=len(rows)<=100:raise ValueError('Invalid recovery accounts')
                    valid=[]
                    for row in rows:
                        name=clean_username(row.get('username'));encoded=row.get('password','')
                        if not re.fullmatch(r'(?:[1-9][0-9]{5}|1[01][0-9]{5}|1200000):[a-f0-9]{32}:[a-f0-9]{64}',encoded):raise ValueError('Invalid password hash')
                        role=row.get('role');agent=row.get('agent')
                        if role not in ('supervisor','agent') or role=='agent' and agent not in self.engine.roster_names():raise ValueError('Invalid account role or reporting identity')
                        if row.get('active') not in (0,1) or row.get('must_change') not in (0,1):raise ValueError('Invalid account flags')
                        valid.append((name,encoded,role,agent,row['active'],row['must_change']))
                    if not any(r[2]=='supervisor' and r[4] for r in valid):raise ValueError('An active supervisor is required')
                    with self.db.transaction() as q:
                        for row in valid:q.execute('INSERT INTO pulse_users VALUES(?,?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET password=excluded.password,role=excluded.role,agent=excluded.agent,active=excluded.active,must_change=excluded.must_change',row)
                    return self.send({'saved':True,'accounts':len(valid)})
                if action=='artifacts':
                    values=body.get('artifacts')
                    if not isinstance(values,list) or not 1<=len(values)<=20:raise ValueError('Import up to 20 artifacts per request')
                    for value in values:self.engine.import_data({**value,'action':'artifact'})
                    return self.send({'saved':True,'artifacts':len(values)})
                if action=='correlation-key':return self.send(self.engine.import_data({'action':'credentials','provider':'correlation-key','value':body.get('value')}))
                if action=='activate':
                    self.db.put('cloud-recovery',{'incomplete':True,'message':'Restored from the local recovery copy through 15 October 2026. Newer hosted decisions and account changes may be missing. Fair Play stays paused until the original allocation history is reconciled.'})
                    self.db.put('cloud-allocation-paused',{'paused':True})
                    return self.send(self.engine.import_data({'action':'activate','protected_count':body.get('protected_count')}))
                raise ValueError('Unknown recovery step')
            if path=='/api/auth/login':
                token,user=self.auth.login(body,self.headers.get('X-Forwarded-For',self.client_address[0]).split(',')[0].strip())
                secure='; Secure' if expected.startswith('https://') else ''
                return self.send({'user':{k:v for k,v in user.items() if k!='csrf'}},cookie='pulse_session='+token+'; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800'+secure)
            if not self.require(path not in ('/api/auth/logout','/api/auth/password','/api/auth/profile','/api/whatsapp/command')):return
            if not secrets.compare_digest(self.headers.get('X-Pulse-Token',''),self.user['csrf']):return self.send({'error':'Session changed; reload and try again'},403)
            if path=='/api/auth/logout':self.auth.logout(self.headers.get('Cookie'));return self.send({'saved':True},cookie='pulse_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0')
            if path=='/api/auth/password':return self.send(self.auth.change_password(body,self.user))
            if path=='/api/auth/profile':
                try:return self.send(self.auth.save_profile(body,self.user))
                except ValueError as error:return self.send({'error':str(error)},400)
            if path in ('/api/whatsapp/command','/api/whatsapp/refresh'):
                from whatsapp_center import Center
                center=Center(self.db)
                if path.endswith('/command'):return self.send({'error':'WhatsApp is monitoring only. Manage conversations in Twixor.'},410)
                if not self.engine.active():raise ValueError('Use the hosted cloud Twixor connection for event monitoring')
                return self.send(center.collect(self.user,self.engine.roster_names(),self.engine.sources,self.engine.chat_context()))
            if path=='/api/auth/accounts':return self.send(self.auth.save_account(body,self.user,roster=self.engine.roster_names()))
            if path=='/api/worker/pair':
                if self.engine.active():raise ValueError('Cloud manual mode does not use local worker pairing')
                token=secrets.token_urlsafe(40)
                with self.db.transaction() as db:db.execute('DELETE FROM pulse_workers');db.execute('INSERT INTO pulse_workers VALUES(?,?)',(digest(token),int(time.time())))
                return self.send({'token':token,'message':'Shown once. Paste into the local Pulse hosting screen. Pairing again revokes the previous worker.'})
            if path=='/api/operations/cancel':
                ident=str(body.get('id',''))
                if not re.fullmatch('[a-f0-9]{32}',ident) or not any(j['id']==ident for j in self.db.active_jobs()):raise ValueError('That operation already finished')
                self.db.put('op-cancel:'+ident,{'at':int(time.time()),'by':self.user['username']})
                return self.send({'saved':True,'message':'Stopping safely after the current step. Completed work is kept.'})
            if path not in WRITES:return self.send({'error':'Not found'},404)
            if self.engine.active():
                ident=self.headers.get('X-Pulse-Request','')
                if not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('A unique request identifier is required')
                if path!='/api/connections' and any(k in body for k in ('password','username','client_secret','token','cookie')):raise ValueError('Use the dedicated cloud connection form')
                return self.send(self.engine.action(path,body,self.user['username'],ident))
            if path=='/api/connections' and (body.get('action')!='collect' or body.get('provider') not in ('brightpattern','twixor','greythr')):raise ValueError('Reconnect vendor accounts from the local Pulse connections screen')
            if path=='/api/fair-play/request' and body:body={}
            if any(k in body for k in ('password','username','email','token','cookie')):raise ValueError('Credentials remain on the local worker')
            ident=self.headers.get('X-Pulse-Request','')
            if not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('A unique request identifier is required')
            job=self.db.enqueue(path,body,self.user['username'],ident)
            return self.send({'pending':True,'job_id':job['id'],'message':'Queued for the connected worker. Each action is claimed once.'},202)
        except (ValueError,KeyError,TypeError) as e:self.send({'error':str(e)},400)
        except Exception as e:self.unavailable(e,True)
