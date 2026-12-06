"""Read collected vendor files directly; expose qualifier-only aggregates."""
import csv
import io
import json
import math
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from source_clients import SourceError, DUBAI, day_bounds

import rosters as _rosters
# Derived from the shared registry defaults; never maintain a second copy here.
# AGENTS lists people who may receive new work; aliases and logins keep retired
# spellings so historical source files remain attributed to the right person.
AGENTS = list(_rosters.ACTIVE_QUALIFIERS)
ALIASES = {k:v for k,v in _rosters.DEFAULT_ALIASES.items() if v in _rosters.QUALIFIERS}
LOGINS = dict(_rosters.DEFAULT_LOGINS)


def csv_bytes(body):
    if body.startswith(b'PK'):
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            files = [i for i in z.infolist() if not i.is_dir()]
            if len(files) != 1 or not files[0].filename.lower().endswith('.csv') or files[0].file_size > 50_000_000:
                raise SourceError('Expected one CSV inside the BrightPattern report archive')
            body = z.read(files[0])
    try:
        text = body.decode('utf-8-sig').replace('\r\r\n','\n')
    except UnicodeDecodeError:
        raise SourceError('Unsupported BrightPattern report encoding') from None
    if text.lstrip().lower().startswith(('<html','<!doctype')):
        raise SourceError('Received a sign-in page instead of a CSV report')
    return text.encode('utf-8')


def read_csv(path, required):
    text = csv_bytes(path.read_bytes()).decode('utf-8')
    reader = csv.DictReader(io.StringIO(text))
    if not required.issubset(set(reader.fieldnames or [])):
        raise SourceError('BrightPattern report columns changed')
    rows = list(reader)
    if any(None in row for row in rows):
        raise SourceError('BrightPattern CSV has malformed rows')
    return rows


def number(value):
    if value in ('',None): return None
    try: result=float(value)
    except (TypeError,ValueError): return None
    return result if math.isfinite(result) and result>=0 else None


def daily(root, day):
    day_bounds(day)
    folder=Path(root)/'source-reports'/day
    data={name:{'name':name,'closed_chats':None,'pickup_fr_mean':None,'pickup_fr_median':None,
                'attributed_calls':None,'calls_with_talk':None,'talk_seconds':None,
                'aux_seconds':None,'outbound_activity_intervals':None,'activity':{}} for name in roster_names()}
    result={'date':day,'timezone':'Asia/Dubai','as_of':datetime.now(DUBAI).isoformat(),
            'agents':list(data.values()),'coverage':{},'warnings':[],
            'missed_chats':None,'unassigned_voice_rows':None,'crm_state':'criteria_incomplete',
            'scope':'Qualifier team only. No sales closure or revenue metrics.'}
    chat=folder/'twixor-summary.json'
    if chat.exists():
        source=json.loads(chat.read_text(encoding='utf-8'))
        for r in source['agents']:
            name=roster_aliases().get(r['source_agent_name'],r['source_agent_name'])
            if name in data:
                data[name].update(closed_chats=r['closed_rows'],pickup_fr_mean=r['pickup_fr_mean_seconds'],pickup_fr_median=r['pickup_fr_median_seconds'])
        for a in data.values():
            if a['closed_chats'] is None:a['closed_chats']=0
        result['missed_chats']=source['missed_rows']
        result['coverage']['twixor']='Collected'
        result['warnings'].append('Missed chats are team/department totals; the source has no missed-agent column.')
    else:result['coverage']['twixor']='Not collected'
    aux=folder/'brightpattern-aux.csv'
    if aux.exists():
        rows=read_csv(aux,{'Agent','Duration Sec','Activity Label','Entry Date'})
        for a in data.values():a.update(aux_seconds=0,outbound_activity_intervals=0)
        excluded=0
        for row in rows:
            name=roster_aliases().get(row['Agent'],row['Agent'])
            if name not in data:excluded+=1;continue
            a=data[name];seconds=number(row['Duration Sec'])
            if seconds is None:raise SourceError('Aux report contains invalid durations')
            a['aux_seconds']+=seconds
            label=row['Activity Label']
            if row.get('detail'):label+=' · '+row['detail']
            a['activity'][label]=a['activity'].get(label,0)+seconds
            a['outbound_activity_intervals']+=row['Activity Label']=='Outbound Call'
        result['coverage']['aux']='Collected'
        result['excluded_nonqualifier_aux_rows']=excluded
    else:result['coverage']['aux']='Not collected'
    calls=folder/'brightpattern-surveys.csv'
    if calls.exists():
        rows=read_csv(calls,{'callId','callee_login_id','talk_time','call_type'})
        buckets={n:[] for n in roster_names()}
        missing=Counter()
        for r in rows:
            name=roster_logins().get(r['callee_login_id'].lower())
            if name:buckets[name].append(r)
            elif not r['callee_login_id']:missing[r['call_type']]+=1
        for name, records in buckets.items():
            keys={r['callId'] for r in records if r['callId']}
            talked={r['callId'] for r in records if r['callId'] and (number(r['talk_time']) or 0)>0}
            data[name].update(attributed_calls=len(keys),calls_with_talk=len(talked),talk_seconds=sum(number(r['talk_time']) or 0 for r in records))
        result['coverage']['calls']='Collected; attribution incomplete'
        result['unassigned_voice_rows']=sum(missing.values())
        result['unassigned_voice_by_type']=dict(missing)
        result['warnings'].append('Call counts use unique call IDs with a known qualifier login. Unattributed rows are excluded from agent counts; outbound activity intervals are not claimed as completed calls.')
    else:result['coverage']['calls']='Not collected'
    result['coverage']['login_logout']='Collected' if (folder/'brightpattern-login_logout.csv').exists() else 'Not collected; last verification timed out'
    result['warnings'].append('Aux time describes recorded states, not scheduled or eligible hours. Missing reports remain unavailable, not zero.')
    result['available_dates']=sorted([p.name for p in (Path(root)/'source-reports').glob('*') if p.is_dir() and len(p.name)==10],reverse=True)
    return result
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
