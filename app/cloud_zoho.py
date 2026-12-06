"""Direct Zoho OAuth and tightly scoped CRM operations, independent of MCP or AI."""
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from crm import rules
from source_clients import SourceError

REGIONS = {
    'US': ('https://accounts.zoho.com', 'https://www.zohoapis.com'),
    'EU': ('https://accounts.zoho.eu', 'https://www.zohoapis.eu'),
    'IN': ('https://accounts.zoho.in', 'https://www.zohoapis.in'),
    'AU': ('https://accounts.zoho.com.au', 'https://www.zohoapis.com.au'),
    'JP': ('https://accounts.zoho.jp', 'https://www.zohoapis.jp'),
    'CA': ('https://accounts.zohocloud.ca', 'https://www.zohoapis.ca'),
    'SA': ('https://accounts.zoho.sa', 'https://www.zohoapis.sa'),
    'CN': ('https://accounts.zoho.com.cn', 'https://www.zohoapis.com.cn'),
}
SCOPES = 'ZohoCRM.modules.Leads.READ,ZohoCRM.modules.Leads.UPDATE,ZohoCRM.coql.READ,ZohoCRM.settings.fields.READ,ZohoCRM.users.READ'


class RecipientError(SourceError):
    """A Fair Play recipient cannot receive leads; carries a per-agent breakdown (no IDs)."""
    def __init__(self,message,recipients=()):
        super().__init__(message);self.recipients=list(recipients)


def describe(names):
    names=list(names)
    return names[0] if len(names)==1 else ', '.join(names[:-1])+' and '+names[-1]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise SourceError('Zoho redirected unexpectedly; reconnect the account')


def request(url, method='GET', body=None, headers=None, form=False):
    raw = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=raw, method=method, headers={
        'Content-Type': 'application/x-www-form-urlencoded' if form else 'application/json', **(headers or {})})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=20) as response:
            if response.status == 204:
                return {'data': [], 'info': {'more_records': False}}
            raw = response.read(20_000_001)
            if len(raw) > 20_000_000:
                raise SourceError('Zoho response exceeds the collection limit')
            value = json.loads(raw)
            if not isinstance(value, dict):raise ValueError()
            if value.get('error'):raise SourceError('Zoho authorization was rejected; check the app region and reconnect')
            return value
    except urllib.error.HTTPError as e:
        status = e.code;e.close()
        raise SourceError('Zoho requires reconnection or API permission review' if status in (401,403) else f'Zoho returned HTTP {status}; inspect the allocation audit before another request') from None
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise SourceError('Zoho did not return a confirmed response; inspect the audit before retrying owner changes') from None


