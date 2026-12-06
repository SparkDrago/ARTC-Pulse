"""Draft qualifier league. Only aggregate evidence leaves this module."""
import calendar
import hashlib
import hmac
import json
import math
import secrets
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from native_reports import AGENTS, ALIASES, number
from source_clients import DUBAI
from shift_activity import day_view, intersect

RULES = {
    'version': 'qualifier-beta-2', 'draft': True,
    'weights': {'reliability': 40, 'contribution': 35, 'feedback': 25},
    'quality_weights': {'reliability': 30, 'contribution': 25, 'feedback': 20, 'quality': 25},
    'credit_minutes': {'voice': 4, 'chat': 6},
    'minimum': {'shifts': 3, 'hours': 16, 'interactions': 20, 'ratings': 10, 'coverage_pct': 80, 'qa_audits': 5},
    'feedback_prior_samples': 10,
}

METRICS = [
    {'key':'login_adherence','label':'Logged in for shift','plain':'How much of your shift you were logged in.','unit':'%','decimals':1,'role':'Included once in Adherence','description':'Verified logged-in overlap divided by scheduled minutes. Leave/off is excluded.'},
    {'key':'late_login','label':'Late minutes','plain':'Minutes you logged in after your shift started.','unit':'min','decimals':1,'role':'Explains login coverage; no extra deduction','description':'Minutes late across shifts with a verified first login. A shift without login is reported separately, not as zero lateness.'},
    {'key':'inbound_score','label':'Inbound calls score','plain':'Inbound calls you answered per hour worked, compared with the team (team middle = 80).','unit':'pts','decimals':1,'role':'Explains Service contribution; no extra volume bonus','description':'Unique answered inbound calls per verified scheduled voice hour. Peer median earns 80 points, capped at 100; each peer needs three verified voice shifts, 16 scheduled hours and five calls. At least two peers required.'},
    {'key':'outbound_score','label':'Outbound calls score','plain':'Outbound calls answered per hour worked, compared with the team (team middle = 80).','unit':'pts','decimals':1,'role':'Explains Service contribution; no extra volume bonus','description':'Unique answered outbound calls per verified scheduled voice hour. Attempts do not earn completed-work points. Same peer/sample rules as inbound.'},
    {'key':'aht','label':'Avg call time','plain':'Average talk + hold + wrap-up time per call. For info only, not a speed target.','unit':'min','decimals':2,'role':'Informational; target band not calibrated','description':'Average talk + hold + after-call work across credited uniquely attributed answered external calls. Faster is not automatically better.'},
    {'key':'chats_handled','label':'Chats closed','plain':'Chats you closed during your shift.','unit':'chats','decimals':0,'role':'Included once in Service contribution','description':'Deduplicated closed chats attributed to the final agent during verified scheduled login time. Show count and chats per scheduled hour.'},
    {'key':'call_csat','label':'Call rating','plain':'Average customer rating for your calls (out of 5).','unit':'/5','decimals':2,'role':'Part of pooled Customer feedback; no extra weighting','description':'Mean valid 1–5 call ratings with sample count. Reference points require ten ratings and use the same small-sample prior as the league.'},
    {'key':'chat_csat','label':'Chat rating','plain':'Average customer rating for your chats (out of 5).','unit':'/5','decimals':2,'role':'Part of pooled Customer feedback; no extra weighting','description':'Mean valid 1–5 chat ratings with sample count. Missing ratings stay unavailable.'},
    {'key':'excess_breaks','label':'Over-break minutes','plain':'Minutes you went over your break, lunch or prayer allowance. Taken off your on-time score.','unit':'min','decimals':1,'role':'Included once in Adherence','description':'Unapproved time beyond break/lunch/prayer allowances, united and clipped to verified logged-in scheduled time. Supervisor approvals apply.'},
    {'key':'concurrent_breaks','label':'Same-time break minutes','plain':'Minutes you were on break while a colleague was already on break. Taken off your on-time score.','unit':'min','decimals':1,'role':'Included once in Adherence','description':'Unapproved overlap attributable under the later-starter or reviewed tie rules, clipped to verified logged-in scheduled time. Approved/scheduled protection applies.'},
    {'key':'adherence','label':'On-time score','plain':'Time logged in during your shift, minus over-break and same-time break minutes, out of your shift time.','unit':'%','decimals':1,'role':'Reliability bucket · 40% before QA','description':'Verified scheduled login overlap minus the union of unauthorized activity, divided by scheduled minutes. Overlapping break components are never deducted twice.'},
    {'key':'qa_mtd','label':'Quality this month','plain':'Average of your quality audit scores this month.','unit':'%','decimals':1,'role':'Monthly reference; league QA uses its competition dates','description':'Average normalized verified Frappe audit score from the selected anchor month start through Dubai yesterday (or historical month end). Independent of selected weekly/focus dates. Critical failures score zero.'},
]


