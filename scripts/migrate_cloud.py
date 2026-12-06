"""One-time native-to-cloud migration. Secrets are never printed or packaged."""
import base64
import argparse
import gzip
import json
import sys
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
from vault import Vault
from cloud_runtime import allowed
from cloud_sources import project_csv,project_chat
from crm_actions import key
from fair_play import allocation_locks,all_runs

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def main(include_credentials=False,stage_only=False):
    data=ROOT/'data';vault=Vault(data/'credentials.dpapi').read();bridge=vault.get('cloud_bridge',{})
    if bridge.get('origin')!='https://artc-pulse.vercel.app' or not bridge.get('token'):raise ValueError('The existing hosted website must be paired before migration')
    if any(r.get('state')=='running' for r in all_runs(data)):raise ValueError('A local allocation is claimed; review it before migration')
    marker=data/'hosting'/'cloud-mode.json';marker.parent.mkdir(parents=True,exist_ok=True)
    # Prevent the next legacy heartbeat/bridge job from racing cloud activation.
    marker.write_text(json.dumps({'mode':'migration','website':bridge['origin']}),encoding='utf-8')
    def post(value):
        req=Request(bridge['origin']+'/api/worker/import',data=json.dumps(value,allow_nan=False).encode(),headers={'Authorization':'Bearer '+bridge['token'],'Content-Type':'application/json'},method='POST')
        with build_opener(NoRedirect()).open(req,timeout=60) as response:return json.load(response)
    secret=key(data);post({'action':'credentials','provider':'correlation-key','value':{'bytes':base64.b64encode(secret).decode()}})
    if include_credentials:
        # This flag is used only after explicit authorization for the named cloud destination.
        for provider in ('brightpattern','twixor','greythr'):
            saved=vault.get(provider,{})
            if saved:post({'action':'credentials','provider':provider,'value':{k:saved[k] for k in ('username','password','session','state','message','last_success','verification') if k in saved}})
    count=0
    for path in sorted(data.rglob('*')):
        if not path.is_file():continue
        name=path.relative_to(data).as_posix()
        if not allowed(name):continue
        raw=path.read_bytes()
        if name.endswith('.csv'):raw=project_csv(raw,path.stem.removeprefix('brightpattern-'),secret)
        if name.endswith('.xlsx'):raw=project_chat(raw,'CLOSED' if path.stem.endswith('closed') else 'MISSED',secret)
        post({'action':'artifact','path':name,'encoding':'gzip','bytes':base64.b64encode(gzip.compress(raw)).decode()});count+=1
    if stage_only:
        print(json.dumps({'migrated_artifacts':count,'mode':'staged','vendor_credentials_transferred':include_credentials,'protected_allocations':len(allocation_locks(data)),'credentials_printed':False,'crm_writes':0}))
        return
    result=post({'action':'activate','protected_count':len(allocation_locks(data))})
    marker.write_text(json.dumps({'mode':'cloud-manual','website':bridge['origin']}),encoding='utf-8')
    print(json.dumps({'migrated_artifacts':count,'mode':result['mode'],'vendor_credentials_transferred':include_credentials,'protected_allocations':result['protected_count'],'credentials_printed':False,'crm_writes':0}))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--include-credentials',action='store_true',help='Transfer native vendor sign-ins only after the user explicitly authorizes that transfer')
    parser.add_argument('--stage-only',action='store_true',help='Upload allowlisted state without switching the live execution mode')
    args=parser.parse_args()
    try:main(args.include_credentials,args.stage_only)
    except Exception:
        print('Cloud migration did not finish. Local allocation is held to avoid duplicate execution. Inspect migration status before retrying. No credentials were printed.',file=sys.stderr)
        sys.exit(1)
