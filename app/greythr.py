"""GreytHR roster retrieval and qualifier-only schedule projection."""
import json,re
import base64,hashlib,secrets,urllib.request,urllib.parse,urllib.error,ssl,http.cookiejar
from pathlib import Path
from datetime import datetime,timedelta
from source_clients import HTTP,Challenge,SourceError,Cancelled,DUBAI
from native_reports import AGENTS,ALIASES

class GreytHR(HTTP):
    def __init__(self,saved=None):
        super().__init__('https://ibtevolve.me.greythr.com',saved)
        self.access_token=(saved or {}).get('access_token','')
        self.challenge=(saved or {}).get('challenge',{})
        self.auth_method=(saved or {}).get('auth_method','http')
        self.browser_user_agent=(saved or {}).get('browser_user_agent','')
    def state(self):return {'access_token':self.access_token,'cookies':self.cookie_state(),'challenge':self.challenge,'auth_method':self.auth_method,'browser_user_agent':self.browser_user_agent}
    @staticmethod
    def request_cookie(req,name):
        # Parse only the required cookie. An unrelated JSON preference cookie
        # can make SimpleCookie reject the entire valid browser Cookie header.
        match=re.search(r'(?:^|;\s*)'+re.escape(name)+r'=([^;]*)',req.get_header('Cookie',''))
        return match.group(1).strip().strip('"') if match else ''
    def tenant_request(self,url,body=None,headers=None):
        tenant=urllib.parse.urlsplit(url).netloc==urllib.parse.urlsplit(self.origin).netloc
        h={'Accept':'application/json' if tenant else 'text/html,application/json','Referer':self.origin+'/'}
        if tenant:h['X-Requested-With']='XMLHttpRequest'
        if body is not None:h.update({'Content-Type':'application/json',**({'Origin':self.origin} if tenant else {})})
        # OAuth redirects are browser navigations, not cross-origin XHRs. Sending
        # a tenant Origin header to the separate auth host invokes its CORS deny.
        req=urllib.request.Request(url,data=json.dumps(body).encode() if body is not None else None,headers={**h,**(headers or {})})
        # Match the tenant Angular client's cookie-to-header XSRF protocol.
        # CookieJar selects only unexpired cookies valid for this URL.
        self.cookies.add_cookie_header(req)
        # The ESS roster client uses csrf-token -> CSRF-TOKEN, distinct from
        # Angular's default XSRF header used by the login frontend.
        if tenant and urllib.parse.urlsplit(url).path.startswith('/v3/') and self.request_cookie(req,'csrf-token'):
            token=urllib.parse.unquote(self.request_cookie(req,'csrf-token'))
            if len(token)>4096 or any(ord(c)<32 or ord(c)>126 for c in token):raise SourceError('GreytHR session verification cookie is invalid; reconnect')
            req.add_header('CSRF-TOKEN',token)
        if body is not None and urllib.parse.urlsplit(url).netloc==urllib.parse.urlsplit(self.origin).netloc:
            if self.request_cookie(req,'XSRF-TOKEN'):
                token=urllib.parse.unquote(self.request_cookie(req,'XSRF-TOKEN'))
                if len(token)>4096 or any(ord(c)<32 or ord(c)>126 for c in token):raise SourceError('GreytHR session verification cookie is invalid; reconnect')
                req.add_header('X-XSRF-TOKEN',token)
        return req
    def login(self,username,password,**kwargs):
        from greythr_browser import available,authenticate
        if available() and not kwargs.get('otp'):
            state=authenticate(username,password)
            fresh=GreytHR(state)
            fresh.check()  # The existing non-empty verification-cookie guard remains.
            self.cookies=fresh.cookies;self.opener=fresh.opener;self.access_token=fresh.access_token
            self.auth_method='browser';self.browser_user_agent=fresh.browser_user_agent;self.challenge={}
            return
        # Follow the deployed UAS OAuth/PKCE flow. Only the tenant and its two
        # published authentication hosts may receive requests or redirects.
        allowed={'ibtevolve.me.greythr.com','auth.me.greythr.com','uas.me.greythr.com'}
        if not kwargs.get('otp'):
            # Start a new dedicated integration session. Old Hydra/tenant cookies
            # can otherwise bind a fresh challenge to an expired login or user.
            self.cookies.clear();self.access_token='';self.challenge={}
        class Redirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(inner,req,fp,code,msg,headers,newurl):
                u=urllib.parse.urlsplit(newurl)
                if u.scheme!='https' or u.netloc not in allowed:raise SourceError('Unexpected GreytHR authentication redirect')
                return super().redirect_request(req,fp,code,msg,headers,newurl)
        opener=urllib.request.build_opener(Redirect(),urllib.request.HTTPCookieProcessor(self.cookies),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(Path(__file__).parent/'certs/public-roots.pem'))))
        def request(url,body=None,headers=None,step='authentication redirect'):
            u=urllib.parse.urlsplit(url)
            if u.scheme!='https' or u.netloc not in allowed:raise SourceError('Unexpected GreytHR authentication host')
            try:
                with opener.open(self.tenant_request(url,body,headers),timeout=20) as r:return r.geturl(),r.read(2_000_000)
            except urllib.error.HTTPError as error:
                # Never expose response text: it can contain tokens, contact data
                # or the submitted account. Retain only a fixed diagnostic class.
                detail=error.read(16384).decode('utf-8','replace').lower();status=error.code;error.close()
                if any(s in detail for s in ('invalid origin','origin not allowed','invalid domain','domain not allowed','outside the domain','cross-origin','invalid referer','invalid cors')):
                    reason='The tenant rejected the request origin or domain; ask HR to verify integration access.'
                elif status==429:reason='Too many sign-in attempts. Wait before reconnecting.'
                elif status>=500:reason='GreytHR is unavailable. Retry the connection later.'
                else:reason='Reconnect in Connections; verify the saved credentials and any SSO or MFA requirement.'
                raise SourceError(f'GreytHR {step} returned HTTP {status}. {reason}') from None
            except (urllib.error.URLError,TimeoutError):
                raise SourceError(f'GreytHR {step} could not be reached securely. Retry the connection.') from None
        if kwargs.get('otp'):
            c=self.challenge
            if not c.get('otp_session'):raise SourceError('Connect GreytHR before submitting a verification code')
            verifier,state,login_challenge=c['verifier'],c['state'],c['login_challenge']
            result=json.loads(request(self.origin+'/uas/v1/mfa/otp/validate',{'sessionId':c['otp_session'],'otp':kwargs['otp']},{'X-OAUTH-CHALLENGE':login_challenge},step='verification')[1])
        else:
            config=json.loads(request(self.origin+'/uas/v1/session-config',step='session configuration')[1])
            discovery=json.loads(request(config['hydraFrontendServer'].rstrip('/')+'/.well-known/openid-configuration',step='OAuth discovery')[1])
            verifier=secrets.token_urlsafe(48);state=secrets.token_urlsafe(24)
            challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            params={'response_type':'code','client_id':config['hydraClient'],'redirect_uri':config['oAuthRedirectUrl'],'scope':'openid offline','state':state,'nonce':secrets.token_urlsafe(24),'code_challenge':challenge,'code_challenge_method':'S256','access_id':config['accessId']}
            url,_=request(discovery['authorization_endpoint']+'?'+urllib.parse.urlencode(params),step='OAuth sign-in redirect')
            login_challenge=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get('login_challenge',[''])[0]
            if not login_challenge:raise SourceError('GreytHR did not return a login challenge; interactive sign-in is required')
            headers={'X-OAUTH-CHALLENGE':login_challenge}
            request(self.origin+'/uas/v1/initiate-login/'+login_challenge,headers=headers,step='login initialization')
            from cryptography.hazmat.primitives.serialization import load_pem_public_key
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric.padding import OAEP,MGF1
            key=load_pem_public_key((Path(__file__).parent/'certs/greythr-login-public.pem').read_bytes())
            enc=base64.b64encode(key.encrypt(password.encode(),OAEP(MGF1(hashes.SHA256()),hashes.SHA256(),None))).decode()
            result=json.loads(request(self.origin+'/uas/v1/login',{'userName':username,'password':enc},headers,step='credential verification')[1])
        redirect=result.get('redirectUrl')
        if not redirect:raise SourceError('GreytHR did not accept sign-in; verify your credentials')
        if urllib.parse.urlsplit(redirect).path.rstrip('/')=='/uas/portal/auth/mfa':
            self.challenge={'verifier':verifier,'state':state,'login_challenge':login_challenge,'otp_session':result.get('message')}
            raise Challenge('otp','GreytHR requires the verification code sent to your registered contact')
        url,_=request(urllib.parse.urljoin(self.origin,redirect),step='OAuth callback');query=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        code=query.get('code',[''])[0]
        if not code:raise SourceError('GreytHR sign-in did not return an authorization code')
        if query.get('state',[''])[0]!=state:raise SourceError('GreytHR OAuth state mismatch')
        # The deployed callback exchanges the code server-side and sets the
        # tenant access-token cookie, using these headers.
        _,raw=request(self.origin+'/uas/v1/initiate/token-request',{}, {'CODE':code,'PKCE-verifier':verifier},step='token exchange')
        try:exchange=json.loads(raw)
        except ValueError:raise SourceError('GreytHR token exchange response changed; reconnect') from None
        # The official redirect-callback follows targetUrl after setting the
        # OAuth cookie. That portal visit initializes the legacy app/CSRF session.
        target=exchange.get('targetUrl','') if isinstance(exchange,dict) else ''
        if not isinstance(target,str) or len(target)>2000 or target.startswith('//') or '\\' in target:raise SourceError('Unexpected GreytHR portal return path')
        portal=urllib.parse.urljoin(self.origin+'/',target)
        if urllib.parse.urlsplit(portal).netloc!=urllib.parse.urlsplit(self.origin).netloc:raise SourceError('Unexpected GreytHR portal return host')
        request(portal,step='portal session initialization')
        self.access_token=next((c.value for c in self.cookies if c.name=='access_token' and c.domain.lstrip('.') in allowed),'')
        self.check()
        self.challenge={}
    def api(self,path,payload=None):
        if getattr(self,'cancel_event',None) is not None and self.cancel_event.is_set():raise Cancelled('Collection cancelled. Saved reports and credentials were kept.')
        if not self.access_token:raise Challenge('login','GreytHR sign-in is required')
        if not path.startswith('/v3/api/'):raise SourceError('Unexpected GreytHR roster path')
        # Let CookieJar include the complete tenant session. A manually supplied
        # access_token-only Cookie header suppresses all other session cookies.
        if not any(c.name=='access_token' and c.domain.lstrip('.')==urllib.parse.urlsplit(self.origin).hostname for c in self.cookies):
            self.cookies.set_cookie(http.cookiejar.Cookie(0,'access_token',self.access_token,None,False,urllib.parse.urlsplit(self.origin).hostname,False,False,'/',True,True,None,True,None,None,{},False))
        req=self.tenant_request(self.origin+path,payload,{'User-Agent':self.browser_user_agent or 'ARTC-local-report-collector/1.0'})
        if payload is not None and not req.has_header('Csrf-token'):raise Challenge('login','GreytHR did not issue its roster verification cookie. Direct roster sync is unavailable. Use a fresh verified roster export in Connections, or reconnect if your session has expired.')
        operation='shift legends' if path.endswith('/legends') else 'roster page'
        try:
            with self.opener.open(req,timeout=20) as response:b=response.read(10_000_001)
            if len(b)>10_000_000:raise SourceError('GreytHR roster exceeds the response limit; previous snapshot kept')
        except urllib.error.HTTPError as error:
            detail=error.read(16384).decode('utf-8','replace').lower();status=error.code;error.close()
            if any(s in detail for s in ('csrf','xsrf')):raise SourceError(f'GreytHR roster returned HTTP {status}: tenant session verification failed. Reconnect GreytHR in Connections.') from None
            if any(s in detail for s in ('invalid origin','origin not allowed','invalid domain','domain not allowed','outside the domain','cross-origin','invalid referer','invalid cors')):raise SourceError(f'GreytHR roster returned HTTP {status}: tenant origin/domain policy rejected the request. Ask HR to verify integration access.') from None
            if status in (401,403):raise Challenge('login',f'GreytHR {operation} returned HTTP {status}. Reconnect and verify shift-roster permission.') from None
            raise SourceError(f'GreytHR roster returned HTTP {status}; previous snapshot kept') from None
        except (urllib.error.URLError,TimeoutError):raise SourceError('Could not securely reach the GreytHR roster; previous snapshot kept') from None
        try:return json.loads(b)
        except ValueError:raise Challenge('login','GreytHR session expired; sign-in required') from None
    def check(self):
        # Mirror the ESS application's options + login-status initialization.
        # OAuth alone does not initialize the v3 app session / CSRF cookie.
        req=self.tenant_request(self.origin+'/v3/api/attendance/shift/roster/data')
        self.cookies.add_cookie_header(req)
        if not self.request_cookie(req,'csrf-token') and self.access_token:
            # Ensure a legacy token-only saved session can bootstrap its app.
            if not self.request_cookie(req,'access_token'):
                self.cookies.set_cookie(http.cookiejar.Cookie(0,'access_token',self.access_token,None,False,urllib.parse.urlsplit(self.origin).hostname,False,False,'/',True,True,None,True,None,None,{},False))
            try:
                for path,body in (('/',None),('/v3/options',None),('/v3/login-status',{})):
                    with self.opener.open(self.tenant_request(self.origin+path,body),timeout=20) as response:raw=response.read(2_000_000)
                    if body is not None:
                        try:profile=json.loads(raw)
                        except ValueError:raise Challenge('login','GreytHR app session needs sign-in') from None
                        if not isinstance(profile,dict) or not isinstance(profile.get('user'),dict) or not profile['user']:raise Challenge('login','GreytHR app session needs sign-in')
                        del profile,raw
            except urllib.error.HTTPError as error:
                status=error.code;error.close()
                raise Challenge('login',f'GreytHR session initialization returned HTTP {status}. Reconnect GreytHR.') from None
            except (urllib.error.URLError,TimeoutError):raise SourceError('GreytHR session initialization could not be reached securely') from None
        r=self.api('/v3/api/attendance/shift-roster/legends')
        if not isinstance(r,list):raise SourceError('GreytHR returned unexpected shift legends')
        # Legends alone can succeed while the protected roster POST is denied.
        # A connection is usable only when the actual roster read is allowed.
        month=datetime.now(DUBAI).strftime('%B %Y')
        self._checked_first=self.roster_page(month,1);self._checked_month=month
        return r
    def roster_page(self,month,page):
        value=self.api('/v3/api/attendance/shift/roster/data',{'page':page,'pageSize':10,'categories':{'cat::search':{}},'month':month,'cycleId':1,'isDefaultCycle':True,'periodId':0})
        if not isinstance(value,dict) or not isinstance(value.get('employees'),list) or not isinstance(value.get('data'),list):raise SourceError('GreytHR roster format changed')
        return value
    def collect_month(self,day):
        dt=datetime.fromisoformat(day)
        legends=self.check();employees={};rows=[];seen=set();source_names=set()
        for page in range(1,101):
            d=self._checked_first if page==1 and getattr(self,'_checked_month',None)==dt.strftime('%B %Y') else self.roster_page(dt.strftime('%B %Y'),page)
            if not isinstance(d,dict) or 'employees' not in d or 'data' not in d:raise SourceError('GreytHR roster format changed')
            batch=d['employees']
            if not batch:break
            ids={x['id'] for x in batch}
            if ids <= seen:raise SourceError('GreytHR pagination repeated; refusing an incomplete roster')
            seen |= ids
            for emp in batch:
                source_names.add(' '.join(str(emp.get('name','')).split()))
                name=roster_aliases().get(emp['name'],emp['name'])
                if name in roster_names():employees[emp['id']]=name
            rows.extend(r for r in d['data'] if r['employee'] in employees)
            if len(batch)<10:break
        else:raise SourceError('GreytHR pagination exceeded safety limit')
        value=project(employees,rows,legends,dt.strftime('%Y-%m'))
        value['name_suggestions']=suggest(value['missing_agents'],source_names-set(employees.values()))
        value['source_employee_count']=len(source_names)  # how many GreytHR roster employees were scanned
        return value

