"""Idempotent closed-day career awards. Report reads never grant XP."""
import copy
import hashlib
import json
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime,date
from pathlib import Path
from source_clients import DUBAI
from state_io import write
import rosters

VERSION='career-v1'
XP_PER_LEVEL=1000
# Recognition is a view of the existing ledger, never another source of XP.
CHAPTERS={
    'outbound':[
        (1,'Dialtone Rookie','phone'),(10,'Icebreaker','outbound'),
        (20,'Rapport Builder','handshake'),(30,'Follow-up Pathfinder','route'),
        (40,'Conversation Catalyst','beacon'),(50,'Connection Captain','flag'),
        (60,'Outreach Trailblazer','compass'),(70,'Relationship Weaver','network'),
        (80,'Outreach Headliner','sun'),(90,'Outbound Luminary','gem'),(100,'ARTC Connection Legend','crown')],
    'qualifiers':[
        (1,'First Hello','headset'),(10,'Queue Scout','inbound'),
        (20,'Active Listener','chat'),(30,'Needs Navigator','compass'),
        (40,'Solution Seeker','layers'),(50,'Customer Champion','heart'),
        (60,'Resolution Guide','route'),(70,'Service Anchor','anchor'),
        (80,'Experience Architect','globe'),(90,'Inbound Luminary','gem'),(100,'Voice of ARTC','crown')],
}
_capture=ContextVar('pulse_career_capture',default=None)
LOCK=threading.RLock()

def affected_days(root,body):
    """Recurring break edits also replace awards for cached matching weekdays."""
    from analytics import dates
    days=set(dates(body['date'],body.get('to',body['date'])))
    if body.get('scope')=='weekday' and body.get('action') in ('breaks','clear_breaks'):
        weekday=date.fromisoformat(body['date']).weekday()
        for path in (Path(root)/'schedules').glob('????-??.json'):
            days.update(r['date'] for r in json.loads(path.read_text(encoding='utf-8'))['days'] if date.fromisoformat(r['date']).weekday()==weekday)
    return sorted(days)

def read(root):
    path=Path(root)/'podium/career.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'version':VERSION,'days':{},'history':[]}

@contextmanager
def capture():
    value={};token=_capture.set(value)
    try:yield value
    finally:_capture.reset(token)

def award(day,evidence,today):
    covered=evidence.get('ref_covered',0) or 0
    adjusted=evidence.get('ref_adjusted',0) or 0
    planned=evidence.get('planned',0) or 0
    completed=(evidence.get('calls',0) or 0)+(evidence.get('chats',0) or 0)
    eligible=day<today and planned>0 and evidence.get('verified')==planned and not evidence.get('unknown') and covered>=240 and completed>=5
    xp=round(min(480,max(0,adjusted))/60*40+min(100,completed)*2) if eligible else 0
    return {'date':day,'xp':xp,'state':'settled' if eligible else 'pending',
        'hours':round(covered/60,3),'completed':completed,
        'digest':hashlib.sha256(json.dumps([VERSION,evidence],sort_keys=True).encode()).hexdigest()}

def reconcile(root,days):
    """Caller must hold the existing cloud mutation lease / local operation lock."""
    with LOCK:return _reconcile(root,days)

def _reconcile(root,days):
    from analytics import report
    if len(set(days))>31:raise ValueError('Sync career history in batches of up to 31 days')
    now=datetime.now(DUBAI).date().isoformat();ledger=read(root);changed=0
    for day in sorted(set(days)):
        if day>=now:continue
        for group in rosters.GROUPS:
            with rosters.scope(root,group,day,day),capture() as bucket:
                report(root,day,day)
                for member in rosters.rows(day):
                    evidence=bucket.get((day,member['name']),{})
                    item={**award(day,evidence,now),'person':member['id'],'group':group}
                    key=member['id']+':'+day;old=ledger['days'].get(key)
                    if old!=item:
                        ledger['days'][key]=item;changed+=1
                        ledger['history'].append({'at':datetime.now(DUBAI).isoformat(),'key':key,'old_xp':old.get('xp',0) if old else 0,'new_xp':item['xp']})
    if changed:write(Path(root)/'podium/career.json',ledger)
    return {'saved':True,'reconciled_days':len(set(days)),'changed_awards':changed,'message':'Career history reconciled once per person and closed source day. Repeated syncs do not grant duplicate XP.'}

