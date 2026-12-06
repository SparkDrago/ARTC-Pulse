"""Build a deployable source allowlist. No private data is copied."""
import argparse
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CODE=['operations_policy.py','performance.py','whatsapp_center.py','greythr_browser.py','roster_import.py','rosters.py','career.py','auth.py','cloud_api.py','cloud_store.py','cloud_runtime.py','cloud_sources.py','cloud_zoho.py','cloud_engine.py','cloud_server.py','cloud_live.py','live_metrics.py','state_io.py','fair_play.py','zoho_config.py','supervisor.py','analytics.py','native_reports.py','source_clients.py','bp_reports.py','greythr.py','frappe_quality.py','twixor_report.py','presence.py','shift_activity.py','schedule_calendar.py','podium.py','crm.py','crm_actions.py','sharing.py','break-rules.json','qualifier-rules.json']
TOP=['vercel.json','requirements.txt','.vercelignore','.gitignore']
BROWSER=['chromium.br','al2023.tar.br','fonts.tar.br','swiftshader.tar.br','inflate.cjs','LICENSE.chromium','manifest.json']

def build():
    target=ROOT/'deploy-source';target.mkdir(exist_ok=True)
    files={Path('app')/name:ROOT/'app'/name for name in CODE}
    files.update({Path('app/browser')/name:ROOT/'app/browser'/name for name in BROWSER})
    files.update({Path(name):ROOT/name for name in TOP})
    files[Path('api/index.py')]=ROOT/'api'/'index.py'
    for name in ('public-roots.pem','greythr-login-public.pem'):
        files[Path('app/certs')/name]=ROOT/'app'/'certs'/name
    files.update({Path('app/static')/p.name:p for p in (ROOT/'app'/'static').iterdir() if p.suffix in ('.html','.js','.css','.png') and (p.suffix!='.png' or p.name=='artc-logo.png')})
    previous=target/'source-manifest.json'
    if previous.exists():
        for name in json.loads(previous.read_text())['files']:
            path=(target/name).resolve()
            if not path.is_relative_to(target.resolve()):raise ValueError('Invalid previous build path')
            if Path(name) not in files and path.is_file():path.unlink()
    for name,source in files.items():
        dest=target/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
    manifest={'files':{name.as_posix():hashlib.sha256((target/name).read_bytes()).hexdigest() for name in sorted(files)},'private_data_included':False}
    previous.write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    archive=ROOT.parent/'artc-pulse-vercel.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):z.write(target/name,name.as_posix())
        z.write(previous,'source-manifest.json')
    return {'directory':str(target),'archive':str(archive),'files':len(files),'private_data_included':False}

if __name__=='__main__':print(json.dumps(build()))