def qa_month(anchor, today):
    y,m=map(int,anchor[:7].split('-'));start=date(y,m,1);end=date(y,m,calendar.monthrange(y,m)[1])
    end=min(end,date.fromisoformat(today)-timedelta(days=1))
    return {'from':start.isoformat(),'to':end.isoformat() if end>=start else None,'month':anchor[:7]}


def reference_metrics(team, rows_by_name, audits, qa_span, minimum=None):
    """Reference evidence/points stay separate from the grouped overall weights."""
    minimum=minimum or RULES['minimum']
    def total(rows,key):return sum(r.get(key,0) or 0 for r in rows)
    def values(rows,key):return [v for r in rows for v in r.get(key,[])]
    samples={}
    for a in team:
        rows=rows_by_name[a['name']];p=total(rows,'ref_planned');voice=total(rows,'ref_voice_minutes');chat=total(rows,'ref_chat_minutes')
        login_days=sum((r.get('ref_planned') or 0)>0 for r in rows)
        late_days=sum((r.get('ref_late') or 0)>0 for r in rows);late_known=sum(r.get('ref_late') is not None for r in rows if r.get('ref_planned'))
        call_ratings=values(rows,'ref_call_ratings');chat_ratings=values(rows,'ref_chat_ratings')
        handles=total(rows,'ref_handle_samples')
        qa=[r['score'] for r in audits if r['name']==a['name'] and qa_span and qa_span['to'] and qa_span['from']<=r['date']<=qa_span['to']]
        inbound=total(rows,'ref_inbound');outbound=total(rows,'ref_outbound');chats=total(rows,'ref_chats')
        def metric(value,count,basis,note='',points=None):return {'value':value,'samples':count,'basis':basis,'note':note,'points':points,'from':None,'to':None}
        a['metrics']={
            'login_adherence':metric(total(rows,'ref_covered')/p*100 if p else None,login_days,f'{total(rows,"ref_covered"):.1f} logged-in / {p:.1f} scheduled minutes'),
            'late_login':metric(total(rows,'ref_late') if late_known else None,late_known,f'{late_days} late shifts; {late_known}/{login_days} verified first logins',f'{total(rows,"ref_no_login")} verified shifts without login; absence is not zero lateness'),
            'inbound_score':metric(None,inbound,f'{inbound} answered inbound / {voice/60:.1f} scheduled voice hours','At least five answered inbound calls and two eligible peers required'),
            'outbound_score':metric(None,outbound,f'{outbound} answered outbound / {voice/60:.1f} scheduled voice hours','At least five answered outbound calls and two eligible peers required'),
            'aht':metric(total(rows,'ref_handle_seconds')/handles/60 if handles else None,handles,'Talk + hold + after-call work / known handled calls','Tracked without points until a role/brand target band is agreed'),
            'chats_handled':metric(chats if chat else None,chats if chat else None,f'{chats} credited closures / {chat/60:.1f} scheduled chat hours'+(f' = {chats/(chat/60):.2f} chats/hour' if chat else '')),
            'call_csat':metric(statistics.mean(call_ratings) if call_ratings else None,len(call_ratings),'Valid 1–5 call survey ratings','At least ten ratings needed for reference points'),
            'chat_csat':metric(statistics.mean(chat_ratings) if chat_ratings else None,len(chat_ratings),'Valid 1–5 closed-chat ratings','At least ten ratings needed for reference points'),
            'excess_breaks':metric(total(rows,'ref_excess') if p else None,login_days,'Union of unapproved allowance-overrun intervals within verified login + schedule','Can overlap Concurrent Breaks; do not add component minutes'),
            'concurrent_breaks':metric(total(rows,'ref_concurrent') if p else None,login_days,'Union of attributable unapproved overlap within verified login + schedule','First starters and scheduled/approved exceptions are protected'),
            'adherence':metric(total(rows,'ref_adjusted')/p*100 if p else None,login_days,f'{total(rows,"ref_adjusted"):.1f} compliant / {p:.1f} scheduled minutes'),
            'qa_mtd':metric(statistics.mean(qa) if qa else None,len(qa),'Verified Frappe audits across the full MTD span','Pending verified Frappe audit data' if not qa else 'MTD reference independent of the selected competition dates',statistics.mean(qa) if len(qa)>=RULES['minimum']['qa_audits'] else None),
        }
        a['metrics']['qa_mtd'].update({'from':qa_span['from'] if qa_span else None,'to':qa_span['to'] if qa_span else None})
        samples[a['name']]={'voice_hours':voice/60,'voice_shifts':sum(bool(r.get('ref_voice_minutes')) for r in rows),
            'unknown':any(r.get('unknown') for r in rows),'inbound':inbound,'outbound':outbound,'call_csat':call_ratings,'chat_csat':chat_ratings}
    benchmarks={}
    for direction in ('inbound','outbound'):
        peers=[a for a in team if samples[a['name']][direction]>=5 and samples[a['name']]['voice_hours']>=minimum['hours']
               and samples[a['name']]['voice_shifts']>=minimum['shifts'] and not samples[a['name']]['unknown']]
        median=statistics.median(samples[a['name']][direction]/samples[a['name']]['voice_hours'] for a in peers) if len(peers)>=2 else None
        benchmarks[direction+'_rate']=median
        for a in peers:
            rate=samples[a['name']][direction]/samples[a['name']]['voice_hours'];m=a['metrics'][direction+'_score']
            if median:
                points=round(min(100,rate/median*80),2)
                m.update(value=points,points=points,note=f'{rate:.2f} answered/hour; peer median {median:.2f}/hour = 80 points')
    for channel in ('call_csat','chat_csat'):
        peers=[a for a in team if len(samples[a['name']][channel])>=RULES['minimum']['ratings']]
        pool=[v for a in peers for v in samples[a['name']][channel]];baseline=statistics.mean(pool) if pool else None
        for a in peers:
            ratings=samples[a['name']][channel];prior=RULES['feedback_prior_samples'];adjusted=(sum(ratings)+baseline*prior)/(len(ratings)+prior)
            a['metrics'][channel].update(points=(adjusted-1)/4*100,note=f'Reference points use {prior} prior ratings at peer average {baseline:.2f}/5; not an additional league weight')
    return benchmarks


