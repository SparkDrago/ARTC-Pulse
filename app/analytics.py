"""Range reporting from native exports. No customer identifiers leave this module."""
from collections import Counter,defaultdict
from bisect import bisect_right
from datetime import datetime,timedelta,time
from pathlib import Path
import json,statistics
from native_reports import read_csv,number,AGENTS,ALIASES,LOGINS
from source_clients import DUBAI,day_bounds
from twixor_report import read_export,seconds,missed_pickups
from rosters import reporting


def dates(start,end):
    a,_=day_bounds(start);b,_=day_bounds(end)
    if b<a or (b-a).days>365:raise ValueError('Choose an ordered range of up to 366 days')
    return [(a+timedelta(days=i)).date().isoformat() for i in range((b-a).days+1)]

def stamp(value):
    value=value.strip()
    if value.endswith(' GST'):return datetime.strptime(value[:-4],'%m/%d/%y %I:%M:%S %p').replace(tzinfo=DUBAI)
    d=datetime.fromisoformat(value.replace('Z','+00:00'))
    return d.replace(tzinfo=DUBAI) if d.tzinfo is None else d.astimezone(DUBAI)

def avg(xs):return statistics.mean(xs) if xs else None

def pct(n,d):return n/d*100 if d else None

def brand(value):
    s=value.lower()
    if 'suzuki' in s:return 'Suzuki'
    if any(x in s for x in ['citroen','citoren','citroÃ«n']):return 'Citroen'
    return 'Other / unknown'

def call_records(rows):
    groups={}
    for r in rows:
        if not r.get('callId'):raise ValueError('A voice row has no call ID; totals cannot be deduplicated')
        groups.setdefault(r['callId'],[]).append(r)
    records=[]
    for ident,legs in groups.items():
        first,last=legs[0],legs[-1]
        pair=(first['caller_phone_type'],first['callee_phone_type'])
        kind={('EXTERNAL','INTERNAL'):'Inbound',('INTERNAL','EXTERNAL'):'Outbound',('INTERNAL','INTERNAL'):'Internal'}.get(pair,'Other')
        talked=any((number(r.get('talk_time')) or 0)>0 for r in legs)
        callback=last.get('disposition')=='SELF_SERVICE' and not talked
        abandoned=not talked and last.get('disposition') in ('ABANDONED_QUEUE','ABANDONED_RINGING','CALLER_TERMINATED')
        dt=stamp(last['start_time']);b=brand(last.get('Brand',''))
        working=time(8)<=dt.time()<=time(18)
        offered=kind=='Inbound' and last.get('disposition') not in ('','ABANDONED','SYSTEM_DISCONNECTED') and working and b in ('Suzuki','Citroen')
        csat=next((number(r.get('survey_csat')) for r in reversed(legs) if number(r.get('survey_csat')) is not None),None)
        fcr=next((FCR_VALUES[v] for r in reversed(legs) if (v:=str(r.get('survey_fcr','')).strip().lower()) in FCR_VALUES),None)
        records.append({'id':ident,'date':dt.date().isoformat(),'dt':dt,'hour':dt.hour,'kind':kind,'answered':int(talked and not callback),'callback':int(callback),'abandoned':int(abandoned),'offered':offered,'brand':b,'within_hours':working,'queue':number(last.get('queue_time')),'in_sla':kind=='Inbound' and number(last.get('queue_time')) is not None and number(last.get('queue_time'))<30,'handle':sum((number(r.get('talk_time')) or 0)+(number(r.get('hold_time')) or 0)+(number(r.get('acw_time')) or 0) for r in legs),'csat':csat if csat is not None and 1<=csat<=5 else None,'fcr':fcr,'disposition':last.get('disposition') or '(blank)','service':last.get('service_name') or '(unknown)','phone':last.get('from_phone',''),'destination':last.get('original_destination_phone',''),'agents':sorted({roster_logins(dt.date().isoformat())[r.get('callee_login_id','').lower()] for r in legs if r.get('callee_login_id','').lower() in roster_logins(dt.date().isoformat())})})
        records[-1]['fcr_raw']=next((str(r.get('survey_fcr','')).strip()[:12] for r in reversed(legs) if str(r.get('survey_fcr','')).strip()),'')
        records[-1]['agent_disposition']=last.get('agent_disposition_name','').strip() or '(unrecorded)'
        records[-1]['first_dt']=stamp(first['start_time'])
    apply_recovery(records)
    return records

