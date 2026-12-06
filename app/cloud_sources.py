"""Finite manual vendor operations and customer-free durable report projections."""
import csv
import base64
import io
import json
import tempfile
from datetime import datetime
from pathlib import Path
from source_clients import BrightPattern, Twixor, Challenge, SourceError, ReportExecutionError, DUBAI
from greythr import GreytHR
from frappe_quality import Frappe
from native_reports import read_csv, csv_bytes, AGENTS, ALIASES
from twixor_report import read_export, summarize
from crm_actions import phone_token, key
from state_io import write
from cloud_runtime import temporary_workspace
from rosters import names as roster_names, aliases as roster_aliases, record_coverage

CLIENTS={'brightpattern':BrightPattern,'twixor':Twixor,'greythr':GreytHR,'frappe':Frappe}


class CancelFlag:
    """Event-like view of a supervisor cancel request, polled by report waits."""
    def __init__(self,check):self.check=check
    def is_set(self):
        try:return bool(self.check())
        except Exception:return False
    def wait(self,seconds):
        import time as _time
        _time.sleep(seconds);return self.is_set()
VOICE={'callId','start_time','caller_phone_type','callee_phone_type','talk_time','queue_time','hold_time','acw_time','survey_csat','survey_fcr','disposition','Brand','service_name','from_phone','original_destination_phone','callee_login_id','agent_disposition_name','call_type'}
AUX={'Agent','Duration Sec','Activity Label','Entry Date','End Date','Session ID','detail'}
LOGIN={'date_dubai','Agent','Login Duration','session_count','First Login','Last Logout'}
# Header names BrightPattern report versions use for the same value -> the name Pulse stores.
# Lets a supervisor update a report definition in BrightPattern without breaking sync.
COLUMN_ALIASES={'login_logout':{'Date':'date_dubai','Business Date':'date_dubai','Sessions':'session_count','Session Count':'session_count'},'aux':{},'surveys':{}}
REPORT_LABELS={'aux':'AUX','surveys':'Calls','login_logout':'Login / logout'}


def canonical_columns(raw,name):
    """Rename known alternative headers to the stored names (never overwrites an existing column)."""
    aliases=COLUMN_ALIASES.get(name) or {}
    text=csv_bytes(raw).decode('utf-8')
    rows=list(csv.reader(io.StringIO(text)))
    if not rows or not aliases:return text.encode('utf-8')
    header=rows[0];present=set(header)
    renamed=[aliases[h] if h in aliases and aliases[h] not in present else h for h in header]
    if renamed==header:return text.encode('utf-8')
    out=io.StringIO();w=csv.writer(out,lineterminator='\n');w.writerow(renamed);w.writerows(rows[1:])
    return out.getvalue().encode('utf-8')


def missing_columns(name,needed,fields):
    missing=sorted(set(needed)-set(fields))
    shown=', '.join(m[:60] for m in missing[:6])+(' …' if len(missing)>6 else '')
    return SourceError('BrightPattern '+REPORT_LABELS.get(name,name)+' report is missing column(s): '+shown+'. Update the report in BrightPattern or tell Pulse the new names; previous reports were kept')


CHAT={'Missed Duration','Missed Duration(Formatted)','Status','Started Date','Started Date(Local)','Closed Date','Missed Date','Agent','Department','Rating','Customer Phone Number','Channel Type','First Response Time (FR)','Missed Chat PickUp Interval','Agent PickUp FR Duration','Agent PickUp FR Duration(Formatted)','Customer Start FR Duration','Customer Start FR Duration(Formatted)'}


def phone(value, secret):
    token=phone_token(value,secret)
    return 'hmac:'+token if token else ''


def project_csv(raw, name, secret):
    reader=csv.DictReader(io.StringIO(canonical_columns(raw,name).decode('utf-8')))
    fields=[k for k in reader.fieldnames or [] if k in {'aux':AUX,'surveys':VOICE,'login_logout':LOGIN}[name]]
    required={'aux':{'Agent','Duration Sec','Activity Label','Entry Date','End Date','Session ID'},'surveys':{'callId','start_time','caller_phone_type','callee_phone_type','talk_time','queue_time','survey_csat','survey_fcr'},'login_logout':LOGIN}[name]
    if not required<=set(fields):raise missing_columns(name,required,fields)
    out=io.StringIO();writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
    for row in reader:
        if None in row:raise SourceError('Vendor CSV contains malformed rows')
        if name!='surveys' and roster_aliases('aux').get(row.get('Agent'),row.get('Agent')) not in roster_names():continue
        value={k:row[k] for k in fields}
        if name=='surveys':
            for k in ('from_phone','original_destination_phone'):
                if k in value:value[k]=phone(value[k],secret)
        if name=='aux':
            from shift_activity import REASONS,REASON_ALIASES
            detail=row.get('detail','').strip()
            if row.get('Activity Label') in ('Inbound Call','Outbound Call'):
                value['detail']=phone(detail,secret)
            else:
                reason=REASON_ALIASES.get(detail.casefold(),detail)
                value['detail']=reason if reason in REASONS else ''
        writer.writerow(value)
    return out.getvalue().encode()