class Zoho:
    def __init__(self, runtime, deadline=None):
        self.runtime=runtime;self.saved=runtime.secret('zoho');self.deadline=deadline or time.monotonic()+230
        self.schema_checked=False
        self.fields=[];self.users=[];self.owner_ids=set();self.write_owner_ids=set();self.recipients=[];self.warnings=[];self.skipped=[]

    def remaining(self):
        if time.monotonic()+22 >= self.deadline:raise SourceError('Cloud execution time is nearly exhausted; collection or allocation stopped safely')

    def configure(self, body):
        region=body.get('region','US');ident=body.get('client_id','');secret=body.get('client_secret','')
        if region not in REGIONS or not re.fullmatch(r'[A-Za-z0-9.\-_]{10,150}',ident) or not 10<=len(secret)<=300:
            raise ValueError('Enter the Zoho server app Client ID, Client Secret and matching data center')
        self.saved={'region':region,'client_id':ident,'client_secret':secret,'state':'configured'}
        self.runtime.secret('zoho',self.saved)
        return {'saved':True,'message':'App saved. Connect your Zoho CRM organization next.'}

    def authorize(self, origin, username):
        if not self.saved.get('client_id'):raise ValueError('Configure the Zoho server app first')
        state=secrets.token_urlsafe(32);nonce=secrets.token_urlsafe(32)
        self.runtime.secret('zoho-oauth:'+state,{'nonce':nonce,'username':username,'expires':int(time.time())+600,'origin':origin})
        params={'scope':SCOPES,'client_id':self.saved['client_id'],'response_type':'code','access_type':'offline','prompt':'consent','redirect_uri':origin+'/api/zoho/callback','state':state}
        return REGIONS[self.saved['region']][0]+'/oauth/v2/auth?'+urllib.parse.urlencode(params), 'pulse_zoho='+nonce+'; Path=/api/zoho/callback; Secure; HttpOnly; SameSite=Lax; Max-Age=600'

    def callback(self, query, cookie):
        state=query.get('state',[''])[0]
        if not re.fullmatch(r'[A-Za-z0-9_-]{40,60}',state):raise ValueError('Zoho authorization state is invalid')
        # Consume once even when Zoho rejects consent. Lax cookie binds this browser.
        with self.runtime.db.transaction() as q:
            row=q.execute('DELETE FROM pulse_secrets WHERE name=? RETURNING value',('zoho-oauth:'+state,)).fetchone()
            if not row:raise ValueError('Zoho authorization expired or was already used')
        from cloud_runtime import unseal
        pending=unseal(row['value']);jar=SimpleCookie();jar.load(cookie or '')
        nonce=jar.get('pulse_zoho')
        if pending['expires']<=int(time.time()) or not nonce or not secrets.compare_digest(nonce.value,pending['nonce']):
            raise ValueError('Zoho authorization expired or belongs to another browser')
        if query.get('error'):raise ValueError('Zoho consent was declined; no connection was created')
        accounts=REGIONS[self.saved['region']][0]
        if query.get('accounts-server',[accounts])[0].rstrip('/')!=accounts:
            raise ValueError('Zoho region differs from the configured app; select the correct data center')
        code=query.get('code',[''])[0]
        if not re.fullmatch(r'[A-Za-z0-9.\-_]{10,500}',code):raise ValueError('Zoho did not supply an authorization code')
        value=request(accounts+'/oauth/v2/token','POST',{'grant_type':'authorization_code','client_id':self.saved['client_id'],'client_secret':self.saved['client_secret'],'redirect_uri':pending['origin']+'/api/zoho/callback','code':code},form=True)
        self.accept(value,require_refresh=True)
        self.schema()

    def accept(self, value, require_refresh=False):
        if not value.get('access_token') or (require_refresh and not value.get('refresh_token')) or value.get('api_domain')!=REGIONS[self.saved['region']][1]:
            raise SourceError('Zoho did not return a usable offline connection for this data center')
        self.saved.update(access_token=value['access_token'],expires=int(time.time())+int(value.get('expires_in',3600))-90,state='connected')
        if value.get('refresh_token'):self.saved['refresh_token']=value['refresh_token']
        self.runtime.secret('zoho',self.saved)

    def api(self, path, body=None, method=None, headers=None):
        self.remaining()
        if not self.saved.get('refresh_token'):raise SourceError('Connect Zoho directly on the online Connections page')
        if self.saved.get('expires',0)<=int(time.time()):
            self.accept(request(REGIONS[self.saved['region']][0]+'/oauth/v2/token','POST',{'grant_type':'refresh_token','client_id':self.saved['client_id'],'client_secret':self.saved['client_secret'],'refresh_token':self.saved['refresh_token']},form=True))
        if not path.startswith('/') or path.startswith('//'):raise ValueError('Invalid CRM path')
        return request(REGIONS[self.saved['region']][1]+'/crm/v8'+path,method or ('POST' if body is not None else 'GET'),body,{'Authorization':'Zoho-oauthtoken '+self.saved['access_token'],**(headers or {})})

    def schema(self,root=None,validate_owners=True,recipient_ids=None,skip_inactive=False):
        fields=self.api('/settings/fields?module=Leads').get('fields')
        required={'Owner','Brand','Lead_Status','Created_Date','No_Answer','Modified_Time','Modified_By','Phone','Mobile'}
        if not isinstance(fields,list) or not required<={r.get('api_name') for r in fields}:raise SourceError('Zoho lead schema differs from the confirmed Fair Play fields')
        owner=next(r for r in fields if r.get('api_name')=='Owner')
        if owner.get('operation_type',{}).get('api_update') is not True:raise SourceError('Zoho does not permit API updates of Lead Owner for this account')
        users={};user_rows=[];seen=set()
        for page in range(1,101):
            value=self.api('/users?type=AllUsers&per_page=200&page='+str(page));rows=value.get('users')
            if not isinstance(rows,list) or any(r.get('id') in seen for r in rows):raise SourceError('Zoho user pagination is incomplete')
            for r in rows:
                users[r.get('id')]=r.get('status');seen.add(r.get('id'))
                user_rows.append({'id':r.get('id'),'name':r.get('full_name') or r.get('name') or '', 'status':r.get('status')})
            if value.get('info',{}).get('more_records') is False:break
            if value.get('info',{}).get('more_records') is not True:raise SourceError('Zoho did not confirm user pagination completeness')
        else:raise SourceError('Zoho user pagination exceeded the safety limit')
        from crm import rules as crm_rules
        config=crm_rules(root) if root is not None else rules()
        by_id={ident:name for name,ident in config['owner_ids'].items()}
        owner_ids=list(config['owner_ids'].values())
        if root is not None:
            import fair_play, rosters
            # Only people who can still receive work must exist in Zoho. Archived
            # identities keep their IDs so their open leads can be redistributed.
            roster_ids={r['zoho_user_id'] for r in rosters.active_members(root,'qualifiers') if r.get('zoho_user_id')}
            default_write=set(fair_play.recipients(root).values())
        else:
            roster_ids=set(owner_ids);default_write=set(owner_ids)
        write_ids=set(recipient_ids) if recipient_ids is not None else default_write
        if not validate_owners:write_ids=set()  # read-only schema loads can never authorize owner writes
        self.recipients=[{'name':by_id.get(ident,'Unregistered Zoho user'),'zoho_status':users.get(ident) or 'not found','ready':users.get(ident)=='active'}
            for ident in sorted(write_ids,key=lambda i:by_id.get(i,i))]
        stale=sorted(by_id.get(i,i) for i in roster_ids-write_ids if users.get(i)!='active')
        self.warnings=[describe(stale)+(' is' if len(stale)==1 else ' are')+' not an active Zoho user; they are not receiving Fair Play leads.'] if stale else []
        if validate_owners and not write_ids and recipient_ids is None and root is not None:
            raise RecipientError('Fair Play has no active, opted-in qualifier with a Zoho user ID. Update Accounts → Agent registry & Zoho.',[])
        blocked=[r for r in self.recipients if not r['ready']]
        # Zoho's live user status is authoritative: people who left Zoho are skipped,
        # named, and their open leads redistributed, without any code or name list.
        self.skipped=[r['name'] for r in blocked] if validate_owners and skip_inactive else []
        if self.skipped:
            by_name={v:k for k,v in by_id.items()}
            write_ids-= {by_name[n] for n in self.skipped if n in by_name} | {i for i in write_ids if users.get(i)!='active'}
            if not write_ids:raise RecipientError('No Fair Play recipient is an active Zoho user: '+describe(self.skipped)+'. Update Accounts → Agent registry & Zoho.',self.recipients)
        elif validate_owners and blocked:
            raise RecipientError('Fair Play is blocked: '+'; '.join(r['name']+' is '+r['zoho_status']+' in Zoho CRM' for r in blocked)
                +'. Archive or opt out that agent in Accounts → Agent registry & Zoho, or reactivate the Zoho user, then run the check again.',self.recipients)
        self.fields=fields;self.users=user_rows;self.owner_ids=set(owner_ids);self.write_owner_ids=write_ids;self.schema_checked=True
        import zoho_config
        return {'verified':True,'message':'Zoho Lead fields and users loaded','fields':zoho_config.public_fields(fields),
                'users':[r for r in user_rows if isinstance(r['id'],str)]}

    def coql(self, statement):
        if not self.schema_checked:raise ValueError('Retrieve Zoho schemas before executing CRM queries')
        value=self.api('/coql',{'select_query':statement})
        if not isinstance(value.get('data'),list) or type(value.get('info',{}).get('more_records')) is not bool:raise SourceError('Zoho did not confirm a complete query page')
        return value

    def backlog(self, ids=None,root=None,filtered=True):
        from fair_play import query
        import zoho_config
        needed=set(zoho_config.fields_needed(zoho_config.settings(root))) if root is not None else set()
        selected=('id','Owner','Brand','Lead_Status','Created_Date','No_Answer','Modified_Time')
        rows=[];seen=set();after=None
        for _ in range(100):
            value=self.coql(query(after,ids,root,self.fields if root is not None else None,filtered=filtered))
            for r in value['data']:
                ident=r.get('id')
                if not isinstance(ident,str) or not ident.isdigit() or ident in seen or (after and int(ident)<=int(after)):raise SourceError('Zoho backlog pagination repeated or changed ordering')
                # Ignore all unrequested metadata in the response, including Owner names.
                rows.append({k:({'id':r[k].get('id')} if k=='Owner' else r[k]) for k in dict.fromkeys((*selected,*needed)) if k in r});seen.add(ident)
            if not value['info']['more_records']:return {'data':rows,'info':{'more_records':False}}
            if ids or not value['data']:raise SourceError('Zoho returned an incomplete batch snapshot')
            after=rows[-1]['id']
        raise SourceError('Zoho backlog pagination exceeded its safety limit')

    def update_owner(self, arguments, modified):
        if not self.schema_checked:raise ValueError('Retrieve Zoho schemas before executing owner updates')
        body=arguments.get('body',{});records=body.get('data',[])
        if arguments.get('path_variables')!={'module':'Leads'} or set(body)!={'data','trigger','skip_feature_execution'} or body['trigger']!=[] or body['skip_feature_execution']!=[{'name':'cadences'}] or len(records)!=1:
            raise ValueError('Only planner-approved owner changes with all optional workflows disabled are accepted')
        row=records[0]
        if set(row)!={'id','Owner'} or set(row['Owner'])!={'id'} or row['Owner']['id'] not in self.write_owner_ids or not str(row['id']).isdigit() or not modified:
            raise ValueError('Invalid owner-only CRM update')
        # Never retry a PUT. The precondition rejects any intervening human edit.
        return self.api('/Leads',body,'PUT',{'If-Unmodified-Since':modified})