def suggest(missing,candidates,limit=5):
    from difflib import SequenceMatcher
    """GreytHR spellings that share a name part with a missing identity (never auto-assigned)."""
    from rosters import rows as roster_rows
    known={r['name']:[r['name']]+list(r.get('hr',[])) for r in roster_rows()}
    taken={n.casefold() for names in known.values() for n in names}
    out={}
    for name in missing:
        parts={t for alias in known.get(name,[name]) for t in alias.casefold().replace('-',' ').split() if len(t)>=3}
        scored=[]
        for candidate in candidates:
            if not candidate or candidate.casefold() in taken:continue
            tokens=[t for t in candidate.casefold().replace('-',' ').split() if len(t)>=3]
            # Spelling-tolerant: Joumana ~ Jumana, Mohammed ~ Mohamed (similarity >= 0.8 per name part).
            score=sum(max((SequenceMatcher(None,p,t).ratio() for t in tokens),default=0) for p in parts if any(SequenceMatcher(None,p,t).ratio()>=0.8 for t in tokens))
            if score:scored.append((-round(score,3),candidate))
        out[name]=[c for _,c in sorted(scored)[:limit]]
    return out

SESSION_WORDS={'1':1,'2':2,'session1':1,'session2':2,'session 1':1,'session 2':2,'first half':1,'second half':2,'firsthalf':1,'secondhalf':2,
    'first_half':1,'second_half':2,'fh':1,'sh':2,'morning':1,'afternoon':2,'am':1,'pm':2}