def quality(root):
    """Frappe call audits saved by the Frappe connection (quality/call-audits.json)."""
    p = Path(root) / 'quality' / 'call-audits.json'
    if not p.exists():
        return [], 'Quality audits are not connected yet.'
    try:
        body = json.loads(p.read_text(encoding='utf-8'))
        if not isinstance(body,dict) or body.get('source') != 'frappe' or body.get('verified') is not True or not isinstance(body.get('audits'), list):
            raise ValueError('Expected Frappe audits')
    except (ValueError, TypeError):
        return [], 'The saved quality audits could not be read. Sync Frappe quality again.'
    audits, seen, current = [], set(), set(roster_names())
    for r in body['audits']:
        try:
            ident = r.get('id')
            if not isinstance(ident, str) or not ident or ident in seen or r.get('name') not in current:
                continue  # people outside this team or period are simply not shown
            day = date.fromisoformat(r['date']).isoformat()
            earned, possible = r.get('earned'), r.get('possible')
            if any(type(v) not in (int, float) or not math.isfinite(v) for v in (earned, possible)) or not 0 <= earned <= possible or possible <= 0:
                continue
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        seen.add(ident)
        audits.append({'name': r['name'], 'date': day, 'score': 0 if r.get('critical_failure') is True else earned / possible * 100,
                       'missed': [m for m in r.get('missed', []) if isinstance(m, str)][:20]})
    return audits, 'Quality audits from Frappe.'


def inside(at, day, windows):
    start = datetime.fromisoformat(day).replace(tzinfo=DUBAI)
    minute = (at.astimezone(DUBAI) - start).total_seconds() / 60
    return any(a <= minute < b for a, b in windows)


