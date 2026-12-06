"""Supervisor-triggered cloud operations. No background worker, cron or AI service."""
import base64
import json
import time
import uuid
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from cloud_runtime import Runtime, allowed
from cloud_sources import Sources
from cloud_zoho import Zoho, RecipientError
from source_clients import SourceError, Challenge, DUBAI
from state_io import write
import fair_play
import rosters


class Engine:
    def __init__(self, db):
        self.db=db;self.runtime=Runtime(db);self.sources=Sources(self.runtime)

    def active(self):
        found=self.db.cache('execution-mode')
        return bool(found and found['data'].get('mode')=='cloud-manual')

    def roster_names(self):
        with self.runtime.workspace(files={'rosters/agents.json'}) as (root,persist):return [r['name'] for r in rosters.active_members(root)]

    def agent_group(self,name):
        with self.runtime.workspace(files={'rosters/agents.json'}) as (root,persist):
            row=next((r for r in rosters.active_members(root) if r['name']==name),None)
            return row['group'] if row else None

    def chat_context(self):
        """Current availability shared with read-only chat monitoring."""
        import supervisor
        day=datetime.now(DUBAI).date().isoformat()
        files={'rosters/agents.json','schedules/supervisor.json','schedules/'+day[:7]+'.json'}
        with self.runtime.workspace(files=files) as (root,persist):
            records=rosters.load(root)['agents'];now=datetime.now(DUBAI)
            with rosters.scope(root,'all',day):
                base,collected=supervisor.base_rows(root,day)
                rows={r['name']:r for r in supervisor.effective_rows(root,day,base)}
            try:fresh=bool(collected and 0<=(now-datetime.fromisoformat(collected)).total_seconds()<=7200)
            except (ValueError,TypeError):fresh=False
            active={r['name'] for r in rosters.active_members(root)};people=[]
            for record in records:
                name=record['name'];row=rows.get(name,{})
                proven=fresh or bool(row.get('supervisor_override'))
                unavailable=name not in active or proven and (row.get('leave_recorded') or row.get('day_type') in ('OffDay','Leave'))
                label='Archived' if name not in active else row.get('leave_code') if unavailable and row.get('assignment') else 'Sick leave' if unavailable and 'sick' in str(row.get('leave_code','')).lower() else 'Off / leave' if unavailable else 'Scheduled' if proven and row.get('intervals') else 'Unknown · refresh availability'
                people.append({'name':name,'aliases':list(set([name]+record.get('chat',[]))),'unavailable':bool(unavailable),'label':label,'active':name in active})
            return {'date':day,'roster_at':collected,'fresh':fresh,'people':people}

    def roster_revision(self):
        with self.runtime.workspace(files={'rosters/agents.json'}) as (root,persist):return rosters.revision(rosters.load(root))

    def coverage(self):
        # Date inventory is metadata only; do not download report bodies for calendars.
        with self.db.transaction() as q:rows=q.execute("SELECT path FROM pulse_artifacts WHERE path LIKE 'source-reports/%'").fetchall()
        days={}
        for row in rows:
            pieces=row['path'].split('/')
            if len(pieces)!=3:continue
            day,name=pieces[1:]
            if not __import__('re').fullmatch(r'\d{4}-\d{2}-\d{2}',day):continue
            days.setdefault(day,set()).add(name)
        catalog=[{'date':d,'voice':'brightpattern-surveys.csv' in files,'aux':'brightpattern-aux.csv' in files,'login_logout':'brightpattern-login_logout.csv' in files,'chat_closed':'twixor-closed.xlsx' in files,'chat':{'twixor-closed.xlsx','twixor-missed.xlsx'}<=files} for d,files in sorted(days.items())]
        return {'dates':catalog,'note':'Synced source dates; individual attribution may still be incomplete.'}

    def operations_policy(self):
        import operations_policy
        with self.runtime.workspace(files={'operations/policy.json','rosters/agents.json'}) as (root,_):return operations_policy.public(root)

    def performance(self,start,end,names=None,comparison='day'):
        import performance
        a,b=datetime.fromisoformat(start).date(),datetime.fromisoformat(end).date()
        if a.isoformat()!=start or b.isoformat()!=end or not 0<=(b-a).days<=365:raise ValueError('Choose an ordered range of up to 366 days')
        if comparison not in ('day','month'):raise ValueError('Choose daily or monthly comparison')
        with self.runtime.workspace(report_range=(start,end)) as (root,_):return performance.report(root,start,end,names,comparison)

    def notifications(self,user):
        import performance
        day=datetime.now(DUBAI).date();prior=(day-timedelta(days=1)).isoformat()
        key='/api/notifications:'+day.isoformat()+':'+self.roster_revision()
        cached=self.db.cache(key)
        if cached and time.time()-cached['at']<60:value=cached['data']
        else:
            with self.runtime.workspace(report_range=(prior,prior)) as (root,_):value=performance.notifications(root,day.isoformat())
            self.db.put(key,value)
        value=json.loads(json.dumps(value))
        if user['role']=='agent':
            value['items']=[{**item,'href':'/performance'} for item in value['items'] if item['name']==user.get('agent')]
            value['awaiting_evidence']=None
        if user['role']=='supervisor':
            from whatsapp_center import Center
            live=Center(self.db).view(user,self.roster_names(),'live',self.chat_context())
            value['items'] += [{**item,'title':'WhatsApp needs attention','href':'/#live','severity':'attention'} for item in live.get('incidents',[])]
        return value

    def status(self):
        z=self.runtime.secret('zoho')
        return {'mode':'cloud-manual','message':'Runs on the website when a supervisor clicks Collect or Distribute now. No PC or ChatGPT subscription is required.',
                'zoho':{'configured':bool(z.get('client_id')),'connected':bool(z.get('refresh_token')),'region':z.get('region','US')},'jobs':self.db.jobs()}

    def refresh_career(self,root,result,day,end=None,body=None):
        from career import reconcile,affected_days
        from analytics import dates
        try:
            closed=[d for d in (affected_days(root,body) if body else dates(day,end or day)) if d<datetime.now(DUBAI).date().isoformat()]
            for offset in range(0,len(closed),31):reconcile(root,closed[offset:offset+31])
        except (SourceError,ValueError):result={**result,'warnings':['Saved. Career reconciliation needs complete source reports; sync career history after resolving the evidence.']}
        return result

    def view(self,key):
        path=urlsplit(key).path;q=parse_qs(urlsplit(key).query)
        if path=='/api/zoho/config':
            with self.runtime.workspace(files={'rosters/agents.json','fair-play/settings.json'}) as (root,_):
                config=fair_play.settings(root);agents=rosters.qualifier_rows(root)
                return {'agents':[{'id':r['id'],'name':r['name'],'active':r.get('active',True),'zoho_user_id':r.get('zoho_user_id')} for r in agents],
                    'settings':{'filters':config['zoho_filters'],'jaffar_include_suzuki':config['jaffar_include_suzuki'],'excluded_agents':config['excluded_agents'],'citroen_specialist':config['citroen_specialist'],'opt_out_reasons':config['opt_out_reasons'],'summary':__import__('zoho_config').describe(config['zoho_filters'])},
                    'roster_revision':rosters.revision(rosters.load(root)),'message':'Zoho identity and Fair Play routing use the shared agent registry.'}
        if path=='/api/zoho/schema':
            return Zoho(self.runtime).schema(validate_owners=False)
        if path=='/api/connections':
            value={**self.sources.status(),**self.status()}
            imported=self.db.cache('roster-export-status');meta=imported['data'] if imported else {}
            value['roster_import']={'ready':meta.get('verified_on')==datetime.now(DUBAI).date().isoformat() and meta.get('expires',0)>time.time(),'selected':meta.get('selected',False)}
            with self.db.transaction() as db:
                reports=db.execute("SELECT path,updated FROM pulse_artifacts WHERE path LIKE 'source-reports/%' OR path LIKE 'schedules/____-__.json' OR path='quality/call-audits.json'").fetchall()
            for provider,source in value['sources'].items():
                required={'brightpattern':{'brightpattern-aux.csv','brightpattern-surveys.csv','brightpattern-login_logout.csv'},
                    'twixor':{'twixor-closed.xlsx','twixor-missed.xlsx'},'greythr':set(),'frappe':set()}[provider]
                by_day={};timestamps=[]
                for row in reports:
                    bits=row['path'].split('/')
                    if provider=='frappe':
                        if bits[0]=='quality':timestamps.append(row['updated'])
                        continue
                    if provider=='greythr' and bits[0]=='schedules':
                        by_day[bits[1][:-5]]=set();timestamps.append(row['updated'])
                    elif len(bits)==3 and bits[2] in required:
                        by_day.setdefault(bits[1],set()).add(bits[2]);timestamps.append(row['updated'])
                complete=[day for day,found in by_day.items() if required<=found]
                source['reports']={'latest_complete':max(complete,default=None),'complete_periods':len(complete),
                    'last_saved_at':max(timestamps,default=None)}
            return value
        report_range=None
        if path=='/api/analytics':report_range=(q['from'][0],(datetime.fromisoformat(q['to'][0])+timedelta(days=1)).date().isoformat())
        elif path in ('/api/schedules/day','/api/supervisor','/api/fair-play'):report_range=(q['date'][0],q['date'][0])
        elif path=='/api/schedules':report_range=(q['month'][0]+'-01',q['month'][0]+'-31')
        with self.runtime.workspace(report_range=report_range,source_names={'roster-coverage.json'} if path=='/api/rosters' else None) as (root,persist):
            if path=='/api/rosters':return rosters.public(root)
            if path=='/api/analytics':
                from analytics import report
                from crm import operational_snapshot as snapshot
                from sharing import render
                with rosters.scope(root,q.get('group',['qualifiers'])[0],q['from'][0],q['to'][0],active_only=True):
                    value=report(root,q['from'][0],q['to'][0],q['days'][0].split(',') if q.get('days') else None)
                from operations_policy import hours
                value['operations_hours']=hours(root)
                from cloud_live import view
                live=self.db.cache('cloud-live')
                if q.get('group',['qualifiers'])[0]=='qualifiers':
                    current={r['name'] for r in rosters.active_members(root)}
                    live_value=view(live['data'] if live else None)
                    if live_value.get('brightpattern',{}).get('agents') is not None:live_value['brightpattern']['agents']=[r for r in live_value['brightpattern']['agents'] if r['name'] in current]
                    value.update(crm=snapshot(root),live=live_value)
                    value['sharing_preview']=render(value)
                else:value.pop('live',None)
                return value
            if path=='/api/schedules':
                from schedule_calendar import month_view
                month=q['month'][0]
                with rosters.scope(root,'all',month+'-01',month+'-31',active_only=True):return month_view(root,month)
            if path=='/api/schedules/day':
                from shift_activity import day_view
                with rosters.scope(root,'all',q['date'][0]):return day_view(root,q['date'][0])
            if path=='/api/supervisor':
                from supervisor import view
                with rosters.scope(root,'all',q['date'][0]):return view(root,q['date'][0])
            if path=='/api/fair-play':
                value=fair_play.snapshot(root,q['date'][0]);value['settings']['mode']='manual';value['schedule_slots']=[]
                paused=self.db.cache('cloud-allocation-paused')
                if paused:value['settings']['enabled']=not paused['data']['paused']
                hr=self.sources.status()['sources']['greythr']
                imported=value['settings']['roster_source']=='supervisor-export'
                value['connection_ready']=bool(self.status()['zoho']['connected'] and (fair_play.export_ready(root,q['date'][0]) if imported else hr['saved'] and hr['state']=='connected'))
                value['execution_mode']='cloud-manual';return value
        raise ValueError('Unknown report view')

    def progress(self,ident,phase,done=None,total=None):
        """Live progress for the operations toast and the Fair Play bar (no lead data)."""
        try:self.db.put('op-progress:'+ident,{'phase':phase,'done':done,'total':total,'at':int(time.time())})
        except Exception:pass

    def cancelled(self,ident):
        return bool(ident and self.db.cache('op-cancel:'+ident))

    def zoho_check(self,root,zoho):
        """Connection plus live recipient readiness, named per agent so any blocker is obvious."""
        try:
            zoho.schema(root=root,skip_inactive=True)
        except RecipientError as error:
            return {'saved':True,'state':'blocked','fair_play_ready':False,'message':'Zoho is connected, but '+str(error)[0].lower()+str(error)[1:],
                'recipients':error.recipients,'warnings':zoho.warnings}
        ready=[r for r in zoho.recipients if r['ready']]
        if zoho.skipped:
            from cloud_zoho import describe
            message=('Zoho connected. Fair Play will use '+str(len(ready))+' active recipients and skip '+describe(zoho.skipped)
                +' (not an active Zoho user); their open leads will be redistributed. Archive them in Accounts → Agent registry & Zoho to make this permanent.')
            return {'saved':True,'state':'ready_with_skips','fair_play_ready':True,'recipients':zoho.recipients,'skipped':zoho.skipped,'warnings':zoho.warnings,'message':message}
        return {'saved':True,'state':'ready','fair_play_ready':True,'recipients':zoho.recipients,'skipped':[],'warnings':zoho.warnings,
            'message':'Zoho connected. All '+str(len(ready))+' Fair Play recipients are active Zoho users.'}

    def report_crm(self,root,zoho):
        import crm,crm_actions
        today=datetime.now(DUBAI).date();end=(today-timedelta(days=1)).isoformat();start=end[:8]+'01'
        errors=[]
        try:
            if not zoho.schema_checked:zoho.schema(root=root,validate_owners=False)
            payload={k:zoho.coql(v) for k,v in crm.queries(root=root,fields=zoho.fields).items()}
            crm.save(root,payload,crm.rules(root))
        except (SourceError,ValueError):errors.append('Pending/overdue refresh failed; previous snapshot kept')
        try:
            data=[];seen=set()
            for offset in range(0,200000,2000):
                value=zoho.coql(crm_actions.query(start,end,offset))
                for row in value['data']:
                    if row.get('id') in seen:raise ValueError('Duplicate activity page')
                    seen.add(row.get('id'));data.append(row)
                if not value['info']['more_records']:break
                if not value['data']:raise ValueError('Incomplete activity page')
            else:raise ValueError('Activity pagination safety limit')
            # Raw Phone/Mobile exist only in memory, then become keyed hashes.
            crm_actions.save(root,{'data':data,'info':{'more_records':False}},start,end)
            data.clear()
        except (SourceError,ValueError):errors.append('Qualification correlation refresh failed; previous snapshot kept')
        finally:fair_play.reported(root,today.isoformat())
        return errors

    def distribute(self,root,persist,ident,created,expires):
        recovery=self.db.cache('cloud-recovery')
        if recovery and recovery['data'].get('incomplete'):raise ValueError('Fair Play is paused for database recovery. Reconcile the original hosted allocation history before distributing leads.')
        day=datetime.now(DUBAI).date().isoformat()
        fair_play.due(root)  # Expire old manual requests without starting background work.
        paused=self.db.cache('cloud-allocation-paused')
        if paused:fair_play.configure(root,{'enabled':not paused['data']['paused']})
        job=fair_play.request_now(root,external={'id':ident,'created':created,'expires':expires})
        request_id=job['id'];begun=False;phase='GreytHR roster collection';zoho=Zoho(self.runtime,time.monotonic()+225)
        def checkpoint(name):
            self.progress(ident,name)
            if self.cancelled(ident):raise ValueError('Stopped by a supervisor before owner changes started')
        try:
            phase='Zoho recipient validation';checkpoint('Checking Zoho recipients')
            recipients=set(fair_play.recipients(root,day).values())
            if not recipients:raise ValueError('No active, opted-in qualifier has a Zoho user ID; update Accounts → Agent registry & Zoho')
            zoho.schema(root=root,recipient_ids=recipients,skip_inactive=True);skipped=list(zoho.skipped)
            phase='GreytHR roster collection';checkpoint('Refreshing the GreytHR roster')
            if fair_play.settings(root)['roster_source']=='supervisor-export':
                if not fair_play.export_ready(root,day,exclude=skipped+fair_play.settings(root)['excluded_agents']):raise ValueError('Upload a fresh, complete supervisor-verified GreytHR export for today before distributing')
            else:
                # Direct mode always collects every roster page before planning.
                with rosters.scope(root,'all',day[:8]+'01',day):
                    self.sources.collect(root,persist,'greythr',day)
            phase='Zoho backlog collection';checkpoint('Reading the Zoho backlog');snapshot=zoho.backlog(root=root)
            phase='Allocation planning';checkpoint('Planning allocation')
            plan=fair_play.prepare(root,snapshot,day,unavailable=skipped)
            fair_play.begin(root,plan['id'],request_id=request_id);begun=True;phase='Owner allocation'
            run=fair_play.read(root,fair_play.run_file(day,request_id),{})
            total=len(run['changes']);done=0;self.progress(ident,'Moving lead owners',0,total)
            for offset in range(0,len(run['changes']),100):
                changes=run['changes'][offset:offset+100]
                fresh=zoho.backlog([r['id'] for r in changes],root)
                arguments=fair_play.batch(root,day,offset,fresh,request_id=request_id)
                modified={r['id']:r['Modified_Time'] for r in fresh['data']}
                for index,row in enumerate(arguments['body']['data']):
                    zoho.remaining()
                    paused=self.db.cache('cloud-allocation-paused')
                    if paused and paused['data']['paused']:raise ValueError('Allocation paused; remaining owner changes stopped')
                    if self.cancelled(ident):raise ValueError('Stopped by a supervisor; remaining owner changes were not made')
                    # Re-evaluate pause, availability, human changes and expiry for every owner PUT.
                    latest=zoho.backlog([r['id'] for r in changes],root)
                    fair_play.batch(root,day,offset,latest,request_id=request_id,allow_acknowledged=True)
                    paused=self.db.cache('cloud-allocation-paused')
                    if paused and paused['data']['paused']:raise ValueError('Allocation paused; remaining owner changes stopped')
                    run=fair_play.read(root,fair_play.run_file(day,request_id),{})
                    run['inflight']={'id':row['id'],'at':datetime.now(DUBAI).isoformat()}
                    fair_play.write(root,fair_play.run_file(day,request_id),run)
                    one={**arguments,'body':{**arguments['body'],'data':[row]}}
                    result=zoho.update_owner(one,modified[row['id']])
                    fair_play.record_one(root,day,offset+index,result,request_id=request_id)
                    done+=1;self.progress(ident,'Moving lead owners',done,total)
                    if not all(r.get('code')=='SUCCESS' and r.get('status')=='success' for r in result.get('data',[])):
                        raise SourceError('Zoho rejected an owner change; remaining changes were stopped')
                    if not result['data'][0].get('details',{}).get('Modified_Time'):
                        # Keep correlation exclusions complete even if the response omits its timestamp.
                        verified=zoho.backlog([row['id']],root)
                        if len(verified['data'])!=1 or verified['data'][0].get('Owner',{}).get('id')!=row['Owner']['id']:
                            raise SourceError('Owner acknowledgment needs an audit; further writes stopped')
                        run=fair_play.read(root,fair_play.run_file(day,request_id),{})
                        run['results'][-1]['modified']=verified['data'][0]['Modified_Time']
                        fair_play.write(root,fair_play.run_file(day,request_id),run)
            # Include records that left the backlog, to verify every attempted owner.
            self.progress(ident,'Verifying owners in Zoho',total,total)
            verification=zoho.backlog(root=root)
            known={r['id'] for r in verification['data']}
            missing=[r['id'] for r in run['changes'] if r['id'] not in known]
            for offset in range(0,len(missing),100):verification['data']+=zoho.backlog(missing[offset:offset+100],root)['data']
            result=fair_play.finish(root,day,verification,request_id=request_id)
        except (SourceError,ValueError) as error:
            message=phase+' stopped. '+str(error)[:400]+(' Review the owner audit before another distribution.' if begun else ' No lead owners changed.')
            result=fair_play.finish(root,day,error=message,request_id=request_id) if begun else fair_play.fail_collection(root,day,message,request_id=request_id)
        except Exception:
            # Unknown failures are never reported as success or retried.
            if begun:fair_play.finish(root,day,error='Unconfirmed cloud response; supervisor audit is required',request_id=request_id)
            else:fair_play.fail_collection(root,day,'Cloud collection failed before any owner changes',request_id=request_id)
            raise
        try:
            warnings=self.report_crm(root,zoho)
        except (SourceError,ValueError):
            fair_play.reported(root,day);warnings=['Reporting refresh failed; previous snapshots kept']
        return {**result,'saved':True,'message':result.get('message','Allocation complete'),'warnings':warnings}

    def execute(self,kind,body,ident,created,expires):
        recovery=self.db.cache('cloud-recovery')
        if kind=='/api/fair-play/settings' and body.get('enabled') and recovery and recovery['data'].get('incomplete'):
            raise ValueError('Fair Play remains paused until the original hosted allocation history is reconciled.')
        if kind=='/api/connections' and body.get('action') in ('login','check','forget','configure'):
            # Credential checks and updates do not download historical report files.
            # Fair Play settings are needed so opted-out agents are not treated as recipients.
            with self.runtime.workspace(files={'rosters/agents.json','fair-play/settings.json'}) as (root,persist):
                if body.get('provider')!='zoho':return self.sources.action(root,persist,body)
                zoho=Zoho(self.runtime)
                if body['action']=='configure':return zoho.configure(body)
                if body['action']=='forget':self.runtime.secret('zoho',None);return {'saved':True}
                if body['action']=='check':return self.zoho_check(root,zoho)
                raise ValueError('Choose Configure, Check, Refresh or Disconnect')
        if kind=='/api/live':
            from cloud_live import collect,view
            # Queue reads need reporting identities, not every historical report.
            with self.runtime.workspace(files={'rosters/agents.json'}) as (root,persist):
                with rosters.scope(root,'all',active_only=True):
                    previous=self.db.cache('cloud-live');value=collect(self.sources,previous['data'] if previous else None)
                    if value.get('brightpattern',{}).get('agents') is not None:value['brightpattern']['agents']=[r for r in value['brightpattern']['agents'] if r['name'] in set(rosters.names())]
            self.db.put('cloud-live',value)
            return {'saved':True,'live':view(value),'warnings':value['warnings'],'message':'Live queue refresh attempted in the cloud'}
        if kind=='/api/crm/refresh':
            # Aggregate tab refreshes must not download the entire report archive.
            import crm
            fence=uuid.uuid4().hex;now=int(time.time())
            with self.db.transaction() as q:
                changed=q.execute('INSERT INTO pulse_leases VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET token=excluded.token,expires=excluded.expires WHERE pulse_leases.expires<=?',('operations',fence,now+120,now)).rowcount
                if not changed:raise ValueError('Another cloud operation is running; refresh after it finishes')
            try:
                with self.runtime.workspace(files={'rosters/agents.json','fair-play/settings.json'}) as (root,_):
                    zoho=Zoho(self.runtime);zoho.schema(root=root,validate_owners=False)
                    value=crm.project({k:zoho.coql(v) for k,v in crm.queries(root=root,fields=zoho.fields).items()},crm.rules(root),root)
                self.runtime.put('crm/current.json',json.dumps(value,allow_nan=False).encode(),fence=fence)
                with self.runtime.workspace(files={'rosters/agents.json','fair-play/settings.json','crm/current.json'}) as (root,_):
                    return {'saved':True,'crm':crm.operational_snapshot(root)}
            finally:
                with self.db.transaction() as q:q.execute('DELETE FROM pulse_leases WHERE name=? AND token=?',('operations',fence))
        # Pause must take effect while another invocation holds the operation lease.
        if kind=='/api/fair-play/settings' and set(body)=={'enabled'}:
            if type(body['enabled']) is not bool:raise ValueError('Choose enabled or paused')
            self.db.put('cloud-allocation-paused',{'paused':not body['enabled']})
            return {'saved':True,'enabled':body['enabled']}
        with self.runtime.workspace(mutate=True) as (root,persist):
            if kind=='/api/zoho/config':
                updates={}
                zoho=None
                if 'eligible_agents' in body:
                    eligible=body.get('eligible_agents')
                    roster_names=rosters.qualifier_names(root)
                    if not isinstance(eligible,list) or any(name not in roster_names for name in eligible) or len(set(eligible))!=len(eligible):raise ValueError('Choose Fair Play agents from the shared qualifier registry')
                    by_name={r['name']:r for r in rosters.active_members(root,'qualifiers')}
                    if any(name not in by_name for name in eligible):raise ValueError('Archived agents cannot be opted into new Fair Play allocations')
                    if any(not by_name[name].get('zoho_user_id') for name in eligible):raise ValueError('Add a Zoho user ID in Accounts → Agent registry & Zoho before opting this agent in')
                    # Saves instantly; live Zoho status is re-validated (and inactive users skipped) at every allocation.
                    updates['excluded_agents']=[name for name in roster_names if name not in eligible]
                if 'opt_out_reasons' in body:updates['opt_out_reasons']=body['opt_out_reasons']
                if 'jaffar_include_suzuki' in body:
                    if type(body['jaffar_include_suzuki']) is not bool:raise ValueError('Choose whether the Citroën specialist may also receive Suzuki leads')
                    updates['jaffar_include_suzuki']=body['jaffar_include_suzuki']
                if 'filters' in body:
                    if zoho is None:zoho=Zoho(self.runtime);zoho.schema(root=root,validate_owners=False)
                    updates.update(zoho_filters=body['filters'],_zoho_fields=zoho.fields)
                config=fair_play.settings(root)
                if 'excluded_agents' in updates:updates['eligibility_revision']=config['eligibility_revision']
                saved=fair_play.configure(root,updates)
                parts=(['lead filters'] if 'filters' in body else [])+(['Fair Play availability'] if 'eligible_agents' in body or 'opt_out_reasons' in body else [])+(['Citroën routing'] if 'jaffar_include_suzuki' in body else [])
                return {'saved':True,'settings':{'filters':saved['zoho_filters'],'jaffar_include_suzuki':saved['jaffar_include_suzuki'],'excluded_agents':saved['excluded_agents'],'opt_out_reasons':saved['opt_out_reasons']},
                    'message':('Saved '+' and '.join(parts) if parts else 'Saved')+'. CRM refresh and Fair Play use it from the next run.'}
            if kind=='/api/operations-policy':
                import operations_policy
                return operations_policy.save(root,body,body.pop('_actor','supervisor'))
            if kind=='/api/rosters':
                note=''
                if body.get('group')=='qualifiers' and str(body.get('zoho_user_id') or '').strip():
                    wanted=str(body['zoho_user_id']).strip()
                    existing=next((r for r in rosters.load(root)['agents'] if r['id']==body.get('id')),None)
                    if not existing or existing.get('zoho_user_id')!=wanted:
                        schema=Zoho(self.runtime).schema(root=root,validate_owners=False)
                        identity=next((u for u in schema['users'] if u['id']==wanted),None)
                        if identity is None:raise ValueError('Zoho CRM has no user with ID '+wanted+'. Copy the ID from Zoho → Setup → Users.')
                        # Inactive users can be mapped (e.g. before activation); Fair Play skips them until active.
                        if identity.get('status')!='active':note=' Zoho reports this user as '+str(identity.get('status') or 'inactive')+'; Fair Play will skip them until the Zoho user is active.'
                result=rosters.save(root,body,body.pop('_actor','supervisor'))
                active={r['name'] for r in rosters.active_members(root,'qualifiers')}
                config=fair_play.settings(root)
                covers={key:None for key in ('citroen_primary','citroen_backup') if config.get(key) and config[key] not in active}
                if covers:fair_play.configure(root,covers)
                return {**result,'message':'Saved. Reports, live monitoring and Fair Play use the updated registry; history retained.'+note}
            if kind=='/api/career/sync':
                from career import reconcile
                from analytics import dates
                end=body.get('to') or (datetime.now(DUBAI).date()-timedelta(days=1)).isoformat()
                start=body.get('from') or end[:8]+'01'
                return reconcile(root,dates(start,end))
            if kind=='/api/schedules/review':
                from shift_activity import review
                with rosters.scope(root,'all',body['date']):result=review(root,body)
                return self.refresh_career(root,result,body['date'])
            if kind=='/api/supervisor':
                from supervisor import save
                with rosters.scope(root,'all',body['date'],body.get('to')):result=save(root,body)
                return self.refresh_career(root,result,body['date'],body.get('to'),body=body)
            if kind=='/api/fair-play/settings':
                if body.get('mode','manual')!='manual':raise ValueError('Cloud mode is manual; no paid or automatic scheduler is enabled')
                result=fair_play.configure(root,{**body,'mode':'manual'})
                if 'roster_source' in body:
                    cache=self.db.cache('roster-export-status');self.db.put('roster-export-status',{**(cache['data'] if cache else {}),'selected':result['roster_source']=='supervisor-export'})
                return result
            if kind=='/api/fair-play/request':return self.distribute(root,persist,ident,created,expires)
            if kind=='/api/fair-play/cancel':return fair_play.cancel_request(root,body)
            if kind=='/api/fair-play/audit':
                run=fair_play.read(root,fair_play.run_file(body['date'],body.get('request_id'),body.get('slot')), {})
                if run.get('state')=='running':
                    if (datetime.now(DUBAI)-datetime.fromisoformat(run['started_at'])).total_seconds()<300:raise ValueError('Allocation is still running; wait before auditing')
                    fair_play.finish(root,body['date'],error='Interrupted cloud invocation; explicit supervisor review',request_id=body.get('request_id'),slot=body.get('slot'))
                zoho=Zoho(self.runtime);zoho.schema(root=root,validate_owners=False);rows=[]
                for offset in range(0,len(run.get('changes',[])),100):rows+=zoho.backlog([r['id'] for r in run['changes'][offset:offset+100]],root,filtered=False)['data']
                return fair_play.audit(root,body['date'],{'data':rows,'info':{'more_records':False}},request_id=body.get('request_id'),slot=body.get('slot'))
            if kind=='/api/connections':
                if body.get('provider')=='zoho':
                    zoho=Zoho(self.runtime)
                    if body.get('action')=='configure':return zoho.configure(body)
                    if body.get('action')=='forget':self.runtime.secret('zoho',None);return {'saved':True}
                    if body.get('action')=='check':return self.zoho_check(root,zoho)
                    if body.get('action')=='refresh':
                        zoho.schema(root=root,validate_owners=False)
                        return {'saved':True,'warnings':self.report_crm(root,zoho)+zoho.warnings,'message':'Zoho reporting attempt finished; prior snapshots are kept on failure'}
                    raise ValueError('Choose Configure, Check, Refresh or Disconnect')
                day=body.get('date') or datetime.now(DUBAI).date().isoformat()
                end=body.get('to') or day
                self.sources.cancel_check=(lambda:self.cancelled(ident));self.progress(ident,'Collecting from '+{'brightpattern':'BrightPattern','twixor':'Twixor','greythr':'GreytHR','frappe':'Frappe quality'}.get(body.get('provider'),'the source'))
                with rosters.scope(root,'all',day[:8]+'01',end):
                    result=self.sources.action(root,persist,body)
                if body.get('action')=='collect':
                    if body.get('provider')=='greythr':
                        from calendar import monthrange
                        end=day[:8]+str(monthrange(int(day[:4]),int(day[5:7]))[1])
                    result=self.refresh_career(root,result,day[:8]+'01' if body.get('provider')=='greythr' else day,end)
                return result
            if kind=='/api/connections/schedule':raise ValueError('Cloud collection is manual; no automatic schedule is enabled')
            if kind=='call-number':return self.sources.call_number(root,body['date'],body['id'])
        raise ValueError('Unknown cloud action')

    def action(self,kind,body,actor,ident):
        if kind in ('/api/rosters','/api/operations-policy') or (kind=='/api/connections' and body.get('action')=='import_roster'):body={**body,'_actor':actor}
        if kind=='/api/fair-play/request':body={}
        stored_body={k:v for k,v in body.items() if k not in ('username','password','client_secret','otp','captcha','token','cookie','file_base64')} if kind=='/api/connections' else body
        job=self.db.enqueue(kind,stored_body,actor,ident)
        # Credentials are never placed in the general-purpose queue.
        with self.db.transaction() as q:
            row=q.execute('SELECT state,result,created,expires FROM pulse_jobs WHERE id=?',(ident,)).fetchone()
            if row['state']=='done':return json.loads(row['result'])
            if row['state']!='queued':raise ValueError('This request was already claimed; inspect its status before another request')
            if row['expires']<=int(time.time()):raise ValueError('This request expired')
            changed=q.execute("UPDATE pulse_jobs SET state='claimed',claimed=? WHERE id=? AND state='queued'",(int(time.time()),ident)).rowcount
            if not changed:raise ValueError('This request was already claimed')
        try:
            return self._run(kind,body,ident,row)
        finally:
            with self.db.transaction() as q:q.execute("DELETE FROM pulse_cache WHERE key IN (?,?)",('op-progress:'+ident,'op-cancel:'+ident))

    def _run(self,kind,body,ident,row):
        try:
            result=self.execute(kind,body,ident,row['created'],row['expires'])
            from cloud_api import safe_result
            result=safe_result(kind,result);self.db.finish(ident,result)
            with self.db.transaction() as q:q.execute("DELETE FROM pulse_cache WHERE key LIKE '/api/%'")
            return result
        except Exception as e:
            message=str(e) if isinstance(e,(ValueError,SourceError)) else 'Cloud operation was not confirmed; inspect its status before trying again'
            self.db.finish(ident,{'error':message},'error')
            raise ValueError(message) from None

    def import_data(self,body):
        if self.active():raise ValueError('Cloud migration already completed; local data cannot overwrite online decisions')
        if body.get('action')=='artifact':
            name=body.get('path','')
            if not allowed(name):raise ValueError('Invalid cloud artifact path')
            raw=base64.b64decode(body.get('bytes',''),validate=True)
            if body.get('encoding')=='gzip':
                import zlib
                decoder=zlib.decompressobj(31);raw=decoder.decompress(raw,50_000_001)
                if len(raw)>50_000_000 or not decoder.eof:raise ValueError('Migration artifact exceeds size limit')
            # Enforce contact-free projections again at the receiving boundary.
            if name.endswith('.csv'):
                from cloud_sources import project_csv
                secret=self.runtime.secret('correlation-key')
                raw=project_csv(raw,name.rsplit('brightpattern-',1)[1][:-4],base64.b64decode(secret['bytes']))
            if name.endswith('.xlsx'):
                from cloud_sources import project_chat
                secret=self.runtime.secret('correlation-key');status='CLOSED' if name.endswith('closed.xlsx') else 'MISSED'
                raw=project_chat(raw,status,base64.b64decode(secret['bytes']))
            self.runtime.put(name,raw)
            return {'saved':True}
        if body.get('action')=='credentials':
            provider=body.get('provider')
            if provider not in ('brightpattern','twixor','greythr','correlation-key'):raise ValueError('Only native vendor connections may be migrated')
            value=body.get('value')
            if not isinstance(value,dict):raise ValueError('Invalid connection state')
            self.runtime.secret(provider,value)
            return {'saved':True}
        if body.get('action')=='activate':
            with self.runtime.workspace(mutate=True) as (root,persist):
                protected=fair_play.allocation_locks(root)
                if len(protected)!=body.get('protected_count'):raise ValueError('Prior allocation protection does not match; cloud activation stopped')
                if any(r.get('state')=='running' for r in fair_play.all_runs(root)):raise ValueError('A local allocation is still claimed; migration requires review')
                if not (root/'crm'/'correlation.key').exists():raise ValueError('Cloud correlation key was not migrated')
                fair_play.configure(root,{'mode':'manual'})
            self.db.put('execution-mode',{'mode':'cloud-manual','activated':int(time.time()),'protected_count':len(protected)})
            with self.db.transaction() as q:q.execute('DELETE FROM pulse_workers')
            return {'saved':True,'mode':'cloud-manual','protected_count':len(protected)}
        raise ValueError('Unknown migration operation')