def apply_recovery(records,evidence=None,covered_days=None,observed_until=None):
    """A later inbound attempt resolves an abandoned call's 24-hour window.

    Evidence can include dates outside the displayed period. Missing next-day
    exports or an unfinished window must not become a failed recovery.
    """
    incoming=defaultdict(list)
    for r in records if evidence is None else evidence:
        if r['kind']=='Inbound':
            for phone in {r['phone'],r['destination']}:
                if phone:incoming[phone].append(r['dt'])
    for times in incoming.values():times.sort()
    for r in records:
        r['recovered']=False;r['recovery_state']=None
        if r['kind']!='Inbound' or not r['abandoned']:continue
        deadline=r['dt']+timedelta(hours=24)
        times=incoming.get(r['phone'],[]);i=bisect_right(times,r['dt'])
        r['recovered']=i<len(times) and times[i]<=deadline
        window_days={r['date'],deadline.date().isoformat()}
        complete=(covered_days is None or window_days<=covered_days) and (observed_until is None or deadline<=observed_until)
        r['recovery_state']='recovered' if r['recovered'] else 'not_recovered' if complete else 'pending'

def disposition_counts(records):
    # Excel CallType is populated only on the final row for a call ID.
    counts=Counter();labels={}
    for r in records:
        if r['kind']!='Inbound':continue
        label=r['agent_disposition'];key=label.casefold()
        labels.setdefault(key,label);counts[key]+=1
    # COUNTIFS ignores case, but underscores and other spelling differences
    # still refer to distinct outcomes.
    return {labels[k]:n for k,n in counts.items()}

FCR_VALUES={'true':True,'1':True,'yes':True,'y':True,'false':False,'0':False,'no':False,'n':False}


def voice_summary(records):
    offered=[r for r in records if r['offered']];answered=[r for r in offered if r['answered']]
    abandoned=[r for r in offered if r['abandoned']];out=[r for r in records if r['kind']=='Outbound'];internal=[r for r in records if r['kind']=='Internal']
    csats=[r['csat'] for r in offered if r['csat'] is not None];fcrs=[r['fcr'] for r in offered if r['fcr'] is not None]
    n=len(offered);suz=sum(r['brand']=='Suzuki' for r in offered);cit=sum(r['brand']=='Citroen' for r in offered)
    recovered=sum(r['recovered'] for r in abandoned)
    pending=sum(r.get('recovery_state')=='pending' for r in abandoned)
    resolved=len(abandoned)-pending
    return {'offered':n,'answered':len(answered),'suzuki':suz,'citroen':cit,'callbacks':sum(r['callback'] for r in offered),'abandoned':len(abandoned),'suzuki_abandoned':sum(r['brand']=='Suzuki' for r in abandoned),'citroen_abandoned':sum(r['brand']=='Citroen' for r in abandoned),'answered_in_sla':sum(r['in_sla'] for r in answered),'fcr':pct(sum(fcrs),len(fcrs)),'fcr_responses':len(fcrs),'fcr_true':sum(fcrs),'fcr_raw_values':dict(Counter(repr(r.get('fcr_raw','')) for r in offered if r.get('fcr_raw')).most_common(6)),'csat':avg(csats),'csat_responses':len(csats),'sla_pct':pct(sum(r['in_sla'] for r in offered),n),'answered_rate':pct(len(answered),n),'abandoned_pct':pct(len(abandoned),n),'suzuki_pct':pct(suz,n),'citroen_pct':pct(cit,n),'aqwt':avg([r['queue'] for r in offered if r['queue'] is not None]),'aht':avg([r['handle'] for r in answered]),'aht_minutes':avg([r['handle']/60 for r in answered]),'outbound':len(out),'outbound_answered':sum(r['answered'] for r in out),'internal':len(internal),'internal_answered':sum(r['answered'] for r in internal),'transactions':len(records),'recovered':recovered,'not_recovered':resolved-recovered,'recovery_pending':pending,'recovery_resolved':resolved,'recovery_pct':pct(recovered,resolved)}

