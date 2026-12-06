"""Local inbox processing and report generation. No external communication."""
import argparse
import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path
from engine import DUBAI
from store import Store, SCHEMAS


def atomic_write(path,text):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(text,encoding='utf-8')
    temp.replace(path)


def cycle(store,root,day=None):
    # Imported here so this runner also works as a standalone CLI without an HTTP server.
    from server import snapshot, report_text
    root=Path(root)
    errors=[]
    imports=0
    for kind in SCHEMAS:
        folder=root/'inbox'/kind
        folder.mkdir(parents=True,exist_ok=True)
        for path in sorted(folder.glob('*.csv')):
            try:
                if path.stat().st_size>5_000_000:
                    raise ValueError('File exceeds 5 MB')
                result=store.ingest(kind,path.read_text(encoding='utf-8-sig'),commit=True)
                imports+=result['written']
            except (ValueError,OSError,UnicodeError) as e:
                errors.append({'file':f'{kind}/{path.name}','error':str(e)})
    day=day or datetime.now(DUBAI).date().isoformat()
    result=snapshot(store,'reports',day,day)
    reports=root/'reports'
    reports.mkdir(parents=True,exist_ok=True)
    text=report_text(result)
    if errors:
        text+='\nINCOMPLETE INGESTION: '+str(len(errors))+' file(s) need attention. See automation-status.json.'
    atomic_write(reports/(day+'.txt'),text)
    # Output is deliberately a preview: no Slack transport exists in this build.
    atomic_write(reports/(day+'.json'),json.dumps(result,indent=2,allow_nan=False))
    status={'last_run':datetime.now(DUBAI).isoformat(),'date':day,'records_written':imports,
            'errors':errors,'report':str(reports/(day+'.txt')),'sent_to_slack':False}
    atomic_write(root/'automation-status.json',json.dumps(status,indent=2))
    return status


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once',action='store_true')
    parser.add_argument('--date',help='Business date YYYY-MM-DD; default today in Dubai')
    parser.add_argument('--interval',type=int,default=60)
    parser.add_argument('--data',default=str(Path(__file__).resolve().parent.parent/'data'))
    args=parser.parse_args()
    if args.interval<15: parser.error('Use an interval of at least 15 seconds')
    root=Path(args.data)
    root.mkdir(parents=True,exist_ok=True)
    # OS file lock prevents two inbox workers publishing the same report concurrently.
    lock=(root/'automation.lock').open('a+')
    try:
        if os.name=='nt':
            import msvcrt
            lock.seek(0)
            if not lock.read(1): lock.write('0'); lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        parser.error('An inbox worker is already running for this data directory')
    store=Store(root/'performance.sqlite3')
    try:
        while True:
            state=cycle(store,root,args.date)
            print(f"{state['last_run']} | {state['records_written']} records saved | {len(state['errors'])} import errors | report saved locally",flush=True)
            if args.once: break
            time.sleep(args.interval)
    except KeyboardInterrupt: pass
    finally: lock.close()


if __name__=='__main__': main()