def score_window(evidence, days, audits, qa_span=None, profile=None):
    """Same rules/denominators for every competitor; no missing-to-zero fills."""
    profile=profile or ('daily' if len(days)==1 else 'period')
    outbound=reporting_group()=='outbound'
    minimum={**RULES['minimum']}
    if profile=='daily':minimum.update(shifts=1,hours=4,interactions=5,ratings=0,coverage_pct=100)
    elif outbound:minimum.update(ratings=0)
    team = [];rows_by_name={}
    for name in roster_names():
        rows = [evidence.get((d, name), {}) for d in days]
        rows_by_name[name]=rows
        planned = sum(r.get('planned', 0) for r in rows)
        verified = sum(r.get('verified', 0) for r in rows)
        adjusted = sum(r.get('adjusted', 0) for r in rows)
        calls = sum(r.get('calls', 0) for r in rows)
        chats = 0 if outbound else sum(r.get('chats', 0) for r in rows)
        ratings = [v for r in rows for v in r.get('ratings', [])]
        shifts = sum(r.get('verified', 0) > 0 for r in rows)
        unresolved = sum(r.get('unknown', False) for r in rows)
        leave_days = sum(r.get('leave', False) for r in rows)
        ref_planned=sum(r.get('ref_planned',0) for r in rows)
        adherence=sum(r.get('ref_adjusted',0) for r in rows)/ref_planned*100 if ref_planned else adjusted/verified*100 if verified else None
        coverage = verified / planned * 100 if planned else None
        mine = [r for r in audits if r['name'] == name and r['date'] in days]
        qa = [r['score'] for r in mine]
        focus = Counter(m for r in mine for m in r.get('missed', []))
        reasons = []
        # Plain words: what is missing and, where the agent can act, what to do.
        if unresolved: reasons.append(f'Your shift is missing for {unresolved} day(s) · ask your supervisor to update the roster')
        if shifts < minimum['shifts']: reasons.append(f'Work {minimum["shifts"] - shifts} more shift(s) ({shifts} of {minimum["shifts"]} done)')
        if verified / 60 < minimum['hours']: reasons.append(f'Work {minimum["hours"] - verified / 60:.1f} more hours ({verified / 60:.1f} of {minimum["hours"]})')
        if coverage is None or coverage < minimum['coverage_pct']: reasons.append('Some of your reports are not in yet · your supervisor needs to sync them')
        if calls + chats < minimum['interactions']: reasons.append(f'Handle {minimum["interactions"] - calls - chats} more calls or chats ({calls + chats} of {minimum["interactions"]})')
        if len(ratings) < minimum['ratings']: reasons.append(f'Get {minimum["ratings"] - len(ratings)} more customer ratings ({len(ratings)} of {minimum["ratings"]})')
        team.append({'name': name, 'rank': None, 'score': None, 'state': 'On leave' if leave_days and not planned else 'Placement' if reasons else 'Ranked', 'reasons': reasons,
                     'planned_hours': planned / 60, 'verified_hours': verified / 60, 'verified_shifts': shifts,
                     'coverage_pct': coverage, 'leave_days': leave_days, 'calls': calls, 'chats': chats, 'interactions': calls + chats,
                     'ratings': len(ratings), 'csat': statistics.mean(ratings) if ratings else None,
                     'reliability': adherence,
                     'credit_rate': (calls * 4 + chats * 6) / (verified / 60) if verified else None,
                     'qa_audits': len(qa), 'quality': statistics.mean(qa) if qa else None,
                     'qa_focus': [{'item': k, 'times': v} for k, v in focus.most_common(3)],
                     'qa_recent': [{'date': r['date'], 'score': round(r['score'], 1)} for r in sorted(mine, key=lambda r: r['date'])[-3:]],
                     'components': {}, 'xp': None, 'level': 'Placement', '_ratings': ratings})
    competitors = [a for a in team if not a['reasons']]
    # A solo entrant has no peer rate benchmark, so cannot win by default.
    if len(competitors) < 2:
        for a in competitors:a['reasons'].append('A second qualified competitor is needed');a['state'] = 'Placement'
        competitors = []
    baseline_ratings = [v for a in competitors for v in a['_ratings']]
    baseline = statistics.mean(baseline_ratings) if baseline_ratings else None
    median = statistics.median(a['credit_rate'] for a in competitors) if competitors else None
    qa_active = bool(competitors) and all(a['qa_audits'] >= RULES['minimum']['qa_audits'] for a in competitors)
    weights = RULES['quality_weights'] if qa_active else RULES['weights']
    if profile=='daily':weights={'reliability':50,'contribution':50}
    elif outbound:weights={'reliability':30,'contribution':45,'quality':25} if qa_active else {'reliability':40,'contribution':60}
    for a in competitors:
        count = a['ratings'];prior = RULES['feedback_prior_samples']
        a['adjusted_csat'] = (a['csat'] * count + baseline * prior) / (count + prior) if count and baseline is not None else None
        a['components'] = {'reliability': a['reliability'], 'contribution': min(100, a['credit_rate'] / median * 80) if median else 0,
                           'feedback': (a['adjusted_csat'] - 1) / 4 * 100 if a['adjusted_csat'] is not None and count>=10 else None}
        if qa_active:a['components']['quality'] = a['quality']
        a['score'] = round(sum(a['components'][k] * w / 100 for k, w in weights.items()), 2)
        a['xp'] = round(a['score'] * 10)
        a['level'] = 'Level 4 · Superstar' if a['score'] >= 90 else 'Level 3 · Trailblazer' if a['score'] >= 80 else 'Level 2 · Challenger' if a['score'] >= 65 else 'Level 1 · Explorer'
    ordered = sorted(competitors, key=lambda a: (-a['score'], roster_names().index(a['name'])))
    for i, a in enumerate(ordered):a['rank'] = ordered[i-1]['rank'] if i and a['score'] == ordered[i-1]['score'] else i + 1
    benchmarks=reference_metrics(team,rows_by_name,audits,qa_span,minimum)
    for a in team:a.pop('_ratings')
    return {'agents': ordered + [a for a in team if a['rank'] is None], 'weights': weights,
            'qa_active': qa_active, 'median_credit_rate': median, 'feedback_baseline': baseline, 'ranked_count': len(ordered),'reference_benchmarks':benchmarks,'entry_profile':profile,'minimum':minimum}


