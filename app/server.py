"""Local-only pilot. Python standard library; no cloud services or credentials needed."""
import argparse
import csv
import io
import json
import mimetypes
import os
import secrets
from urllib.error import HTTPError, URLError
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from demo import DEMO_DAY, DEMO_AS_OF
from engine import calculate, status_view, DUBAI, hybrid
from store import Store, SCHEMAS, to_csv
from connections import Connections
from source_clients import SourceError

BASE=Path(__file__).resolve().parent
STATIC=BASE/'static'
CONFIG=json.loads((BASE/'config.json').read_text(encoding='utf-8'))


def snapshot(store, dataset, start, end):
    data=store.load(dataset)
    now=DEMO_AS_OF if dataset=='demo' else datetime.now(timezone.utc).isoformat()
    rows=calculate(data,CONFIG,start,end,now)
    return {'dataset':dataset,'start':start,'end':end,'as_of':now,
            'rows':rows,'agents':status_view(data['status'],data['agents'],now),
            'counts':{k:len(v) for k,v in data.items()},'history':store.history(),
            'target_version':CONFIG['version'],'calibrated':CONFIG['calibrated'],
            'phase':'provisional','connected_sources':[]}


def report_text(result,role='all'):
    rows=[r for r in result['rows'] if role=='all' or r['role']==role]
    lines=[f"ARTC performance | {result['start']} – {result['end']}",
           'DEMO DATA · PREVIEW ONLY' if result['dataset']=='demo' else 'IMPORTED DATA · PROVISIONAL · PREVIEW ONLY',
           f"As of {result['as_of']} | Target {result['target_version']}",
           f"Scope: {role if role != 'all' else 'all roles; no cross-role ranking'}",
           f"Completed credited work: {sum(r['credit_units'] for r in rows):.1f} units",
           f"Eligible work time: {sum(r['hours'] for r in rows):.1f} hours",
           f"Standard effort: {sum(r['earned'] for r in rows):.1f} / {sum(r['expected'] for r in rows):.1f} expected minutes",
           'Recognition pending: targets and source reconciliation are not certified.',
           'No Slack message has been sent.']
    return '\n'.join(lines)


