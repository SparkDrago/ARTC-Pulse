"""Set random Vercel server secrets using hidden stdin and DPAPI bootstrap storage."""
import argparse
import secrets
import subprocess
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
from vault import Vault

def configure(node,origin=None):
    cli=ROOT/'.deps/vercel-cli/node_modules/vercel/dist/index.js'
    vault=Vault(ROOT/'data'/'credentials.dpapi')
    if origin:
        result=subprocess.run([node,str(cli),'env','add','PULSE_PUBLIC_ORIGIN','production','--force'],input=origin+'\n',text=True,capture_output=True,cwd=ROOT/'deploy-source')
        if result.returncode:raise RuntimeError('Public origin configuration was not confirmed')
        saved=vault.read().get('cloud_bootstrap',{})
        if saved.get('key'):vault.set('cloud_bootstrap',{**saved,'origin':origin})
        print('Production origin configured')
        return
    saved=vault.read().get('cloud_bootstrap',{})
    setup=saved.get('key') or secrets.token_urlsafe(40)
    for name,value in [('PULSE_SETUP_KEY',setup),('PULSE_DATA_KEY',secrets.token_urlsafe(40))]:
        result=subprocess.run([node,str(cli),'env','add',name,'production,preview','--sensitive','--force'],input=value+'\n',text=True,capture_output=True,cwd=ROOT/'deploy-source')
        if result.returncode:raise RuntimeError('Server secret configuration was not confirmed for '+name)
        print(name+' configured; value hidden')
        if name=='PULSE_SETUP_KEY':vault.set('cloud_bootstrap',{'key':setup})

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--node',required=True);p.add_argument('--origin');args=p.parse_args();configure(args.node,args.origin)