def achievement_windows(days, today):
    chosen = set(days);windows = []
    for day in sorted(chosen)[-31:]:
        if day<=today:windows.append(('day',date.fromisoformat(day),date.fromisoformat(day)))
    for month in sorted({d[:7] for d in days}):
        y, m = map(int, month.split('-'));start = date(y, m, 1);end = date(y, m, calendar.monthrange(y, m)[1])
        windows.append(('month', start, end))
    for monday in sorted({date.fromisoformat(d) - timedelta(days=date.fromisoformat(d).weekday()) for d in days}):
        windows.append(('week', monday, monday + timedelta(days=6)))
    out = []
    for kind, start, end in windows:
        region = [(start + timedelta(days=i)).isoformat() for i in range((end-start).days+1)]
        subset = [d for d in region if d in chosen and d <= today]
        if subset:out.append({'kind': kind, 'from': start.isoformat(), 'to': end.isoformat(), 'days': subset,
                              'complete': end.isoformat() < today and set(region) <= chosen,
                              'history_complete': {d for d in region if d < today} <= chosen})
    return out


CONTESTS = [
    ('reliability', 'Steady hands', '★', 'Best on-time score: logged in for the whole shift, breaks within the allowance and not at the same time as others.'),
    ('feedback', 'Customer champions', '♥', 'Best customer ratings.'),
    ('contribution', 'Service stars', '⚡', 'Most calls answered and chats closed per hour worked.'),
    ('inbound_score', 'Inbound cup', '☎', 'Most inbound calls answered per hour worked (at least 5 calls).'),
    ('outbound_score', 'Outbound cup', '↗', 'Most outbound calls answered per hour worked. Unanswered attempts do not count.'),
    ('quality', 'Quality crown', '♛', 'Best quality audit average (everyone needs at least 5 audits).'),
]


def contest_rows(scores, window):
    rows=[]
    for key,label,icon,criterion in CONTESTS:
        if reporting_group()=='outbound' and key=='inbound_score':continue
        eligible=[]
        for a in scores['agents']:
            value=a['metrics'].get(key,{}).get('value') if key.endswith('_score') else a['components'].get(key)
            if a['rank'] is not None and a['coverage_pct']==100 and value is not None:
                eligible.append((a['name'],round(value,2)))
        high=max((v for n,v in eligible),default=None) if len(eligible)>=2 else None
        rows.append({'id':window['kind']+':'+window['from']+':'+key,'key':key,'name':label,'icon':icon,
            'period':window['kind'],'from':window['from'],'to':window['to'],
            'state':'incomplete' if not window['history_complete'] else 'placement' if high is None else 'settled' if window['complete'] else 'in_progress',
            'leaders':[n for n,v in eligible if v==high] if high is not None else [],
            'points':high,'entrants':len(eligible),
            'criterion':criterion+' You must be ranked and all your reports must be in. Needs at least 2 people. Ties share the win.'})
    return rows


def competitions(evidence, days, audits, today):
    return [row for window in achievement_windows(days,today)
            for row in contest_rows(score_window(evidence,window['days'],audits),window)]