def project_chat(raw, status, secret):
    with temporary_workspace(prefix='pulse-chat-') as folder:
        path=Path(folder)/'download.xlsx';path.write_bytes(raw)
        rows=read_export(path,status)
    values=[]
    for row in rows:
        value={k:v for k,v in row.items() if k in CHAT}
        if 'Customer Phone Number' in value:value['Customer Phone Number']=phone(value['Customer Phone Number'],secret)
        # Operational totals include all chats; other agents are anonymous outside this roster.
        if value.get('Agent') and roster_aliases('chat').get(value['Agent'],value['Agent']) not in roster_names():value['Agent']='Other agent'
        values.append(value)
    return json.dumps({'pulse_projection':1,'status':status,'rows':values},allow_nan=False).encode()


def split_chat_report(raw,status,start,through,secret):
    """Project first, then partition the complete export by Dubai outcome date."""
    from analytics import dates,stamp
    days=dates(start,through)
    if len(days)>31:raise ValueError('Twixor cloud batches support up to 31 days')
    try:
        projection=json.loads(project_chat(raw,status,secret))
        buckets={day:[] for day in days};field={'CLOSED':'Closed Date','MISSED':'Missed Date'}[status]
        for row in projection['rows']:
            # Start evidence is retained for carryovers and missed-pickup metrics.
            stamp(row['Started Date'])
            buckets[stamp(row[field]).date().isoformat()].append(row)
    except (ValueError,KeyError,TypeError,AttributeError):
        raise SourceError('Twixor returned invalid or out-of-range completion dates; previous reports were kept') from None
    return {day:json.dumps({'pulse_projection':1,'status':status,'rows':rows},allow_nan=False).encode() for day,rows in buckets.items()}


def split_bp_report(raw,name,start,through):
    """Partition a complete range CSV in memory; keep every leg of a call together."""
    from analytics import dates,stamp
    days=dates(start,through)
    if len(days)>31:raise ValueError('BrightPattern cloud batches support up to 31 days')
    reader=csv.DictReader(io.StringIO(canonical_columns(raw,name).decode('utf-8')))
    fields=reader.fieldnames or [];rows=list(reader)
    needed={'aux':{'Entry Date'},'surveys':{'callId','start_time'},'login_logout':{'date_dubai'}}[name]
    if not needed<=set(fields):raise missing_columns(name,needed,fields)
    if any(None in row for row in rows):raise SourceError('BrightPattern '+REPORT_LABELS.get(name,name)+' report has malformed rows; previous reports were kept')
    buckets={day:[] for day in days}
    try:
        if name=='surveys':
            calls={}
            for row in rows:
                if not row['callId']:raise ValueError()
                calls.setdefault(row['callId'],[]).append(row)
            for legs in calls.values():buckets[stamp(legs[-1]['start_time']).date().isoformat()].extend(legs)
        else:
            for row in rows:
                day=datetime.strptime(row['Entry Date'],'%d-%m-%y %H:%M').date().isoformat() if name=='aux' else datetime.strptime(row['date_dubai'],'%d-%m-%y').date().isoformat()
                buckets[day].append(row)
    except (ValueError,KeyError,TypeError,AttributeError):
        raise SourceError('BrightPattern returned an invalid or out-of-range business date; previous reports were kept') from None
    result={}
    for day,items in buckets.items():
        out=io.StringIO();writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader();writer.writerows(items);result[day]=out.getvalue().encode()
    return result


