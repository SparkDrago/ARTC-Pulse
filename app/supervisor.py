"""Local supervisor roster overrides and recurring/date-specific break plans."""
import copy
import hashlib
import json
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from native_reports import AGENTS
from source_clients import DUBAI

LOCK = threading.RLock()
LIMITS = {'Break': 15, 'Lunch': 30, 'Friday Prayer': 30}
OVERRIDES = {'annual': 'AL', 'sick': 'Sick leave', 'leave': 'Leave', 'off': 'Off', 'working': 'Working', 'training': 'Training', 'assignment': 'On another task'}
# Away from the queue for the whole day but working: no leads, no adherence scoring, not counted as leave.
ASSIGNMENTS = {'training', 'assignment'}


def valid_day(day):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError('Choose a date in YYYY-MM-DD format')
    return day


def load(root):
    path = Path(root) / 'schedules' / 'supervisor.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'overrides': {}, 'break_dates': {}, 'break_weekdays': {}, 'history': []}


def revision(saved):
    # Audit history does not alter eligibility. Plans and overrides do.
    return hashlib.sha256(json.dumps({k: saved[k] for k in ('overrides', 'break_dates', 'break_weekdays')}, sort_keys=True).encode()).hexdigest()


def base_rows(root, day):
    path = Path(root) / 'schedules' / (day[:7] + '.json')
    if not path.exists():
        return [], None
    source = json.loads(path.read_text(encoding='utf-8'))
    rows = [r for r in source['days'] if r['date'] == day and r['name'] in roster_names()]
    if len({r['name'] for r in rows}) != len(rows):
        raise ValueError('Duplicate qualifier roster rows; reconnect GreytHR before allocation')
    return rows, source.get('collected_at')


def effective_rows(root, day, rows=None, saved=None):
    saved = load(root) if saved is None else saved
    rows = base_rows(root, day)[0] if rows is None else rows
    by_name = {r['name']: copy.deepcopy(r) for r in rows if r['name'] in roster_names(day)}
    for name in roster_names():
        override = saved['overrides'].get(day + ':' + name)
        if not override:
            continue
        row = by_name.setdefault(name, {'name': name, 'date': day, 'shift': None})
        if 'source_schedule' not in row:
            row['source_schedule'] = {k: row.get(k) for k in ('intervals', 'day_type', 'leave_code')}
        working = override['kind'] == 'working'
        row.update(intervals=copy.deepcopy(override['intervals']) if working else [],
                   planned_minutes=sum(b-a for a,b in override['intervals']) if working else 0,
                   day_type='Regular' if working else ('OffDay' if override['kind']=='off' else 'Leave'),
                   leave_recorded=not working and override['kind'] != 'off',
                   leave_code=None if working or override['kind']=='off' else OVERRIDES[override['kind']],
                   adherence_pct=None, supervisor_override=override, assignment=override['kind'] in ASSIGNMENTS)
    return list(by_name.values())


def break_plan(saved, day, name):
    key = day + ':' + name
    if key in saved['break_dates']:
        return copy.deepcopy(saved['break_dates'][key]), 'date'
    key = str(date.fromisoformat(day).weekday()) + ':' + name
    if key in saved['break_weekdays']:
        return copy.deepcopy(saved['break_weekdays'][key]), 'weekday'
    return [], 'none'


def minute(value):
    if type(value) is int and 0 <= value <= 2880:
        return value
    if isinstance(value, str):
        try:
            h, m = map(int, value.split(':'))
            if 0 <= h < 24 and 0 <= m < 60:
                return h*60+m
        except ValueError:
            pass
    raise ValueError('Enter a valid shift/break time')


def slots(value, weekday):
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError('Provide up to eight scheduled breaks')
    result = []
    for v in value:
        reason = v.get('reason'); a, b = minute(v.get('start')), minute(v.get('end'))
        if reason not in LIMITS or not 0 < b-a <= LIMITS[reason]:
            raise ValueError('Short break is at most 15 minutes; lunch and Friday prayer are at most 30 minutes')
        if reason == 'Friday Prayer' and weekday != 4:
            raise ValueError('Friday prayer can only be scheduled on Friday')
        result.append({'reason': reason, 'start': a, 'end': b})
    result.sort(key=lambda r: r['start'])
    if any(a['end'] > b['start'] for a,b in zip(result, result[1:])):
        raise ValueError('One agent cannot have overlapping scheduled breaks')
    return result


