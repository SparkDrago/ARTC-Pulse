"""Authorized local recovery into a new Supabase-backed Pulse database.

No vendor passwords, sessions, customer contacts or plaintext Pulse passwords
are transferred. Original Neon data is retained for later reconciliation.
"""
import base64,gzip,json,sqlite3,ssl,sys
from pathlib import Path
from urllib.request import Request,build_opener,HTTPSHandler,HTTPRedirectHandler
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
from vault import Vault
from cloud_runtime import allowed
from cloud_sources import project_csv,project_chat
from crm_actions import key
from fair_play import allocation_locks,all_runs

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def main():
    data=ROOT/'data';saved=Vault(data/'credentials.dpapi').read()
    setup=saved.get('cloud_recovery',{}).get('key') or saved.get('cloud_bootstrap',{}).get('key')
    if not setup:raise ValueError('The existing encrypted deployment setup key is unavailable')
    if any(r.get('state')=='running' for r in all_runs(data)):raise ValueError('A local allocation needs review before recovery')
    origin='https://artc-pulse.vercel.app'
    opener=build_opener(NoRedirect(),HTTPSHandler(context=ssl.create_default_context(cafile=str(ROOT/'app/certs/public-roots.pem'))))
    def post(value):
        req=Request(origin+'/api/recovery/import',data=json.dumps({**value,'key':setup},allow_nan=False).encode(),headers={'Content-Type':'application/json','Origin':origin},method='POST')
        with opener.open(req,timeout=90) as response:return json.load(response)
    post({'action':'begin'});secret=key(data)
    post({'action':'correlation-key','value':{'bytes':base64.b64encode(secret).decode()}})
    count=0;batch=[]
    for path in sorted(data.rglob('*')):
        if not path.is_file():continue
        name=path.relative_to(data).as_posix()
        if not allowed(name):continue
        raw=path.read_bytes()
        if name.endswith('.csv'):raw=project_csv(raw,path.stem.removeprefix('brightpattern-'),secret)
        if name.endswith('.xlsx'):raw=project_chat(raw,'CLOSED' if path.stem.endswith('closed') else 'MISSED',secret)
        batch.append({'path':name,'encoding':'gzip','bytes':base64.b64encode(gzip.compress(raw)).decode()})
        if len(batch)==10:post({'action':'artifacts','artifacts':batch});count+=len(batch);batch=[]
    if batch:post({'action':'artifacts','artifacts':batch});count+=len(batch)
    with sqlite3.connect((data/'accounts.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        accounts=[dict(r) for r in db.execute('SELECT username,password,role,agent,active,must_change FROM pulse_users').fetchall()]
    post({'action':'accounts','accounts':accounts})
    result=post({'action':'activate','protected_count':len(allocation_locks(data))})
    print(json.dumps({'recovered_artifacts':count,'recovered_accounts':len(accounts),'mode':result['mode'],'fair_play_paused':True,'latest_hosted_history_reconciled':False,'vendor_credentials_transferred':False,'crm_writes':0}))

if __name__=='__main__':
    try:main()
    except Exception as e:
        print(json.dumps({'recovery_complete':False,'error_type':type(e).__name__,'message':'Recovery was not confirmed. Original Neon data was preserved. No credentials were printed.'}))
        raise SystemExit(1)