def achievement_definitions(a,kind):
    """Role-specific recognition of existing evidence; no new scoring weights."""
    outbound=reporting_group()=='outbound';rows=[]
    def add(key,name,icon,family,value,target,criterion,unit,tier='foundation'):
        rows.append({'key':key,'name':name,'icon_key':icon,'family':family,'value':value,'target':target,
                     'criterion':criterion,'unit':unit,'tier':tier,'role':reporting_group()})
    add('steady','Steady signal' if outbound else 'Steady star','anchor','presence',a['reliability'],99,'On-time score of 99% or more','%','advanced')
    add('precision','On the line' if outbound else 'Clockwork','clock','presence',a['metrics']['login_adherence']['value'],99.5,'Logged in for 99.5% or more of your shift','%','advanced')
    add('perfect','Unbroken signal' if outbound else 'Perfect rhythm','metronome','presence',a['reliability'],100,'A perfect 100% on-time score','%','mastery')
    add('service','Outreach momentum' if outbound else 'Service spark','beacon' if outbound else 'spark','outbound' if outbound else 'balance',a['components'].get('contribution'),90,'Calls & chats score of 90 or more','pts','advanced')
    add('champion','Outbound league champion' if outbound else 'League champion','crown','competition',int(a['rank']==1),1,'Top overall score in your team (ties share it)',None,'legend')
    for target,name,icon,tier in ((85,'Dialled in' if outbound else 'All-rounder','target','advanced'),(95,'Outbound ace' if outbound else 'Complete performer','gem','mastery')):
        add('score_'+str(target),name,icon,'score',a['score'],target,f'Overall score of {target} or more out of 100','pts',tier)
    add('quality','Voice assurance' if outbound else 'Quality guardian','shield','quality',a['quality'] if a['qa_audits']>=5 else None,95,'Quality audit average of 95% or more, from at least 5 audits','%','mastery')
    add('quality_master','Quality standard bearer' if outbound else 'Service standard bearer','seal','quality',a['quality'] if a['qa_audits']>=10 else None,98,'Quality audit average of 98% or more, from at least 10 audits','%','legend')
    if outbound:
        # Calls are credited answered external outbound work, never attempts or CRM edits.
        direction=a['metrics']['outbound_score']
        counts=(10,25,50)
        for i,(target,name,icon) in enumerate(zip(counts,('First connections','Conversation builder','Connection landmark'),('headset','handshake','network'))):
            key='voice_'+str((10,25,50)[i])
            add(key,name,icon,'outbound',direction['samples'] if a['metrics']['login_adherence']['value'] is not None else None,target,
                f'Answer {target} outbound calls during your shifts (unanswered attempts do not count)','answered calls',('foundation','advanced','mastery')[i])
        if kind!='day':
            target=250 if kind=='week' else 1000
            add('outbound_landmark_'+kind,'Outreach horizon' if kind=='week' else 'Thousand-connection month','globe','outbound',
                direction['samples'] if a['metrics']['login_adherence']['value'] is not None else None,target,
                f'Answer {target} outbound calls this {kind}','answered calls','legend')
        for target,name,icon,tier in ((80,'Peer pacer','route','foundation'),(100,'Outreach summit','mountain','mastery')):
            add('outbound_pace_'+str(target),name,icon,'outbound',direction['value'],target,
                f'Outbound calls score of {target} or more (calls answered per hour, compared with the team)','pts',tier)
        for key,name,target,samples,icon,tier in (('trusted','A voice they trust',4.6,10,'heart','advanced'),('voice_advocate','Customer advocate',4.8,30,'sun','mastery')):
            m=a['metrics']['call_csat']
            add(key,name,icon,'feedback',m['value'] if m['samples']>=samples else None,target,f'Call rating of {target} or more out of 5, from at least {samples} ratings','/5',tier)
    else:
        add('delight','Customer delight','heart','feedback',a['csat'] if a['ratings']>=10 else None,4.6,'Customer rating of 4.6 or more out of 5, from at least 10 ratings','/5','advanced')
        add('trusted','Trusted voice','headset','feedback',a['metrics']['call_csat']['value'] if a['metrics']['call_csat']['samples']>=10 else None,4.6,'Call rating of 4.6 or more out of 5, from at least 10 ratings','/5','advanced')
        add('chat_delight','Chat charmer','message_check','chat',a['metrics']['chat_csat']['value'] if a['metrics']['chat_csat']['samples']>=10 else None,4.6,'Chat rating of 4.6 or more out of 5, from at least 10 ratings','/5','advanced')
        add('sustained','Sustained delight','sun','feedback',a['csat'] if a['ratings']>=50 else None,4.6,'Customer rating of 4.6 or more out of 5, from at least 50 ratings','/5','mastery')
        add('duo','Channel duo','layers','balance',min(a['calls'],a['chats']),5,'Answer 5 calls and close 5 chats','per channel')
        add('versatile','Channel bridge','bridge','balance',min(a['calls'],a['chats']),20,'Answer 20 calls and close 20 chats during your shifts','per channel','mastery')
        for target,name,icon,tier in ((80,'Inbound navigator','inbound','foundation'),(100,'Inbound summit','mountain','mastery')):
            add('inbound_pace_'+str(target),name,icon,'inbound',a['metrics']['inbound_score']['value'],target,
                f'Inbound calls score of {target} or more (calls answered per hour, compared with the team)','pts',tier)
        for target,name,icon,tier in zip({'day':(5,15,30),'week':(25,75,150),'month':(100,300,600)}[kind],('Conversation opener','Chat craft','Conversation landmark'),('chat','message_check','book'),('foundation','advanced','mastery')):
            add('chat_work_'+tier,name,icon,'chat',a['metrics']['chats_handled']['value'],target,
                f'Close {target} chats during your shifts','closed chats',tier)
    return rows