def validate_plans(root, saved, day):
    rows = {r['name']: r for r in effective_rows(root, day, saved=saved)}
    planned = []
    for name in roster_names():
        windows, scope = break_plan(saved, day, name)
        row = rows.get(name)
        if row and not row.get('intervals'):
            continue  # Recurring breaks do not apply on leave/off days.
        for window in windows:
            if row and not (row['intervals'][0][0] <= window['start'] < window['end'] <= row['intervals'][-1][1]):
                raise ValueError(name + ': scheduled break falls outside the effective shift')
            for other, slot in planned:
                if other != name and min(slot['end'],window['end']) > max(slot['start'],window['start']):
                    raise ValueError('Break plan conflict: '+other+' and '+name+' would be on break together')
            planned.append((name, window))


def view(root, day):
    valid_day(day); saved = load(root); base, collected = base_rows(root, day)
    rows = {r['name']: r for r in effective_rows(root, day, base, saved)}
    return {'date': day, 'revision': revision(saved), 'collected_at': collected,
            'agents': [{'name': name, 'schedule': rows.get(name),
                        'override': saved['overrides'].get(day+':'+name),
                        'breaks': break_plan(saved,day,name)[0], 'break_scope': break_plan(saved,day,name)[1],
                        'eligible': bool(rows.get(name,{}).get('intervals')) and not rows.get(name,{}).get('leave_recorded',False)} for name in roster_names()],
            'history': saved['history'][-30:]}


def save(root, body):
    if not isinstance(body,dict) or body.get('name') not in roster_names():
        raise ValueError('Choose a qualifier')
    day = valid_day(body.get('date','')); name = body['name']; action = body.get('action')
    with LOCK:
        saved = load(root)
        if body.get('revision') != revision(saved):
            raise ValueError('Supervisor settings changed; reload before saving')
        if action in ('override','clear_override'):
            end = valid_day(body.get('to',day))
            count = (date.fromisoformat(end)-date.fromisoformat(day)).days
            if not 0 <= count <= 366:
                raise ValueError('Choose an override range of at most 367 days')
            kind = body.get('kind')
            if action == 'override' and kind not in OVERRIDES:
                raise ValueError('Choose annual leave, sick leave, leave, off, training, another task or working')
            intervals = []
            if kind == 'working':
                a,b = minute(body.get('start')), minute(body.get('end'))
                if b <= a: b += 1440
                if b-a > 1440: raise ValueError('Shift cannot exceed 24 hours')
                intervals = [[a,b]]
            for i in range(count+1):
                d = (date.fromisoformat(day)+timedelta(days=i)).isoformat(); key=d+':'+name
                if action == 'clear_override': saved['overrides'].pop(key,None)
                else: saved['overrides'][key]={'kind':kind,'intervals':intervals,'at':datetime.now(DUBAI).isoformat()}
                # Availability edits take precedence over break templates, even
                # when the restored vendor shift has a different time window.
        elif action in ('breaks','clear_breaks'):
            scope = body.get('scope','date')
            if scope not in ('date','weekday'): raise ValueError('Choose this date or weekly recurrence')
            target = 'break_dates' if scope=='date' else 'break_weekdays'
            key = (day if scope=='date' else str(date.fromisoformat(day).weekday()))+':'+name
            if action=='clear_breaks': saved[target].pop(key,None)
            else: saved[target][key]=slots(body.get('breaks'),date.fromisoformat(day).weekday())
            # Weekly edits are checked against every cached occurrence, with
            # daily exceptions winning. A supervisor cannot schedule two breaks
            # together by editing a different weekday's first occurrence.
            dates = {day}
            if scope == 'weekday':
                for path in (Path(root)/'schedules').glob('????-??.json'):
                    dates.update(r['date'] for r in json.loads(path.read_text(encoding='utf-8'))['days'] if date.fromisoformat(r['date']).weekday()==date.fromisoformat(day).weekday())
            for d in dates: validate_plans(root,saved,d)
        else:
            raise ValueError('Unknown supervisor action')
        saved['history'].append({'at':datetime.now(DUBAI).isoformat(),'date':day,'to':body.get('to',day),'name':name,'action':action,'kind':body.get('kind'),'scope':body.get('scope')})
        path=Path(root)/'schedules'/'supervisor.json';path.parent.mkdir(parents=True,exist_ok=True)
        from state_io import write as durable_write
        durable_write(path,saved)
    return view(root,day)
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
