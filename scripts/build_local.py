"""Rebuild the portable source ZIP from an explicit public-source allowlist."""
import json
import zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
from build_vercel import BROWSER
files=list((ROOT/'app').glob('*.py'))+list((ROOT/'app').glob('*.json'))
files+=[ROOT/'app/browser'/name for name in BROWSER]
files+=[p for p in (ROOT/'app/static').iterdir() if p.suffix in ('.html','.css','.js') or p.name=='artc-logo.png']
files+=[ROOT/'app/certs'/name for name in ('public-roots.pem','greythr-login-public.pem')]
files+=list((ROOT/'tests').glob('*.js'))
files+=list((ROOT/'tests').glob('*.py'))+list((ROOT/'scripts').glob('*.py'))+list((ROOT/'scripts').glob('*.ps1'))
files+=list((ROOT/'tests/fixtures/whatsapp').glob('twixor_*_redacted.*'))
files+=[p for p in ROOT.iterdir() if p.suffix in ('.md','.txt') or p.name in ('vercel.json','.gitignore','.vercelignore','Dockerfile','.dockerignore','render.yaml')]
files+=list((ROOT/'api').glob('*.py'))
target=ROOT.parent/'agent-performance-local.zip'
with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
    for p in sorted(set(files)):z.write(p,p.relative_to(ROOT).as_posix())
print(json.dumps({'archive':str(target),'source_files':len(set(files)),'private_data_included':False}))