def achievements(evidence, days, audits, today):
    result = {n: [] for n in roster_names()}
    for window in achievement_windows(days, today):
        scores = score_window(evidence, window['days'], audits)
        contests = contest_rows(scores, window)
        for a in scores['agents']:
            # Badges require complete source evidence for all planned time.
            qualified = a['rank'] is not None and a['coverage_pct'] == 100
            definitions=achievement_definitions(a,window['kind'])
            for contest in contests:
                definitions.append({'key':'cup_'+contest['key'],'name':contest['name']+' winner','icon':contest['icon'],
                    'icon_key':{'reliability':'anchor','feedback':'heart','contribution':'bolt','inbound_score':'inbound','outbound_score':'outbound','quality':'shield'}[contest['key']],
                    'family':'competition','tier':'legend','role':reporting_group(),
                    'value':int(a['name'] in contest['leaders']),'target':1,'criterion':contest['criterion']})
            for definition in definitions:
                key=definition['key'];value=definition['value'];target=definition['target']
                met = value is not None and value >= target
                result[a['name']].append({**{k:v for k,v in definition.items() if k!='key'},
                    'id': window['kind'] + ':' + window['from'] + ':' + key,
                    'period': window['kind'], 'from': window['from'], 'to': window['to'],
                    'state': 'earned' if window['complete'] and qualified and met else 'incomplete' if not window['history_complete'] else 'in_progress' if not window['complete'] else 'locked',
                    'progress': min(100, max(0, value / target * 100)) if value is not None else 0,
                    'criterion': definition['criterion'] + ' · you must be ranked and all your reports must be in',
                    'value': value, 'target': target, 'eligible': qualified,
                    'awaiting_competition': key.startswith('cup_') and any(c['key']==key[4:] and c['points'] is None for c in contests),
                    'target_met': met, 'period_closed': window['to'] < today,
                    'evidence_reasons': a['reasons'] + (['All your reports must be in · ask your supervisor to sync them'] if a['coverage_pct'] is not None and a['coverage_pct'] < 100 else [])})
    return result