def session_no(value):
    if isinstance(value,bool) or value is None:return None
    if isinstance(value,(int,float)):return int(value) if int(value) in (1,2) else None
    if isinstance(value,dict):value=value.get('id') or value.get('code') or value.get('name') or value.get('description')
    text=str(value).strip().casefold().replace('-',' ')
    return SESSION_WORDS.get(text) or SESSION_WORDS.get(text.replace(' ','')) or (int(text[-1]) if text[-1:] in ('1','2') and 'session' in text else None)


def leave_sessions(items):
    """Sessions covered by leave: {1}, {2}, {1, 2}; anything unrecognised counts as a full day (safe)."""
    covered=set()
    for x in items:
        if not isinstance(x,dict):return {1,2}
        lower={str(k).casefold():v for k,v in x.items()}
        start=session_no(next((lower[k] for k in ('fromsession','startsession','from_session','start_session','session1','session','leavesession') if k in lower),None))
        end=session_no(next((lower[k] for k in ('tosession','endsession','to_session','end_session','session2','session','leavesession') if k in lower),None))
        days=next((lower[k] for k in ('days','noofdays','count','leavecount','duration','totaldays') if k in lower),None)
        try:half=float(days)==0.5
        except (TypeError,ValueError):half=False
        half=half or any(lower.get(k) is True for k in ('halfday','ishalfday','half_day'))
        # Only explicit half-day evidence frees a session; ambiguous leave stays a full day off.
        if half and start and end:covered|=set(range(min(start,end),max(start,end)+1));continue
        if half and (start or end):covered.add(start or end);continue
        return {1,2}
    return covered or {1,2}


