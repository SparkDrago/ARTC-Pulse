"""Prepare the native cloud source for Render Free; never include private data."""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from build_vercel import CODE,ROOT,BROWSER


def build():
    target=ROOT/'render-source';target.mkdir(exist_ok=True)
    files={Path('app')/name:ROOT/'app'/name for name in CODE}
    files.update({Path('app/browser')/name:ROOT/'app/browser'/name for name in BROWSER})
    files.update({Path(name):ROOT/name for name in ('Dockerfile','.dockerignore','.gitignore','requirements.txt','render.yaml','RENDER-FREE.md')})
    files.update({Path('app/certs')/name:ROOT/'app/certs'/name for name in ('public-roots.pem','greythr-login-public.pem')})
    files.update({Path('app/static')/p.name:p for p in (ROOT/'app/static').iterdir() if p.suffix in ('.html','.js','.css') or p.name=='artc-logo.png'})
    previous=target/'source-manifest.json'
    if previous.exists():
        for name in json.loads(previous.read_text())['files']:
            path=(target/name).resolve()
            if not path.is_relative_to(target.resolve()):raise ValueError('Invalid previous source path')
            if Path(name) not in files and path.is_file():path.unlink()
    for name,source in files.items():
        dest=target/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
    manifest={'files':{n.as_posix():hashlib.sha256((target/n).read_bytes()).hexdigest() for n in sorted(files)},'plan':'free','private_data_included':False}
    previous.write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    archive=ROOT.parent/'artc-pulse-render-free.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):z.write(target/name,name.as_posix())
        z.write(previous,'source-manifest.json')
    return {'directory':str(target),'archive':str(archive),'files':len(files),'private_data_included':False}


if __name__=='__main__':print(json.dumps(build()))