class Sources:
    def __init__(self,runtime):self.runtime=runtime

    def status(self):
        result={}
        for provider in CLIENTS:
            s=self.runtime.secret(provider)
            result[provider]={k:s.get(k) for k in ('state','message','last_success','verification')}
            result[provider].update(saved=bool(s.get('password') or s.get('session')),state=s.get('state','not_connected'),busy=False)
        return {'sources':result,'jobs':[],'schedule':{'enabled':False,'time':'08:00'},'mode':'cloud-manual'}

    def client(self,provider,body=None):
        if provider not in CLIENTS:raise ValueError('Choose a report provider')
        saved=self.runtime.secret(provider);client=CLIENTS[provider](saved.get('session'));body=body or {}
        if getattr(self,'cancel_check',None):client.cancel_event=CancelFlag(self.cancel_check)
        try:
            if body.get('action')=='login':
                saved['username']=body.get('username') or saved.get('username','')
                saved['password']=body.get('password') or saved.get('password','')
                if not saved['username'] or not saved['password']:raise ValueError('Enter the vendor username and password')
                client.login(saved['username'],saved['password'],**{k:body[k] for k in ('otp','captcha','replace_session') if k in body})
            else:
                try:client.check()
                except Challenge:
                    if not saved.get('password'):raise
                    client.login(saved['username'],saved['password'])
            saved.update(state='connected',message='Connected in the cloud. Ready for manual collection.',session=client.state(),last_success=datetime.now(DUBAI).isoformat())
            saved.pop('verification',None);self.runtime.secret(provider,saved)
            if provider=='brightpattern' and body.get('action')=='login':self.runtime.secret('brightpattern-live',None)
            return client
        except Challenge as e:
            saved.update(state='needs_sign_in',message=str(e),session=client.state(),verification={'challenge':e.kind,**e.data})
            self.runtime.secret(provider,saved)
            raise
        except SourceError as e:
            saved.update(state='unavailable',message=str(e),session=client.state())
            self.runtime.secret(provider,saved)
            raise

    def brightpattern_live(self,fresh=False):
        client=self.client('brightpattern');saved=self.runtime.secret('brightpattern')
        cached={} if fresh else self.runtime.secret('brightpattern-live')
        now=datetime.now(DUBAI).timestamp()
        if not (isinstance(cached.get('token'),str) and 0<=now-cached.get('created',0)<3600):
            if not saved.get('username') or not saved.get('password'):
                raise Challenge('queue_session','Reconnect BrightPattern with its saved login to initialize live supervision')
            token=client.queue_login(saved['username'],saved['password'])
            cached={'token':token,'created':now};self.runtime.secret('brightpattern-live',cached)
        client.live_token=cached['token']
        return client

    def bp(self,client,day,name,timeout=65,through=None):
        from bp_reports import payload
        job_key='bp-report:'+day+(':'+through if through and through!=day else '')+':'+name
        pending=self.runtime.secret(job_key)
        if pending and int(datetime.now(DUBAI).timestamp())-pending.get('created',0)>21600:pending={}
        def persist(ident):self.runtime.secret(job_key,{'id':ident,'created':int(datetime.now(DUBAI).timestamp())})
        try:
            raw=client.run(payload(client,day,name,through=through),timeout=timeout,job=pending.get('id'),on_job=persist)
        except ReportExecutionError:
            # A terminal vendor failure cannot be resumed; keep reports, discard
            # only the failed job pointer so a deliberate retry creates a new job.
            self.runtime.secret(job_key,None)
            raise
        self.runtime.secret(job_key,None)
        self.runtime.secret('brightpattern',{**self.runtime.secret('brightpattern'),'session':client.state()})
        return raw

    def collect(self,root,persist,provider,day,body=None):
        from supervisor import valid_day
        valid_day(day);body=body or {}
        report=body.get('report')
        if report is not None and (provider!='brightpattern' or report not in ('aux','surveys','login_logout')):
            raise ValueError('Choose AUX, calls or login/logout for BrightPattern')
        through=body.get('to') or day
        valid_day(through)
        from analytics import dates
        period=dates(day,through)
        if through!=day and provider not in ('brightpattern','twixor'):raise ValueError('Choose a single month for roster collection')
        if provider in ('brightpattern','twixor') and len(period)>31:raise ValueError(CLIENTS[provider].__name__+' cloud batches support up to 31 days')
        client=self.client(provider,body)
        if provider=='frappe':
            import frappe_quality
            from rosters import scope as roster_scope,aliases as roster_alias_map,names as all_names
            start,end=frappe_quality.month_span(day)
            rows=client.audits(start,end)
            with roster_scope(root,'all',start,end):
                audits,unmatched,close=frappe_quality.project(rows,roster_alias_map(),all_names())
            path=root/'quality'/'call-audits.json'
            previous=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            write(path,frappe_quality.merge(previous,audits,start,end))
            notes=[]
            if close:notes.append('Matched by closest spelling: '+', '.join(k+' → '+v for k,v in sorted(close.items())))
            if unmatched:notes.append('Not in the agent list (skipped): '+', '.join(unmatched[:10]))
            return {'saved':True,'state':'done','from':start,'to':end,'audits':len(audits),'warnings':notes,
                'message':str(len(audits))+' quality audit(s) saved for '+start[:7]+'.'+(' '+' '.join(notes) if notes else '')}
        if provider=='greythr':
            # Match GreytHR against the live registry (everyone active at any point this month),
            # never the built-in seed list: people added in Accounts must be found too.
            import calendar
            from rosters import scope as roster_scope,current as roster_current
            last=day[:8]+str(calendar.monthrange(int(day[:4]),int(day[5:7]))[1]).zfill(2)
            def month_roster():
                if roster_current() is not None and roster_current().get('root')==Path(root) and roster_current().get('group')=='all':
                    return client.collect_month(day)
                with roster_scope(root,'all',day[:8]+'01',last):return client.collect_month(day)
            try:value=month_roster()
            except SourceError as error:
                # A successful legends GET is not proof that the roster POST is
                # permitted. Show the actual collection failure in Connections.
                saved=self.runtime.secret(provider)
                saved.update(state='needs_sign_in' if isinstance(error,Challenge) else 'unavailable',message=str(error),session=client.state())
                if isinstance(error,Challenge):saved['verification']={'challenge':error.kind,**error.data}
                self.runtime.secret(provider,saved)
                raise
            # Roster contains only seven employees. Remove source employee identifiers.
            from cloud_api import safe_result
            value=safe_result('roster',value)
            write(root/'schedules'/(day[:7]+'.json'),value)
            imported=self.runtime.db.cache('roster-export-status')
            if imported:self.runtime.db.put('roster-export-status',{**imported['data'],'expires':0})
            record_coverage(root,day,['hr'])
            return {'saved':True,'state':'done','message':'Fresh qualifier and outbound roster collected in the cloud'}
        secret=key(root);folder=root/'source-reports'/day;folder.mkdir(parents=True,exist_ok=True)
        if provider=='twixor':
            parts={}
            for state,name in ((3,'closed'),(4,'missed')):
                parts[name]=split_chat_report(client.download(day,state,through=through),name.upper(),day,through,secret)
            # Validate both exports and every daily summary before replacing snapshots.
            pending=[]
            try:
                for business_day in period:
                    target=root/'source-reports'/business_day
                    closed=json.loads(parts['closed'][business_day])['rows'];missed=json.loads(parts['missed'][business_day])['rows']
                    summary=summarize(closed,missed,business_day,complete_day_bounds=True)
                    summary['collection']={'from':day,'to':through,'mode':'bulk-range-export'}
                    pending.extend([(target/('twixor-'+name+'.xlsx'),parts[name][business_day]) for name in ('closed','missed')])
                    pending.append((target/'twixor-summary.json',json.dumps(summary,allow_nan=False).encode()))
            except (ValueError,KeyError,TypeError):
                raise SourceError('Twixor range validation failed; previous reports were kept') from None
            batch=getattr(persist,'batch',None)
            if batch:batch(pending)
            else:
                for path,raw in pending:persist(path,raw)
            for path,raw in pending:
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
            for business_day in period:record_coverage(root,business_day,['chat'])
            result={'saved':True,'state':'done','from':day,'to':through,'days':len(period),
                'message':'Closed and missed range exports saved across '+str(len(period))+' Dubai day(s)'}
        else:
            complete=[];failures={};pending_report=None
            for name in ((report,) if report else ('aux','surveys','login_logout')):
                try:
                    source=self.bp(client,day,name,through=through)
                    parts=split_bp_report(source,name,day,through)
                    # Validate and project every day before replacing any snapshot.
                    from rosters import scope
                    prepared=[]
                    for business_day,part in parts.items():
                        with scope(root,'all',business_day):
                            seen=None;unmatched=None
                            if name!='surveys':
                                source_names={r.get('Agent','') for r in csv.DictReader(io.StringIO(part.decode('utf-8'))) if r.get('Agent')}
                                mapping=roster_aliases('aux');seen={mapping.get(n) for n in source_names if mapping.get(n)}
                                unmatched={n for n in source_names if not mapping.get(n) and len(n)<=100 and not any(ord(c)<32 for c in n)}
                            prepared.append((business_day,project_csv(part,name,secret),seen,unmatched))
                    for business_day,raw,seen,unmatched in prepared:
                        target=root/'source-reports'/business_day;target.mkdir(parents=True,exist_ok=True)
                        path=target/('brightpattern-'+name+'.csv');persist(path,raw);path.write_bytes(raw)
                        with scope(root,'all',business_day):record_coverage(root,business_day,[{'aux':'aux','surveys':'voice','login_logout':'login_logout'}[name]],seen,unmatched)
                    complete.append(name)
                except SourceError as e:
                    failures[name]=str(e)
                    if 'job is saved and will be resumed' in str(e):pending_report=name;break
            result={'saved':bool(complete),'state':'pending' if pending_report else 'partial' if failures else 'done',
                'completed_reports':complete,'pending_report':pending_report,'failures':failures,'from':day,'to':through,'days':len(period),
                'message':('Collected '+', '.join(complete)+'. ' if complete else '')+
                    ('BrightPattern is preparing '+pending_report+'. Resume will continue its saved job.' if pending_report else
                     'Unavailable: '+ '; '.join(name+': '+message for name,message in failures.items()) if failures else
                     'Selected BrightPattern report saved.' if report else 'Voice, AUX and login reports collected in the cloud')}
        self.runtime.secret(provider,{**self.runtime.secret(provider),'session':client.state(),'message':result['message'],'last_success':datetime.now(DUBAI).isoformat()})
        return result

    def action(self,root,persist,body):
        provider=body.get('provider');action=body.get('action')
        if provider not in CLIENTS:raise ValueError('Choose a report provider')
        if provider=='greythr' and action=='import_roster':
            from roster_import import parse
            from fair_play import configure
            day=datetime.now(DUBAI).date().isoformat()
            if body.get('verified_today') is not True or body.get('date')!=day:raise ValueError('Confirm this roster was exported and checked today in Dubai')
            encoded=body.get('file_base64','')
            if not isinstance(encoded,str) or len(encoded)>1_400_000:raise ValueError('Choose a roster export under 1 MB')
            try:raw=base64.b64decode(encoded,validate=True)
            except ValueError:raise ValueError('The roster upload was incomplete; select the file again') from None
            # Only the read-only legends endpoint is used. A rejected roster POST
            # is never retried or bypassed; its data comes from the native export.
            saved=self.runtime.secret('greythr');client=CLIENTS['greythr'](saved.get('session'))
            legends=client.api('/v3/api/attendance/shift-roster/legends')
            from rosters import active_members
            from fair_play import AGENTS as fair_agents
            required=[r['name'] for r in active_members(root,'qualifiers',day) if r['name'] in fair_agents]
            value=parse(raw,day,legends,body.get('_actor','supervisor'),required=required);del raw
            path=root/'schedules'/(day[:7]+'.json')
            if path.exists():
                previous=json.loads(path.read_text(encoding='utf-8'));found=set(value['agents_found'])
                value['days'] += [{**r,'source_collected_at':previous.get('collected_at')} for r in previous.get('days',[]) if r.get('name') not in found]
            write(path,value);configure(root,{'roster_source':'supervisor-export'})
            stamp=datetime.fromisoformat(value['collected_at'])
            self.runtime.db.put('roster-export-status',{'selected':True,'verified_on':day,'expires':stamp.timestamp()+7200})
            record_coverage(root,day,['hr'])
            warnings=[str(value['unresolved_other_days'])+' roster day(s) outside today have codes absent from current shift definitions. Their hours stay unresolved.'] if value['unresolved_other_days'] else []
            return {'saved':True,'state':'done','warnings':warnings,'message':'Verified roster export saved. Manual Fair Play can use it for two hours today; HR connection settings and allocation protections are unchanged.'}
        if action=='forget':
            self.runtime.secret(provider,None)
            if provider=='brightpattern':self.runtime.secret('brightpattern-live',None)
            return {'saved':True,'message':'Cloud credentials removed; saved reports kept'}
        if action=='login' or action=='check':
            self.client(provider,body);return {'saved':True,'message':'Connected. Use Collect to refresh the selected date.'}
        if action=='collect':return self.collect(root,persist,provider,body.get('date',''),body)
        raise ValueError('Choose Connect, Check, Forget or Collect')

    def call_number(self,root,day,ident):
        from shift_activity import day_view,call_number
        event=next((r for r in day_view(root,day)['events'] if r['id']==ident and r['activity'] in ('Inbound Call','Outbound Call')),None)
        if not event:raise ValueError('Select a currently visible call activity')
        client=self.client('brightpattern')
        # Raw report exists only in this short-lived lookup workspace and is deleted on return.
        with temporary_workspace(prefix='pulse-number-') as folder:
            target=Path(folder);path=target/'source-reports'/day/'brightpattern-aux.csv';path.parent.mkdir(parents=True)
            path.write_bytes(csv_bytes(self.bp(client,day,'aux')))
            return call_number(target,day,ident)