def build(root, days, calls, chats, schedule, attendance, coverage, now=None):
    from analytics import stamp
    today = (now or datetime.now(DUBAI)).date().isoformat()
    evidence = {};covered = {r['date']: r for r in coverage}
    for day in days:
        roster = [r for r in schedule if r['date'] == day]
        required=('voice','aux','login_logout') if reporting_group()=='outbound' else ('voice','chat','aux','login_logout')
        full = all(covered.get(day, {}).get(k) for k in required)
        login_source=all(covered.get(day,{}).get(k) for k in ('aux','login_logout'))
        scores = {r['name']: r for r in day_view(root, day, roster, attendance.get(day, {}))['agents']} if day < today and login_source else {}
        by_name = {r['name']: r for r in roster}
        for name in roster_names():
            full_for_name=full and all(source_supported(root,day,name,k) for k in required)
            r = by_name.get(name);p = r.get('planned_minutes') if r else None
            active=name in roster_names(day)
            entry = {'planned': (p or 0) if active else 0, 'verified': 0, 'adjusted': 0, 'unknown': active and (not r or (p is None and not r.get('leave_recorded'))),
                     'leave': not active or bool(r and r.get('leave_recorded')),
                     'calls': 0, 'chats': 0, 'ratings': [], 'windows': [],
                     'ref_planned':0,'ref_covered':0,'ref_adjusted':0,'ref_late':None,'ref_no_login':0,'ref_excess':0,'ref_concurrent':0,
                     'ref_voice_minutes':0,'ref_chat_minutes':0,'ref_inbound':0,'ref_outbound':0,'ref_chats':0,
                     'ref_handle_seconds':0,'ref_handle_samples':0,'ref_call_ratings':[],'ref_chat_ratings':[],
                     'ref_windows':[],'voice_ready':False,'chat_ready':False}
            evidence[day, name] = entry
            scored = scores.get(name, {})
            if day < today and p and scored.get('adjusted_adherence_pct') is not None and all(source_supported(root,day,name,k) for k in ('aux','login_logout')):
                windows=intersect(r['intervals'],attendance.get(day,{}).get(name) or [])
                entry.update(ref_planned=p,ref_covered=scored.get('adherence_minutes',p*(scored.get('adherence_pct') or 0)/100),
                    ref_adjusted=p*scored['adjusted_adherence_pct']/100,ref_late=scored.get('late_minutes'),
                    ref_no_login=int(not (attendance.get(day,{}).get(name) or [])),
                    ref_excess=scored.get('excess_break_minutes') or 0,ref_concurrent=scored.get('concurrent_break_minutes') or 0,
                    ref_windows=windows,voice_ready=bool(covered.get(day,{}).get('voice')),
                    chat_ready=bool(covered.get(day,{}).get('chat_closed',covered.get(day,{}).get('chat'))))
                if entry['voice_ready']:entry['ref_voice_minutes']=p
                if entry['chat_ready']:entry['ref_chat_minutes']=p
                if full_for_name:entry.update(verified=p,adjusted=p*scored['adjusted_adherence_pct']/100,windows=windows)
    seen_calls = set()
    for c in calls:
        if c['id'] in seen_calls:continue
        seen_calls.add(c['id'])
        if c['kind'] not in ('Inbound', 'Outbound') or not c['answered'] or len(c['agents']) != 1:continue
        if reporting_group()=='outbound' and c['kind']!='Outbound':continue
        name = c['agents'][0];entry = evidence.get((c['date'], name))
        if not entry or not entry['voice_ready'] or not inside(c.get('first_dt',c['dt']),c['date'],entry['ref_windows']):continue
        entry['ref_'+c['kind'].lower()]+=1
        handle=c.get('handle')
        if type(handle) in (int,float) and math.isfinite(handle) and handle>=0:
            entry['ref_handle_seconds']+=handle;entry['ref_handle_samples']+=1
        if c['csat'] is not None:entry['ref_call_ratings'].append(c['csat'])
        if entry['verified']:
            entry['calls']+=1
            if c['csat'] is not None:entry['ratings'].append(c['csat'])
    # This export has no unique conversation ID. Deduplicate locally with a
    # short-lived keyed fingerprint of customer/start/channel; never retain it.
    secret = secrets.token_bytes(32);grouped = defaultdict(list)
    for c in chats:
        if not c.get('Customer Phone Number') or not c.get('Started Date'):continue
        ident = hmac.new(secret, json.dumps([c['Customer Phone Number'], c['Started Date'], c.get('Channel Type')]).encode(), hashlib.sha256).digest()
        grouped[ident].append(c)
    ambiguous = 0
    for rows in grouped.values():
        names = {roster_aliases().get(r.get('Agent'), r.get('Agent')) for r in rows}
        if len(names) != 1:ambiguous += 1;continue
        name = next(iter(names));c = max(rows, key=lambda r: stamp(r['Closed Date']));at = stamp(c['Closed Date']);day = at.date().isoformat()
        entry = evidence.get((day, name))
        if reporting_group()=='outbound' or not entry or not entry['chat_ready'] or not inside(at,day,entry['ref_windows']):continue
        entry['ref_chats']+=1
        rating = number(str(c.get('Rating', '')).split(' ')[0])
        if rating is not None and 1<=rating<=5:entry['ref_chat_ratings'].append(rating)
        if entry['verified']:
            entry['chats']+=1
            if rating is not None and 1<=rating<=5:entry['ratings'].append(rating)
    audits, qa_message = quality(root)
    qa_span=qa_month(days[-1],today)
    league = score_window(evidence, [d for d in days if d <= today], audits,qa_span,profile='daily' if len(days)==1 else 'period')
    badges = achievements(evidence, days, audits, today)
    for a in league['agents']:a['achievements'] = badges[a['name']]
    definitions=[m for m in METRICS if reporting_group()!='outbound' or m['key'] not in ('inbound_score','chats_handled','chat_csat')]
    result={**league, 'competitions':competitions(evidence,days,audits,today), 'rules': RULES, 'metric_definitions':definitions,'qa_mtd':qa_span,'from': days[0], 'to': days[-1], 'selected_days': days,'group':reporting_group(),'roster_size':len(roster_names()),
            'quality_message': qa_message, 'ambiguous_chats_excluded': ambiguous,
            'state': 'Beta league', 'notes': [
                'Your score is out of 100 and has up to four parts: on time & logged in, calls & chats handled, customer ratings and (once everyone has 5 audits) quality audits. Everyone in your team uses the same rules.',
                'On time & logged in: the share of your shift you were logged in. Minutes over your break allowance, and minutes on break while a colleague was already on break, are taken off. Each minute is only taken off once. Approved breaks and leave never count against you.',
                'Calls & chats handled: answered calls and closed chats for each hour you work. A call counts 4 minutes of work and a chat 6 minutes. The team middle gets 80 points; the top is 100.',
                'Customer ratings: your average 1–5 rating. If you have only a few ratings, they are blended with the team average so one rating cannot swing your score.',
                'Quality audits: your Frappe call audit scores. They count toward the score once every ranked person has at least 5 audits in the dates you picked.',
                'To be ranked for a day you need 1 shift, 4 hours and 5 calls or chats. For a week or month you need 3 shifts, 16 hours and 20 calls or chats (qualifiers also need 10 customer ratings). All your reports for those dates must be in.',
                'Badges and cups are decided when the day, week or month ends, using the whole period. Cups need at least 2 ranked people; ties share the win. Badges and cups do not add points.',
                'Talking faster (AHT), sales, and who owns a lead in Zoho do not change your score. Your level and XP grow with each finished work day and do not change when you pick different dates.',
            ]}
    from career import attach
    attach(root,result,evidence,today)
    return result
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
from rosters import group as reporting_group, source_supported