def view(root,person,ledger=None,group='qualifiers'):
    ledger=read(root) if ledger is None else ledger
    entries=[r for r in ledger['days'].values() if r['person']==person and r['state']=='settled']
    xp=sum(r['xp'] for r in entries);level=min(100,1+xp//XP_PER_LEVEL)
    chapters=journey(group);chapter=next(r for r in reversed(chapters) if level>=r['level'])
    return {'xp':xp,'level':level,'title':chapter['name'],'chapter':chapter,'chapters':chapters,'group':group,
        'next_xp':None if level==100 else level*XP_PER_LEVEL,
        'level_start_xp':(level-1)*XP_PER_LEVEL,'progress':100 if level==100 else xp%XP_PER_LEVEL/XP_PER_LEVEL*100,
        'verified_days':len(entries),'completed':sum(r['completed'] for r in entries),
        'from':min((r['date'] for r in entries),default=None),'through':max((r['date'] for r in entries),default=None),
        'state':'verified' if entries else 'awaiting_history',
        'rule':'40 XP per compliant scheduled hour (up to 8 hours) + 2 XP per completed interaction (up to 100). Closed day, full required-source coverage, 4 logged scheduled hours and 5 completed interactions required. Corrections replace daily awards.'}

def journey(group):
    rows=CHAPTERS.get(group,CHAPTERS['qualifiers'])
    return [{'level':n,'through':rows[i+1][0]-1 if i+1<len(rows) else 100,'name':name,'icon_key':icon,
             'xp':(n-1)*XP_PER_LEVEL} for i,(n,name,icon) in enumerate(rows)]


def career_badges(c,group='qualifiers'):
    outbound=group=='outbound'
    definitions=[('first_day','First verified day','days',c['verified_days'],1),
        ('five_days','Five-day foundation','days',c['verified_days'],5),('ten_days','Ten-day champion','days',c['verified_days'],10),
        ('month_service','25 days of service','days',c['verified_days'],25),('fifty_days','50-day professional','days',c['verified_days'],50),
        ('century_days','Century of service','days',c['verified_days'],100),
        ('century_work','100 completed interactions','completed',c['completed'],100),('five_hundred','500 completed interactions','completed',c['completed'],500),
        ('thousand_work','Thousand-club','completed',c['completed'],1000),('2500_work','2,500-club','completed',c['completed'],2500),
        ('5000_work','5,000-club','completed',c['completed'],5000),('10000_work','10,000-club','completed',c['completed'],10000)]
    # Keep historic IDs/thresholds; add chapter milestones without modifying awards.
    levels=sorted({10,25,50,75,100}|{r['level'] for r in journey(group) if r['level']>1})
    definitions += [('level_'+str(n),'Career level '+str(n),'levels',c['level'],n) for n in levels]
    icons={'first_day':'seed','five_days':'calendar','ten_days':'anchor','month_service':'orbit','fifty_days':'mountain','century_days':'sun',
           'century_work':'headset' if outbound else 'chat','five_hundred':'handshake' if outbound else 'bridge',
           'thousand_work':'network','2500_work':'globe','5000_work':'gem','10000_work':'trophy'}
    names={'first_day':'First shift, first signal' if outbound else 'First day of service',
           'five_days':'Finding your voice' if outbound else 'Service foundations',
           'ten_days':'A familiar voice' if outbound else 'A trusted presence',
           'month_service':'Outreach regular' if outbound else 'Customer constant',
           'fifty_days':'Voice mainstay' if outbound else 'Service mainstay',
           'century_days':'A hundred days connected' if outbound else 'A century of service',
           'century_work':'Connection collection' if outbound else 'Helping hands',
           'five_hundred':'Conversation network' if outbound else 'Channel collection',
           'thousand_work':'Thousand-work club','2500_work':'Service horizon',
           '5000_work':'Career cornerstone','10000_work':'Ten-thousand legacy'}
    def presentation(key,name,unit,target):
        chapter=next(r for r in reversed(journey(group)) if target>=r['level']) if unit=='levels' else None
        thresholds=(100,500,2500,10000) if unit=='completed' else (1,10,50,100) if unit=='days' else (10,20,50,100)
        tier=next((label for label,n in reversed(list(zip(('foundation','advanced','mastery','legend'),thresholds))) if target>=n),'foundation')
        return {'name':('Level '+str(target)+' · '+chapter['name']) if chapter else names.get(key,name),
                'icon_key':chapter['icon_key'] if chapter else icons[key],
                'family':'career' if unit=='levels' else 'presence' if unit=='days' else 'legacy',
                'tier':tier,'role':group,'milestone':str(target)+' '+('completed interactions' if unit=='completed' else unit)}
    return [{'id':'career:'+key,'name':name,'period':'career','from':c['from'] or 'Awaiting history','to':c['through'] or 'No settled days',
        'state':'earned' if value>=target and c['state']=='verified' else 'in_progress','progress':min(100,value/target*100),
        'value':value,'target':target,'unit':unit,'eligible':c['state']=='verified','target_met':value>=target,
        'period_closed':False,'evidence_reasons':[] if c['state']=='verified' else ['Your level history is not loaded yet'],
        'icon':'★','criterion':('Reach career level '+str(target)+' at '+format((target-1)*XP_PER_LEVEL,',')+' XP' if unit=='levels' else str(target)+' '+('completed interactions across all reporting teams' if unit=='completed' else 'verified days')+' from settled career history')+'. Persistent across competition periods; no extra XP for the badge.',
        **presentation(key,name,unit,target)}
        for key,name,unit,value,target in definitions]

def attach(root,league,evidence,today):
    bucket=_capture.get()
    if bucket is not None:bucket.update(copy.deepcopy(evidence))
    ledger=read(root)
    for a in league['agents']:
        member=rosters.find(root,a['name'])
        group=league.get('group') or rosters.group()
        c=view(root,member['id'] if member else rosters.stable_id(a['name']),ledger,group)
        a['period_xp']=a.get('xp');a['career']=c;a['xp']=c['xp'];a['level']='Level '+str(c['level'])+' · '+c['title']
        a['achievements'].extend(career_badges(c,group))
    from podium import score_window
    daily=[]
    for day in league['selected_days'][-31:]:
        if day>today:continue
        scores=score_window(evidence,[day],[],profile='daily')
        settled=day<today and len([a for a in scores['agents'] if a['rank'] is not None and a['coverage_pct']==100])>=2
        daily.append({'date':day,'state':'settled' if settled else 'in_progress' if day==today else 'awaiting_evidence',
            'leaders':[{'name':a['name'],'rank':a['rank'],'score':a['score']} for a in scores['agents'] if a['rank'] is not None],
            'message':'End-of-day result · verified sources' if settled else 'Today is provisional; no career XP is awarded before Dubai day close' if day==today else 'Collect complete reports and resolve roster/login evidence'})
    league['daily_results']=daily
    league['end_of_day']=next((r for r in reversed(daily) if r['state']=='settled'),None)
    league['career_rule']='Career levels 1–100 carry forward. One authoritative XP award per person and closed day; report filters never grant XP. Corrections can adjust previous awards.'
