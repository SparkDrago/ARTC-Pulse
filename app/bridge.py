"""Outbound HTTPS bridge; vendor credentials and CRM execution stay on Windows."""
import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPCookieProcessor
from auth import AGENTS
from cloud_api import canonical, safe_result
from source_clients import DUBAI

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Bridge:
    def __init__(self, server):
        self.server=server;self.root=Path(server.store.path).parent;self.stop=threading.Event()
        self.state={'state':'not_paired','message':'Connect the hosted website from Hosting settings'}
        threading.Thread(target=self.run,daemon=True).start()

    def config(self):
        if (self.root/'hosting'/'cloud-mode.json').exists():return {}
        return self.server.connections.vault.read().get('cloud_bridge',{})

    def configure(self,body):
        if body.get('action')=='disconnect':
            self.server.connections.vault.set('cloud_bridge',None);self.state={'state':'not_paired','message':'Disconnected'};return self.state
        origin=body.get('origin','').rstrip('/');parts=urlsplit(origin)
        if parts.scheme!='https' or not parts.hostname or parts.username or parts.password or parts.path or parts.query or parts.fragment:
            raise ValueError('Use the HTTPS website address, without a path or password')
        if parts.hostname in ('localhost','127.0.0.1','169.254.169.254') or parts.hostname.endswith('.local'):
            raise ValueError('Use the deployed public website address')
        token=body.get('token','')
        if not isinstance(token,str) or not 40<=len(token)<=150:raise ValueError('Paste the worker pairing key from your hosted supervisor account')
        config={'origin':origin,'token':token}
        self.post('/api/worker/check',{},config)
        self.server.connections.vault.set('cloud_bridge',config)
        self.state={'state':'connected','origin':origin,'message':'Worker paired; reports sync automatically'}
        return self.state

    def post(self,path,body,config=None):
        config=config or self.config()
        request=Request(config['origin']+path,data=json.dumps(body,allow_nan=False).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+config['token']},method='POST')
        # No unverified TLS and no credentials in URLs, files or logs.
        with build_opener(NoRedirect).open(request,timeout=25) as response:return json.load(response)

    def setup_supervisor(self,body):
        """Human submits their new credentials here; bootstrap secret stays in DPAPI."""
        from http.cookiejar import CookieJar
        boot=self.server.connections.vault.read().get('cloud_bootstrap',{})
        if not boot.get('origin') or not boot.get('key'):raise ValueError('Hosted first-account setup is not configured on this worker')
        username=body.get('username','');password=body.get('password','')
        opener=build_opener(NoRedirect,HTTPCookieProcessor(CookieJar()))
        def send(path,value,csrf=None):
            headers={'Content-Type':'application/json','Origin':boot['origin']}
            if csrf:headers['X-Pulse-Token']=csrf
            req=Request(boot['origin']+path,data=json.dumps(value).encode(),headers=headers,method='POST')
            with opener.open(req,timeout=30) as response:return json.load(response)
        with opener.open(boot['origin']+'/api/auth/setup',timeout=30) as response:needed=json.load(response)['needed']
        if needed:send('/api/auth/setup',{'key':boot['key'],'username':username,'password':password})
        send('/api/auth/login',{'username':username,'password':password})
        with opener.open(boot['origin']+'/api/bootstrap',timeout=30) as response:session=json.load(response)
        key=send('/api/worker/pair',{},session['csrf'])['token']
        result=self.configure({'origin':boot['origin'],'token':key})
        self.server.connections.vault.set('cloud_bootstrap',None)
        return {**result,'saved':True,'website':boot['origin'],'message':'Supervisor created and local worker paired. Sign in on the website with your new credentials.'}

    def status(self):
        s=self.server.connections.status()
        return {'state':'connected','message':'Local worker online. Zoho actions use the connected Fair Play worker.','sources':{p:{k:v.get(k) for k in ('state','busy','last_success','progress')} for p,v in s['sources'].items()},'schedule':s['schedule']}

    def read(self,key):
        path=urlsplit(key).path;q=parse_qs(urlsplit(key).query)
        if canonical(path,q)!=key:raise ValueError('Invalid report key')
        if path=='/api/analytics':
            from analytics import report
            from crm import snapshot
            from sharing import render
            r=report(self.root,q['from'][0],q['to'][0],q.get('days',[''])[0].split(',') if q.get('days') else None)
            r['crm']=snapshot(self.root);r['sharing_preview']=render(r);r['live']=self.server.live.snapshot()
            return r
        if path=='/api/schedules':
            from schedule_calendar import month_view
            return month_view(self.root,q['month'][0])
        if path=='/api/schedules/day':
            from shift_activity import day_view
            return day_view(self.root,q['date'][0])
        if path=='/api/supervisor':
            from supervisor import view
            return view(self.root,q['date'][0])
        if path=='/api/fair-play':
            from fair_play import snapshot
            return snapshot(self.root,q['date'][0])
        if path=='/api/connections':
            s=self.server.connections.status()
            return {'sources':{p:{k:v.get(k) for k in ('saved','state','busy','message','last_success','progress')} for p,v in s['sources'].items()},'schedule':s['schedule'],'jobs':[]}
        raise ValueError('Unknown worker projection')

    def execute(self,job):
        kind=job['kind'];body=job['body']
        if int(time.time())>job['expires']:raise ValueError('Request expired before execution')
        if kind=='read':
            key=body['key'];self.publish(key);return {'saved':True}
        if kind=='call-number':
            from shift_activity import call_number
            return call_number(self.root,body['date'],body['id'])
        if kind=='/api/schedules/review':
            from shift_activity import review
            return review(self.root,body)
        if kind=='/api/supervisor':
            from supervisor import save
            return save(self.root,body)
        if kind=='/api/fair-play/settings':
            from fair_play import configure
            return configure(self.root,body)
        if kind=='/api/fair-play/request':
            from fair_play import request_now
            return request_now(self.root,external={'id':job['id'],'created':job['created'],'expires':job['expires']})
        if kind=='/api/fair-play/cancel':
            from fair_play import cancel_request
            return cancel_request(self.root,body)
        if kind=='/api/connections/schedule':return self.server.connections.schedule(body)
        if kind=='/api/connections':
            if body.get('action')!='collect' or body.get('provider') not in self.server.connections.clients:raise ValueError('Only collection is allowed remotely')
            return self.server.connections.submit(body['provider'],'collect',body)
        raise ValueError('Unknown worker action')

    def publish(self,key):
        value=safe_result('read',self.read(key))
        self.post('/api/worker/publish',{'key':key,'value':value})

    def publish_action_views(self,job):
        kind=job['kind'];day=job['body'].get('date')
        if kind in ('/api/schedules/review','/api/supervisor') and day:
            for path,query in [('/api/schedules/day',{'date':[day]}),('/api/schedules',{'month':[day[:7]]}),('/api/supervisor',{'date':[day]})]:
                self.publish(canonical(path,query))
        if kind.startswith('/api/fair-play/') or kind=='/api/supervisor':
            self.publish(canonical('/api/fair-play',{}))
        if kind.startswith('/api/connections'):
            self.publish('/api/connections')

    def process(self,job):
        import re
        if not re.fullmatch('[a-f0-9]{32}',str(job.get('id',''))):raise ValueError('Invalid worker claim identifier')
        journal=self.root/'hosting'/'claims';journal.mkdir(parents=True,exist_ok=True)
        path=journal/(job['id']+'.json')
        # Exclusive persistent claim: no automatic replay after uncertain execution.
        try:
            with path.open('x',encoding='utf-8') as f:json.dump({'id':job['id'],'kind':job['kind'],'state':'claimed','at':int(time.time())},f)
        except FileExistsError:
            self.post('/api/worker/ack',{'id':job['id'],'state':'error','result':{'error':'This action was already claimed locally. Supervisor review is required; it was not replayed.'}});return
        try:
            result=self.execute(job)
            self.publish_action_views(job)
            self.post('/api/worker/ack',{'id':job['id'],'result':safe_result(job['kind'],result)})
            path.write_text(json.dumps({'id':job['id'],'kind':job['kind'],'state':'acknowledged','at':int(time.time())}),encoding='utf-8')
        except Exception as e:
            # No arbitrary upstream errors, tokens or contact values in hosted logs.
            known=('expired','changed','paused','audit','reload','overlap','outside','already','required','choose','invalid')
            message=str(e) if isinstance(e,ValueError) and any(k in str(e).lower() for k in known) else 'Worker could not confirm this action. Inspect local Pulse before requesting another action.'
            self.post('/api/worker/ack',{'id':job['id'],'state':'error','result':{'error':message}})
            path.write_text(json.dumps({'id':job['id'],'kind':job['kind'],'state':'needs_review','at':int(time.time())}),encoding='utf-8')

    def run(self):
        last_sync=0
        while not self.stop.is_set():
            config=self.config()
            if config:
                try:
                    r=self.post('/api/worker/poll',{'status':self.status()})
                    if r.get('job'):self.process(r['job'])
                    if time.time()-last_sync>60:
                        today=datetime.now(DUBAI).date();end=(today-timedelta(days=1)).isoformat()
                        for path,q in [('/api/analytics',{'from':[end[:8]+'01'],'to':[end]}),('/api/connections',{}),('/api/fair-play',{})]:
                            self.publish(canonical(path,q))
                        last_sync=time.time()
                    self.state={'state':'connected','origin':config['origin'],'last_sync':int(last_sync),'message':'Hosted reports connected'}
                except Exception:
                    self.state={'state':'attention','origin':config['origin'],'message':'Hosted sync unavailable. Check website connection, database and worker pairing; prior reports are preserved.'}
            self.stop.wait(5)