class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=False

    def server_bind(self):
        import socket
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    def ensure_accounts(self):
        if not hasattr(self.server,'pulse_db'):
            from cloud_store import Database
            self.server.pulse_db=Database(sqlite_path=Path(self.server.store.path).parent/'accounts.sqlite3')
    def log_message(self,fmt,*args):
        # Avoid echoing imported identities or request bodies.
        return

    def send(self,body,status=200,content_type='application/json; charset=utf-8',filename=None,cookie=None,location=None,kind=None):
        if kind: content_type=kind
        if not isinstance(body,bytes):
            body=(json.dumps(body,allow_nan=False) if content_type.startswith('application/json') else body).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        if cookie: self.send_header('Set-Cookie',cookie)
        if location: self.send_header('Location',location)
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if filename:
            self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        allowed={f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}
        if self.headers.get('Host') not in allowed:
            self.send({'error':'This pilot accepts loopback requests only'},403)
            return False
        return True

    def query_snapshot(self,query):
        dataset=query.get('dataset',['reports'])[0]
        default=DEMO_DAY if dataset=='demo' else datetime.now(DUBAI).date().isoformat()
        start=query.get('start',[default])[0]
        end=query.get('end',[start])[0]
        return snapshot(self.server.store,dataset,start,end)

    def do_GET(self):
        if not self.valid_host(): return
        self.ensure_accounts()
        url=urlsplit(self.path)
        query=parse_qs(url.query)
        try:
            if url.path.startswith(('/api/auth/','/api/whatsapp')) or url.path in ('/login','/setup','/portal','/accounts','/whatsapp','/profile','/performance'):
                return self.auth_route('GET')
            from auth import Auth
            auth=Auth(self.server.pulse_db);user=auth.session(self.headers.get('Cookie'))
            if not auth.setup_needed() and url.path.startswith('/api/') and url.path!='/api/health' and not user:
                return self.send({'error':'Sign in to Pulse'},401)
            if user and user['must_change'] and url.path.startswith('/api/') and url.path!='/api/bootstrap':
                return self.send({'error':'Change your temporary password','change_password':True},403)
            if url.path in ('/api/coverage','/api/performance','/api/notifications','/api/operations-policy'):
                import performance,operations_policy
                root=Path(self.server.store.path).parent
                if url.path=='/api/coverage':return self.send(performance.coverage_catalog(root))
                if url.path=='/api/operations-policy':
                    if user and user['role']=='agent':return self.send({'error':'Supervisor access required'},403)
                    return self.send(operations_policy.public(root))
                if url.path=='/api/notifications':
                    value=performance.notifications(root)
                    if user and user['role']=='agent':value={**value,'items':[{**i,'href':'/performance'} for i in value['items'] if i['name']==user['agent']],'awaiting_evidence':None}
                    return self.send(value)
                end=query.get('to',[(datetime.now(DUBAI)-timedelta(days=1)).date().isoformat()])[0];start=query.get('from',[end[:8]+'01'])[0]
                names=query.get('names',[''])[0].split(',') if query.get('names',[''])[0] else None
                if user and user['role']=='agent':
                    if names and names!=[user['agent']]:return self.send({'error':'Use your own performance detail'},403)
                    names=[user['agent']]
                return self.send(performance.report(root,start,end,names,query.get('comparison',['day'])[0]))
            if user and user['role']=='agent':
                if url.path=='/':return self.send((STATIC/'portal.html').read_bytes(),content_type='text/html; charset=utf-8')
                if url.path=='/api/podium':
                    from analytics import report
                    from auth import agent_report
                    end=query.get('to',[(datetime.now(DUBAI)-timedelta(days=1)).date().isoformat()])[0];start=query.get('from',[end[:8]+'01'])[0]
                    import rosters
                    root=Path(self.server.store.path).parent;member=next((r for r in rosters.active_members(root) if r['name']==user['agent']),None)
                    if not member:return self.send({'error':'Your reporting identity is archived'},403)
                    if query.get('group',[member['group']])[0]!=member['group']:return self.send({'error':'Use your own team Podium'},403)
                    with rosters.scope(root,member['group'],start,end,active_only=True):return self.send(agent_report(report(root,start,end,query['days'][0].split(',') if query.get('days') else None),user['agent']))
                if url.path.startswith('/api/') and url.path not in ('/api/bootstrap','/api/health'):return self.send({'error':'Supervisor access required'},403)
                if url.path in ('/connections','/hosting','/outbound'):return self.send({'error':'Supervisor access required'},403)
            if url.path=='/api/schedules/call-number':
                from shift_activity import call_number
                return self.send(call_number(Path(self.server.store.path).parent,query.get('date',[''])[0],query.get('id',[''])[0]))
            if url.path=='/api/hosting':
                boot=self.server.connections.vault.read().get('cloud_bootstrap',{})
                return self.send({'mode':'local',**self.server.bridge.state,'setup_available':bool(boot.get('key')),'website':boot.get('origin')})
            if url.path=='/outbound':return self.send('',302,content_type='text/plain',location='/#outbound')
            if url.path=='/api/rosters':
                import rosters
                return self.send(rosters.public(Path(self.server.store.path).parent))
            if url.path=='/api/outbound':
                from analytics import report
                import rosters
                end=query.get('to',[(datetime.now(DUBAI)-timedelta(days=1)).date().isoformat()])[0];start=query.get('from',[end[:8]+'01'])[0]
                with rosters.scope(Path(self.server.store.path).parent,'outbound',start,end,active_only=True):return self.send(report(Path(self.server.store.path).parent,start,end))
            if url.path=='/api/analytics':
                from analytics import report
                today=datetime.now(DUBAI).date()
                end=query.get('to',[(today-timedelta(days=1)).isoformat()])[0]
                start=query.get('from',[end[:8]+'01'])[0]
                focus=query.get('days',[None])[0]
                import rosters
                with rosters.scope(Path(self.server.store.path).parent,'qualifiers',start,end,active_only=True):result=report(Path(self.server.store.path).parent,start,end,focus.split(',') if focus else None)
                from crm import operational_snapshot as crm_snapshot
                result['crm']=crm_snapshot(Path(self.server.store.path).parent)
                from operations_policy import hours
                result['operations_hours']=hours(Path(self.server.store.path).parent)
                from sharing import render as sharing_preview
                result['sharing_preview']=sharing_preview(result)
                if hasattr(self.server,'live'): result['live']=self.server.live.snapshot()
                return self.send(result)
            if url.path=='/api/schedules/day':
                from shift_activity import day_view
                import rosters
                root=Path(self.server.store.path).parent;day=query.get('date',[''])[0]
                with rosters.scope(root,'all',day):return self.send(day_view(root,day))
            if url.path=='/api/supervisor':
                from supervisor import view
                import rosters
                root=Path(self.server.store.path).parent;day=query.get('date',[datetime.now(DUBAI).date().isoformat()])[0]
                with rosters.scope(root,'all',day):return self.send(view(root,day))
            if url.path=='/api/fair-play':
                from fair_play import snapshot as fair_snapshot
                return self.send(fair_snapshot(Path(self.server.store.path).parent,query.get('date',[datetime.now(DUBAI).date().isoformat()])[0]))
            if url.path=='/api/schedules':
                from schedule_calendar import month_view
                import rosters
                month=query.get('month',[datetime.now(DUBAI).strftime('%Y-%m')])[0]
                root=Path(self.server.store.path).parent
                with rosters.scope(root,'all',month+'-01',month+'-31',active_only=True):return self.send(month_view(root,month))
            if url.path=='/api/bootstrap':
                targets={r:dict(p,rate=hybrid(p['fixed_rate'],p['peer_rate'],p['sample_count'],p['agents'],p['agent_weeks'])) for r,p in CONFIG['roles'].items()}
                return self.send({'csrf':user['csrf'] if user else self.server.csrf,'user':{k:v for k,v in user.items() if k!='csrf'} if user else {'role':'supervisor','username':'Local supervisor'},'mode':'local','schemas':SCHEMAS,'config':dict(CONFIG,roles=targets),'demo_day':DEMO_DAY,'today':datetime.now(DUBAI).date().isoformat()})
            if url.path=='/api/snapshot': return self.send(self.query_snapshot(query))
            if url.path=='/api/connections': return self.send(self.server.connections.status())
            if url.path=='/api/daily':
                from native_reports import daily
                day=query.get('date',[(datetime.now(DUBAI)-timedelta(days=1)).date().isoformat()])[0]
                return self.send(daily(self.server.connections.root,day))
            if url.path=='/api/connections/report':
                from source_clients import day_bounds
                day=query.get('date',[''])[0]
                day_bounds(day)
                p=self.server.connections.root/'source-reports'/day/'twixor-summary.md'
                if not p.exists(): return self.send({'error':'Report not yet collected'},404)
                return self.send(p.read_text(encoding='utf-8'),content_type='text/plain; charset=utf-8',filename='twixor-'+day+'.md')
            if url.path=='/api/health': return self.send({'ok':True,'mode':'local','sources_connected':False})
            if url.path=='/api/report':
                result=self.query_snapshot(query)
                role=query.get('role',['all'])[0]
                if role not in ('all',*CONFIG['roles']): raise ValueError('Unknown role')
                return self.send({'text':report_text(result,role),'sent':False})
            if url.path=='/api/export':
                result=self.query_snapshot(query)
                role=query.get('role',['all'])[0]
                if role not in ('all',*CONFIG['roles']): raise ValueError('Unknown role')
                buffer=io.StringIO(newline='')
                w=csv.writer(buffer)
                w.writerow(['dataset','phase','name','role','hours','credit_units','earned_minutes','expected_minutes','P','Q','O','S','A','pace','overall','award_eligible'])
                for r in result['rows']:
                    if role!='all' and r['role']!=role: continue
                    safe_name="'"+r['name'] if r['name'].startswith(('=','+','-','@','\t','\r')) else r['name']
                    w.writerow([result['dataset'],'provisional',safe_name,r['role'],r['hours'],r['credit_units'],r['earned'],r['expected'],*[r['components'][k] for k in ('P','Q','O','S','A')],r['pace'],r['score'],False])
                return self.send(buffer.getvalue(),content_type='text/csv; charset=utf-8',filename='performance-provisional.csv')
            if url.path.startswith('/templates/'):
                kind=Path(url.path).stem
                if kind not in SCHEMAS: raise ValueError('Unknown template')
                return self.send(to_csv(kind,[]),content_type='text/csv; charset=utf-8',filename=kind+'.csv')
            allowed={'/':'daily.html','/hosting':'hosting.html','/daily.js':'daily.js','/daily.css':'daily.css','/supervisor.js':'supervisor.js','/podium.js':'podium.js','/podium.css':'podium.css',
                     '/connections':'connections.html','/connections.js':'connections.js','/connections.css':'connections.css'}
            for name in ('theme.js','shell.css','whatsapp.js','whatsapp.css','artc-logo.png','brand.css','aux-review.js','session.js','login.js','portal.js','accounts.js','hosting.js'):
                allowed['/'+name]=name
            if url.path=='/' and not auth.setup_needed() and not user:return self.send('',302,content_type='text/plain',location='/login')
            if url.path in allowed:
                p=STATIC/allowed[url.path]
                return self.send(p.read_bytes(),content_type=mimetypes.guess_type(p.name)[0]+'; charset=utf-8')
            self.send({'error':'Not found'},404)
        except (ValueError,KeyError,SourceError) as e:
            self.send({'error':str(e)},400)

    def do_POST(self):
        if not self.valid_host(): return
        self.ensure_accounts()
        origin=self.headers.get('Origin')
        allowed={f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'}
        if origin and origin not in allowed:
            return self.send({'error':'Origin rejected'},403)
        if self.path.startswith(('/api/auth/','/api/whatsapp/')):return self.auth_route('POST')
        from auth import Auth
        auth=Auth(self.server.pulse_db);user=auth.session(self.headers.get('Cookie'))
        if not auth.setup_needed() and (not user or user['role']!='supervisor' or user['must_change']):return self.send({'error':'Supervisor sign-in required'},403)
        token=self.headers.get('X-Pulse-Token','')
        if not secrets.compare_digest(token,user['csrf'] if user else self.server.csrf):
            return self.send({'error':'Reload the local dashboard to refresh its session'},403)
        if self.path not in ('/api/operations-policy','/api/hosting','/api/import','/api/connections','/api/connections/schedule','/api/schedules/review','/api/supervisor','/api/fair-play/settings','/api/fair-play/request','/api/fair-play/cancel','/api/rosters','/api/career/sync'): return self.send({'error':'Not found'},404)
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<=0 or length>5_000_000: raise ValueError('Import limit is 5 MB')
            if 'application/json' not in self.headers.get('Content-Type',''): raise ValueError('Expected JSON')
            body=json.loads(self.rfile.read(length))
            if self.path=='/api/hosting':return self.send(self.server.bridge.setup_supervisor(body) if body.get('action')=='setup_supervisor' else self.server.bridge.configure(body))
            if self.path=='/api/rosters':
                import rosters
                return self.send(rosters.save(Path(self.server.store.path).parent,body,user['username'] if user else 'Local supervisor'))
            if self.path=='/api/career/sync':
                from analytics import dates
                from career import reconcile
                return self.send(reconcile(Path(self.server.store.path).parent,dates(body['from'],body['to'])))
            if self.path=='/api/supervisor':
                from supervisor import save
                import rosters
                root=Path(self.server.store.path).parent
                with rosters.scope(root,'all',body['date'],body.get('to')):result=save(root,body)
                return self.send(self.career_result(result,body['date'],body.get('to'),body=body))
            if self.path=='/api/fair-play/settings':
                from fair_play import configure
                return self.send(configure(Path(self.server.store.path).parent,body))
            if self.path=='/api/fair-play/request':
                from fair_play import request_now
                return self.send(request_now(Path(self.server.store.path).parent,body),202)
            if self.path=='/api/fair-play/cancel':
                from fair_play import cancel_request
                return self.send(cancel_request(Path(self.server.store.path).parent,body))
            if self.path=='/api/schedules/review':
                from shift_activity import review
                import rosters
                root=Path(self.server.store.path).parent
                with rosters.scope(root,'all',body['date']):result=review(root,body)
                return self.send(self.career_result(result,body['date']))
            if self.path=='/api/operations-policy':
                import operations_policy
                return self.send(operations_policy.save(Path(self.server.store.path).parent,body,user['username'] if user else 'Local supervisor'))
            if self.path.startswith('/api/connections'):
                if not isinstance(body,dict): raise ValueError('Expected a JSON object')
                if self.path.endswith('/schedule'): return self.send(self.server.connections.schedule(body))
                return self.send(self.server.connections.submit(body.get('provider'),body.get('action'),body),202)
            if not isinstance(body,dict) or not isinstance(body.get('csv'),str) or body.get('commit',False) not in (True,False): raise ValueError('Invalid import request')
            result=self.server.store.ingest(body['table'],body['csv'],commit=body.get('commit') is True)
            self.send(result)
        except (ValueError,KeyError,TypeError) as e:
            self.send({'error':str(e)},400)
        except (HTTPError,URLError,OSError):
            self.send({'error':'The website did not confirm this action. Check the hosted sign-in or worker pairing before retrying. Your passwords were not saved locally.'},503)

    def career_result(self,result,day,end=None,body=None):
        from career import reconcile,affected_days
        from analytics import dates
        try:
            closed=[d for d in (affected_days(Path(self.server.store.path).parent,body) if body else dates(day,end or day)) if d<datetime.now(DUBAI).date().isoformat()]
            for offset in range(0,len(closed),31):reconcile(Path(self.server.store.path).parent,closed[offset:offset+31])
        except (ValueError,OSError):result={**result,'warnings':['Saved. Sync career history after resolving source evidence.']}
        return result

    def auth_route(self,method):
        # Reuse exactly the hosted auth implementation on the trusted local server.
        from cloud_api import Handler as CloudHandler
        class LocalAuthHandler(CloudHandler):
            def init(inner):
                from auth import Auth
                inner.db=inner.server.pulse_db;inner.auth=Auth(inner.db,inner.server.csrf);inner.user=inner.auth.session(inner.headers.get('Cookie'))
                from cloud_engine import Engine
                inner.engine=Engine(inner.db)
                import rosters
                local_root=Path(inner.server.store.path).parent
                inner.engine.roster_names=lambda:[r['name'] for r in rosters.active_members(local_root)]
                inner.engine.agent_group=lambda name:next((r['group'] for r in rosters.active_members(local_root) if r['name']==name),None)
        proxy=object.__new__(LocalAuthHandler);proxy.__dict__=self.__dict__
        proxy.expected_origin='http://'+self.headers['Host']
        if method=='POST':return proxy.do_POST()
        return proxy.do_GET()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8766)
    parser.add_argument('--db',default=str(BASE.parent/'data'/'performance.sqlite3'))
    args=parser.parse_args()
    # Lock the data directory, not just the port: two schedulers must never
    # refresh the same vendor session concurrently.
    import msvcrt
    lock_path=Path(args.db).parent/'collector.lock'
    lock_path.parent.mkdir(parents=True,exist_ok=True)
    instance_lock=lock_path.open('a+b')
    try:
        instance_lock.seek(0)
        if not instance_lock.read(1):
            instance_lock.write(b'1'); instance_lock.flush()
        instance_lock.seek(0)
        msvcrt.locking(instance_lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        instance_lock.close()
        raise SystemExit('This data directory already has a running collector. Open http://127.0.0.1:8766/')
    store=Store(args.db)
    server=Server(('127.0.0.1',args.port),Handler)
    server.store=store
    server.connections=Connections(Path(args.db).parent)
    from live import Live
    server.live=Live(server.connections.vault)
    server.csrf=secrets.token_urlsafe(32)
    from cloud_store import Database
    server.pulse_db=Database(sqlite_path=Path(args.db).parent/'accounts.sqlite3')
    server.pulse_origin=f'http://127.0.0.1:{args.port}'
    from bridge import Bridge
    server.bridge=Bridge(server)
    print(f'Pulse local dashboard: http://127.0.0.1:{args.port}',flush=True)
    print(f'Connect your sources: http://127.0.0.1:{args.port}/connections',flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        server.connections.stop.set()
        server.live.stop.set()
        server.bridge.stop.set()
        server.server_close()


if __name__=='__main__': main()