def leave_shape(row,items):
    """Field names (no values except session/half-day markers) for confirming GreytHR's format."""
    marks={}
    for x in items:
        if isinstance(x,dict):
            for k,v in x.items():
                if any(t in str(k).casefold() for t in ('session','half','day','count','duration')) and isinstance(v,(str,int,float,bool,type(None))):marks[str(k)]=v
    return {'row_keys':sorted(map(str,row)),'leave_keys':sorted({str(k) for x in items if isinstance(x,dict) for k in x}),'markers':marks}


def project(employees,rows,legends,month):
    shifts={s['id']:s for s in legends if s['type']=='SHIFT'}
    out=[];shapes=[]
    for r in rows:
        if r['employee'] not in employees:continue
        s=shifts.get((r.get('shift') or {}).get('id'),{})
        daytype=(r.get('dayType') or {}).get('description','Unknown')
        leave=r.get('leave') or []
        if isinstance(leave,dict):leave=[leave]
        covered=leave_sessions(leave) if leave else set()
        if leave and len(shapes)<62:
            shape=leave_shape(r,leave);shape.update(name=employees[r['employee']],date=r.get('date'))
            # Keep one example of a plain full day, and every leave that differs from it (half days).
            if shape['markers']!={'days':1,'session1':1,'session2':2} or not any(x['markers']=={'days':1,'session1':1,'session2':2} for x in shapes):shapes.append(shape)
        intervals=[];cursor=-1;offset=0
        for number,(a,b) in enumerate([('session1InTime','session1OutTime'),('session2InTime','session2OutTime')],1):
            start=s.get(a);end=s.get(b)
            if start is None or end is None:continue
            start=int(start);end=int(end)
            if start+offset<cursor:offset+=1440
            start+=offset;end+=offset
            if end<start:end+=1440
            if end==start:continue
            cursor=end;offset=(end//1440)*1440
            # Half-day leave keeps the session the person works (e.g. A:P = absent morning, present afternoon).
            if number not in covered:intervals.append([start,end])
        full_leave=bool(leave) and (covered>={1,2} or not intervals)
        eligible=daytype=='Regular' and not full_leave
        out.append({'name':employees[r['employee']],'date':r['date'],'shift':s.get('code',(r.get('shift') or {}).get('code')),'day_type':daytype,'leave_recorded':full_leave,'intervals':intervals if eligible else [],'planned_minutes':sum(b-a for a,b in intervals) if eligible and intervals else (0 if daytype in ('RestDay','OffDay','Holiday') else None),'adherence_pct':None})
        code='AL' if any(x.get('code')=='AL' for x in leave if isinstance(x,dict)) else ('Leave' if leave else None)
        out[-1]['leave_code']=(code+' · half day') if code and not full_leave else code
        if leave and not full_leave:out[-1]['half_day_leave_session']=sorted(covered)
    return {'leave_shapes':shapes,'month':month,'complete':True,'collected_at':datetime.now(DUBAI).isoformat(),'agents_found':sorted(set(employees.values())),'missing_agents':sorted(set(roster_names())-set(employees.values())),'days':out,'note':'Leave presence only; no medical reasons are exposed. Half-day/leave adjustments and adherence require verified attendance intervals.'}
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