def chat_summary(closed,missed,missed_count=None):
    def score(r):return number(str(r.get('Rating','')).split(' ')[0])
    ratings=[score(r) for r in closed if score(r) is not None and 1<=score(r)<=5]
    response=[v for r in closed if (v:=seconds(r,'Customer Start FR Duration')) is not None]
    return {'total':None,'suzuki':sum(brand(r.get('Department',''))=='Suzuki' for r in closed),'citroen':sum(brand(r.get('Department',''))=='Citroen' for r in closed),'closed':len(closed),'csat':avg(ratings),'csat_responses':len(ratings),'missed':sum(missed_pickups(closed,None,missed).values()) if missed_count is None else missed_count,'missed_basis':'Chat start date · missed then picked up, or never picked up · 08:00–18:00 Dubai','sla_pct':pct(sum(v<=180 for v in response),len(response)),'sla_samples':len(response),'sla_eligible_closed':len(closed),'sla_seconds':180}

@reporting
def report(root,start,end,selected_days=None):
    period=dates(start,end)
    days=period
    if selected_days is not None:
        days=sorted(set(selected_days))
        if not days or any(d not in period for d in days):raise ValueError('Focused dates must belong to the selected period')
    root=Path(root);allcalls=[];closed=[];podium_closed=[];missed=[];daily=[];coverage=[];agents={n:{'name':n,'calls':0,'answered_calls':0,'chats':0,'recorded_seconds':0,'planned_minutes':0,'schedule_days':0,'planned_unknown_days':0,'leave_days':0,'off_days':0,'adherence_pct':None,'adherence_days':0,'adherence_minutes':0,'adherence_planned_minutes':0,'late_days':0} for n in roster_names()}
    voice_days=chat_days=aux_days=0
    calls_by_day={};voice_coverage=set();closed_by_day={}
    for day in days:
        folder=root/'source-reports'/day;calls=folder/'brightpattern-surveys.csv';cr=[];c=[];m=[]
        if calls.exists():
            cr=call_records(read_csv(calls,{'callId','start_time','caller_phone_type','callee_phone_type','talk_time','queue_time'}))
            aux_path=folder/'brightpattern-aux.csv'
            if aux_path.exists():
                from crm_actions import attribute_outbound
                attribute_outbound(cr,read_csv(aux_path,{'Agent','Activity Label','Entry Date','detail'}),roster_names(day),roster_aliases('aux',day))
            if reporting_group()=='outbound':cr=[r for r in cr if r['kind']=='Outbound' and len(r['agents'])==1 and r['agents'][0] in roster_names(day)]
            if any(r['date']!=day for r in cr):raise ValueError('Voice export date does not match its collection folder')
            allcalls+=cr;voice_days+=1;calls_by_day[day]=cr;voice_coverage.add(day)
            for r in cr:
                for n in r['agents']:
                    if n in agents:agents[n]['calls']+=1;agents[n]['answered_calls']+=r['answered']
        chat_ok=all((folder/f'twixor-{n}.xlsx').exists() for n in ('closed','missed'))
        closed_ok=(folder/'twixor-closed.xlsx').exists()
        if closed_ok:
            c=read_export(folder/'twixor-closed.xlsx','CLOSED')
            if any(stamp(r['Closed Date']).date().isoformat()!=day for r in c):raise ValueError('Chat completion date does not match its collection folder')
            podium_closed+=c;closed_by_day[day]=c
        if chat_ok:
            m=read_export(folder/'twixor-missed.xlsx','MISSED')
            if any(stamp(r['Closed Date']).date().isoformat()!=day for r in c) or any(stamp(r['Missed Date']).date().isoformat()!=day for r in m):raise ValueError('Chat completion date does not match its collection folder')
            closed+=c;missed+=m;chat_days+=1
            closed_by_day[day]=c
            for r in c:
                n=roster_aliases().get(r.get('Agent'),r.get('Agent'))
                if n in agents:agents[n]['chats']+=1
        aux=folder/'brightpattern-aux.csv'
        if aux.exists():
            aux_days+=1
            for r in read_csv(aux,{'Agent','Duration Sec'}):
                n=roster_aliases().get(r['Agent'],r['Agent'])
                if n in agents:agents[n]['recorded_seconds']+=number(r['Duration Sec']) or 0
        daily.append({'date':day,'voice':voice_summary(cr) if calls.exists() else None,'chat':chat_summary(c,m) if chat_ok else None})
        coverage.append({'date':day,'voice':calls.exists(),'chat':chat_ok,'chat_closed':closed_ok,'aux':aux.exists(),'login_logout':(folder/'brightpattern-login_logout.csv').exists()})
        marker=folder/'brightpattern-collection.json'
        if marker.exists():coverage[-1]['report_errors']=json.loads(marker.read_text(encoding='utf-8')).get('failures',{})
    # A focused day can recover on an unselected day or after the report end.
    # Read that evidence without including it in period totals or agent counts.
    evidence=list(allcalls)
    next_days={(datetime.fromisoformat(d)+timedelta(days=1)).date().isoformat() for d in days}
    for day in sorted(next_days-set(days)):
        path=root/'source-reports'/day/'brightpattern-surveys.csv'
        if not path.exists():continue
        extra=call_records(read_csv(path,{'callId','start_time','caller_phone_type','callee_phone_type','talk_time','queue_time'}))
        if any(r['date']!=day for r in extra):raise ValueError('Recovery evidence date does not match its collection folder')
        evidence+=extra;voice_coverage.add(day)
    apply_recovery(allcalls,evidence,voice_coverage,datetime.now(DUBAI))
    for row in daily:
        if row['date'] in calls_by_day:row['voice']=voice_summary(calls_by_day[row['date']])
    # The formula's Date is chat start, while exports are collected by closure.
    # A focused day may therefore need evidence from a later collected export.
    # Only missed counts use these additional rows; closed/SLA/CSAT retain the
    # selected closure-date cohort.
    missed_counts=Counter()
    for path in sorted((root/'source-reports').glob('*/twixor-closed.xlsx')):
        day=path.parent.name
        if day<days[0]:continue
        rows=closed_by_day.get(day)
        if rows is None:rows=read_export(path,'CLOSED')
        if any(stamp(r['Closed Date']).date().isoformat()!=day for r in rows):raise ValueError('Chat evidence closure date does not match its collection folder')
        missed_counts.update(missed_pickups(rows,set(closed_by_day)))
    # Chats that ended MISSED (never picked up) count too, by chat start date.
    for path in sorted((root/'source-reports').glob('*/twixor-missed.xlsx')):
        if path.parent.name<days[0]:continue
        missed_counts.update(missed_pickups([],set(closed_by_day),read_export(path,'MISSED')))
    for row in daily:
        if row['chat'] is not None:row['chat']['missed']=missed_counts[row['date']]
    schedule=[];schedule_meta=[]
    for month in sorted({d[:7] for d in days}):
        p=root/'schedules'/(month+'.json')
        if p.exists():
            s=json.loads(p.read_text(encoding='utf-8'));schedule_meta.append({k:v for k,v in s.items() if k!='days'})
            schedule += [r for r in s['days'] if r['date'] in days]
    from presence import verified_intervals,apply as apply_presence
    from supervisor import effective_rows
    schedule=[r for d in days for r in effective_rows(root,d,[r for r in schedule if r['date']==d])]
    attendance={d:verified_intervals(root/'source-reports'/d,d)[0] for d in days}
    schedule=[apply_presence(s,attendance[s['date']]) for s in schedule]
    for s in schedule:
        a=agents[s['name']];a['schedule_days']+=1;a['planned_minutes']+=s['planned_minutes'] or 0;a['planned_unknown_days']+=s['planned_minutes'] is None;a['leave_days']+=bool(s['leave_recorded'] and not s.get('assignment'));a['off_days']+=s['day_type'] in ('OffDay','RestDay','Holiday')
        if s.get('adherence_pct') is not None:
            a['adherence_days']+=1;a['adherence_minutes']+=s['adherence_minutes'];a['adherence_planned_minutes']+=s['planned_minutes'];a['late_days']+=bool(s.get('late_minutes'))
    for a in agents.values():a['adherence_pct']=pct(a['adherence_minutes'],a['adherence_planned_minutes'])
    hourly=[{'hour':h,**voice_summary([r for r in allcalls if r['hour']==h])} for h in range(24)]
    from crm_actions import correlate
    linked=correlate(root,allcalls,days) if reporting_group()!='outbound' else {'state':'not_applicable','agents':[],'message':'Outbound reporting has no Zoho correlation.'}
    from podium import build as build_podium
    league=build_podium(root,days,allcalls,podium_closed,schedule,attendance,coverage)
    from rosters import source_supported
    pending=[d for d in days if not next((r['voice'] and r['aux'] for r in coverage if r['date']==d),False) or not all(source_supported(root,d,n,'aux') for n in roster_names(d))] if reporting_group()=='outbound' else []
    return {'outbound_attribution':{'complete':not pending,'pending_days':pending},'podium':league,'qualification_calls':linked,'from':start,'to':end,'selected_days':days,'period_days':period,'timezone':'Asia/Dubai','days':daily,'voice':voice_summary(allcalls) if voice_days else None,'chat':chat_summary(closed,missed,sum(missed_counts.values())) if chat_days else None,'hourly':hourly,'types':dict(Counter(r['kind'] for r in allcalls)),'dispositions':disposition_counts(allcalls),'ivr':dict(Counter(r['service'] for r in allcalls if r['offered']).most_common(5)),'agents':list(agents.values()),'schedules':schedule,'schedule_metadata':schedule_meta,'coverage':coverage,'voice_days':voice_days,'chat_days':chat_days,'aux_days':aux_days,'unattributed_calls':sum(not r['agents'] for r in allcalls),'requested_days':len(days),'live':{'state':'not_connected','message':'Historical reports are not a live feed. WebSocket authentication/subscription is being verified.'},'definitions':[
        'Customer dispositions count final agent_disposition_name once per inbound call ID, across all inbound hours/brands, matching your COUNTIFS rule. Blank outcomes are shown as unrecorded; source spellings remain distinct.',
        'Call IDs are counted once. Direction uses the first leg; date, brand and disposition use the last leg, following your formulas.',
        'Offered = inbound, Suzuki/Citroen, 08:00-18:00 inclusive, excluding blank, ABANDONED and SYSTEM_DISCONNECTED dispositions (reference deck).',
        'Answered requires any leg with talk > 0. Callback = final SELF_SERVICE disposition with no talk. Abandoned = no talk and final ABANDONED_QUEUE/ABANDONED_RINGING/CALLER_TERMINATED.',
        'Voice SLA follows your InSLA formula: queue < 30s / offered inbound calls. Answered within SLA is also shown separately. AQWT = offered queue average; AHT = average summed talk+hold+ACW per answered offered call, displayed in minutes (source seconds / 60).',
        '24-hour recovery = an abandoned inbound call followed by a later inbound attempt within 24 hours, including across midnight, whose originating number or original destination matches the abandoned caller. An answer is not required by your rule. Next-day evidence is checked even outside the selected period; those calls do not enter period totals. Unresolved windows with missing reports or time still remaining are awaiting evidence and excluded from recovery %. Recovery % = recovered / resolved abandoned calls.',
        'CSAT is the mean of valid 1-5 ratings; FCR = true answers / all valid true-false (or yes-no, 1-0) answers, among offered calls. Sample counts are shown; blanks are excluded.',
        'Chat SLA = customer-start first response <= 180s among closed chats with response evidence. Closed counts use closure date. Suzuki/Citroen counts describe closed chats.',
        'Missed chats = chats that waited in a missed state before pickup (Missed Chat PickUp Interval / Missed Duration > 0) plus chats that ended MISSED and were never picked up, with start time 08:00–18:00 Dubai inclusive, grouped by chat start date. Later exports are checked when focusing earlier dates, so counts can increase as later closures are collected.',
        'Chat total offered remains unavailable: closed and missed exports do not establish the full offered cohort, open chats or cross-state overlap.',
        'Missing dates are unavailable, not zero. Agent metrics only include the seven qualifiers; voice/channel operational totals cover the source service population.',
        'Calls without a qualifier login are counted in channel totals but cannot be attributed to these agents. Recorded hours use collected AUX dates; scheduled hours use roster dates and omit unresolved leave adjustments.',
        'Login adherence = logged-in overlap / scheduled minutes on verified dates. AUX Ready/Not Ready session intervals must reconcile with Login/Logout session count, duration and boundaries. Timestamps have minute precision. Not Ready is included in presence, so this measures login coverage, not productive-state adherence. Missing intervals and unresolved leave adjustments are excluded.'
    ]}
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
from rosters import group as reporting_group
