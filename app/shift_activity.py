"""Qualifier AUX timelines and locally reviewed break exceptions; no contact data."""
import hashlib
import re
import json
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from native_reports import AGENTS, ALIASES, read_csv, number
from presence import merge, overlap, verified_intervals, apply
from source_clients import DUBAI
import supervisor

BASE = Path(__file__).resolve().parent
REVIEW_LOCK = threading.RLock()
REASONS = {'First Login', 'Logout Pending', 'Break', 'Lunch', 'Friday Prayer',
           'Personal', 'Chats', 'Training', 'Coaching', 'Outbound Task',
           'Missed Call', 'Technical Issues'}
LABELS = {'Ready', 'Not Ready', 'Inbound Call', 'Outbound Call', 'Internal Call', 'SUPERVISION'}
REASON_ALIASES = {'short break': 'Break', 'long break': 'Lunch', 'lunch/long break': 'Lunch'}


def policy():
    return json.loads((BASE / 'break-rules.json').read_text(encoding='utf-8'))


def intersect(a, b):
    return merge([[max(x, u), min(y, v)] for x, y in merge(a) for u, v in merge(b)
                  if min(y, v) > max(x, u)])


def minutes(intervals):
    return sum(b - a for a, b in merge(intervals))


def identity(*values):
    return hashlib.sha256(json.dumps(values, separators=(',', ':')).encode()).hexdigest()[:32]


def read_reviews(root):
    path = Path(root) / 'schedules' / 'activity-reviews.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'decisions': {}, 'history': []}


def roster_rows(root, day):
    return supervisor.effective_rows(root, day)


def activities(root, day, stop=1440):
    """Keep state reasons only; call details and session identifiers never leave here."""
    start = datetime.fromisoformat(day).replace(tzinfo=DUBAI)
    rules = policy()
    result, seen, files = [], set(), []
    for offset in (-1, 0, 1):
        source_day = (start + timedelta(days=offset)).date().isoformat()
        path = Path(root) / 'source-reports' / source_day / 'brightpattern-aux.csv'
        if not path.exists():
            continue
        files.append(source_day)
        for r in read_csv(path, {'Agent', 'Activity Label', 'Entry Date', 'End Date', 'Duration Sec'}):
            name = roster_aliases().get(r['Agent'], r['Agent'])
            if name not in roster_names():
                continue
            a, b = [datetime.strptime(r[k], '%d-%m-%y %H:%M').replace(tzinfo=DUBAI)
                    for k in ('Entry Date', 'End Date')]
            seconds = number(r['Duration Sec'])
            if b < a or seconds is None:
                raise ValueError('AUX activity has invalid timing; day review is unavailable')
            a, b = [(v - start).total_seconds() / 60 for v in (a, b)]
            if b < 0 or a >= stop or (b == 0 and a < 0):
                continue
            label = r['Activity Label'] if r['Activity Label'] in LABELS else 'Other AUX'
            raw_reason = r.get('detail', '').strip()
            reason = REASON_ALIASES.get(raw_reason.casefold(), raw_reason)
            reason = reason if label == 'Not Ready' and reason in REASONS else ('Other reason' if label == 'Not Ready' else '')
            ident = identity(name, a, b, label, reason, seconds, r.get('Session ID', ''))
            if ident in seen:
                continue
            seen.add(ident)
            kind = 'call' if label.endswith('Call') else ('break' if reason in rules['concurrent_break_reasons'] else 'aux')
            result.append({'id': ident, 'name': name, 'start': a, 'end': b,
                           'activity': label, 'reason': reason, 'kind': kind,
                           'label': reason if label == 'Not Ready' else label,
                           'recorded_seconds': seconds, 'source_ids': [ident], 'source_rows': 1})
    # Adjacent fragments of one Not Ready reason form one continuous activity;
    # a split export must not restart a break allowance. Ready interruptions remain.
    merged, calls = [], [r for r in result if r['kind'] == 'call']
    for name in roster_names():
        states = sorted([r for r in result if r['name'] == name and r['kind'] != 'call'], key=lambda r: (r['start'], r['end'], r['id']))
        group = []
        for r in states:
            if (group and r['activity'] == 'Not Ready' and group[-1]['activity'] == r['activity']
                    and group[-1]['reason'] == r['reason'] and group[-1]['end'] == r['start']):
                v = group[-1]
                v['end'] = r['end']; v['recorded_seconds'] += r['recorded_seconds']
                v['source_ids'] += r['source_ids']; v['source_rows'] += 1
                v['id'] = identity(*sorted(v['source_ids']))
            else:
                group.append(dict(r))
        merged += group
    return sorted(merged + calls, key=lambda r: (r['start'], r['name'], r['end'])), files


def overlap_windows(events, plans, rules):
    fragments = []
    for e in events:
        if e['reason'] in rules['concurrent_break_reasons']:
            for a, b in intersect([[e['start'], e['end']]], plans.get(e['name'], [])):
                fragments.append((a, b, e))
    points = sorted({v for a, b, e in fragments for v in (a, b)})
    result = []
    for a, b in zip(points, points[1:]):
        active = {e['id']: e for x, y, e in fragments if x < b and y > a}
        names = sorted({e['name'] for e in active.values()}, key=roster_names().index)
        if len(names) <= rules['max_concurrent']:
            continue
        ids = sorted(active)
        if result and result[-1]['end'] == a and result[-1]['event_ids'] == ids:
            result[-1]['end'] = b
        else:
            result.append({'start': a, 'end': b, 'names': names, 'event_ids': ids})
    for w in result:
        w['id'] = identity('overlap', w['start'], w['end'], w['event_ids'])
        w['minutes'] = w['end'] - w['start']
        involved = [e for e in events if e['id'] in w['event_ids']]
        # Minute-resolution ties cannot establish which qualifier went first.
        first_by_name = {n: min(e['start'] for e in involved if e['name']==n) for n in w['names']}
        first = min(first_by_name.values())
        earliest = [n for n,v in first_by_name.items() if v==first]
        w['flagged_names'] = [n for n,v in first_by_name.items() if v>first] if len(earliest)==1 else []
        w['attribution'] = 'later starter' if len(earliest)==1 else 'simultaneous start: supervisor review required'
    return result


def day_view(root, day, roster=None, attendance=None):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError('Choose a date in YYYY-MM-DD format')
    root = Path(root); rules = policy(); decisions = read_reviews(root)['decisions']
    saved = supervisor.load(root)
    roster = roster_rows(root, day) if roster is None else supervisor.effective_rows(root,day,roster,saved)
    by_name = {r['name']: r for r in roster}
    folder = root / 'source-reports' / day
    if attendance is None:
        attendance = verified_intervals(folder, day)[0]
    plans = {n: by_name.get(n, {}).get('intervals', []) for n in roster_names()}
    stop = max([1440] + [b for v in plans.values() for a, b in v])
    events, files = activities(root, day, stop)
    aux_available = (folder / 'brightpattern-aux.csv').exists()
    historical = day < datetime.now(DUBAI).date().isoformat()
    windows = overlap_windows(events, plans, rules)
    for w in windows:
        scheduled=[]
        for e in events:
            slots,_=supervisor.break_plan(saved,day,e['name'])
            if e['id'] in w['event_ids'] and any(s['reason']==e['reason'] and s['start']<=e['start']<e['end']<=s['end'] for s in slots):
                scheduled.append(e['name'])
        w['flagged_names']=[n for n in w['flagged_names'] if n not in scheduled]
        if scheduled and not w['flagged_names']:
            w['attribution']='Scheduled break protected; review the unscheduled overlap'
    penalties = {n: [] for n in roster_names()}
    excess_breaks = {n: [] for n in roster_names()}
    concurrent_breaks = {n: [] for n in roster_names()}
    for w in windows:
        w['decision'] = decisions.get(day + ':' + w['id'], {}).get('decision', 'unreviewed')
    for e in events:
        a, b = e['start'], e['end']; reason = e['reason']
        effective = intersect([[a, b]], plans[e['name']])
        e['within_shift'] = bool(effective) or any(x <= a < y for x, y in plans[e['name']])
        e['shift_minutes'] = minutes(effective)
        e['reviewable'] = e['activity'] == 'Not Ready'
        decision = decisions.get(day + ':' + e['id'], {})
        e['decision'] = decision.get('decision', 'unreviewed')
        e['reviewed_at'] = decision.get('at')
        e['requires_approval'] = reason in rules['requires_approval']
        issues, bad, excess_bad, concurrent_bad = [], [], [], []
        slots, scope = supervisor.break_plan(saved,day,e['name'])
        e['scheduled_breaks'] = slots
        e['schedule_match'] = None
        if reason in rules['limits_minutes'] and slots:
            e['schedule_match'] = any(s['reason']==reason and s['start']<=a<b<=s['end'] for s in slots)
            if not e['schedule_match']:
                issues.append('Break outside its supervisor-scheduled window'); bad.append([a,b])
        if e['requires_approval']:
            issues.append('Supervisor approval required'); bad.append([a, b])
        limit = rules['limits_minutes'].get(reason)
        e['limit_minutes'] = limit
        if limit is not None and e['recorded_seconds'] > limit * 60:
            excess = e['recorded_seconds'] / 60 - limit
            issues.append(f'Over {limit}-minute allowance by {excess:.1f} min')
            # Locate excess at the end of the minute-resolution source interval.
            excess_bad.append([max(a, b - excess), b])
            bad += excess_bad
        activity_date = date.fromisoformat(day) + timedelta(days=int(a // 1440))
        if reason == rules['friday_only'] and activity_date.weekday() != 4:
            issues.append('Friday prayer recorded outside Friday'); bad.append([a, b])
        related = [w for w in windows if e['id'] in w['event_ids'] and (e['name'] in w['flagged_names'] or (w['decision']=='unauthorized' and w['attribution'].startswith('simultaneous'))) and w['decision'] != 'approved' and e['schedule_match'] is not True]
        if related:
            issues.append('Later starter during an overlapping break')
            concurrent_bad = [[w['start'], w['end']] for w in related]
            bad += concurrent_bad
        if e['decision'] == 'approved':
            bad = []; excess_bad = []; concurrent_bad = []; status = 'Approved exception'
        elif e['decision'] == 'unauthorized':
            bad = [[a, b]]; status = 'Marked unauthorized'
        elif e['requires_approval']:
            status = 'Needs supervisor approval'
        elif issues:
            status = 'Rule exception'
        else:
            status = 'Scheduled · automatically authorized' if e['schedule_match'] else ('Within rules' if reason in rules['limits_minutes'] else 'Recorded activity')
        if e['decision']=='unreviewed' and e['schedule_match'] is False:
            status = 'Outside schedule · unauthorized'
        e['status'] = status; e['issues'] = issues
        e['flagged_minutes'] = minutes(intersect(bad, plans[e['name']]))
        penalties[e['name']] += bad
        excess_breaks[e['name']] += excess_bad
        concurrent_breaks[e['name']] += concurrent_bad
        del e['source_ids']
    rows = []
    for name in roster_names():
        s = by_name.get(name)
        r = apply(s, attendance) if s else {'name': name, 'date': day, 'intervals': [], 'planned_minutes': None,
                                         'attendance_state': 'Roster unavailable', 'adherence_pct': None}
        selected = [e for e in events if e['name'] == name]
        r['aux_available'] = aux_available
        r['activity_count'] = len(selected) if aux_available else None
        r['call_activities'] = sum(e['kind'] == 'call' and e['within_shift'] for e in selected) if aux_available else None
        r['break_minutes'] = minutes(intersect([[e['start'], e['end']] for e in selected if e['kind'] == 'break'], plans[name])) if aux_available else None
        r['pending_approvals'] = sum(e['requires_approval'] and e['decision'] == 'unreviewed' and e['within_shift'] for e in selected) if aux_available else None
        r['exception_count'] = sum(e['flagged_minutes'] > 0 for e in selected) if aux_available else None
        r['flagged_minutes'] = minutes(intersect(penalties[name], plans[name])) if aux_available else None
        r['adjusted_adherence_pct'] = r['compliance_pct'] = r['unapproved_minutes'] = None
        r['excess_break_minutes'] = r['concurrent_break_minutes'] = None
        if historical and aux_available and r.get('adherence_pct') is not None:
            covered = r['adherence_minutes']
            bad = minutes(intersect(intersect(penalties[name], plans[name]), attendance.get(name) or []))
            r['unapproved_minutes'] = bad
            r['adjusted_adherence_pct'] = max(0, covered - bad) / r['planned_minutes'] * 100
            r['compliance_pct'] = max(0, covered - bad) / covered * 100 if covered else None
            # Components are diagnostic subsets of the penalty union, not new
            # deductions. Their intervals can overlap with each other.
            verified_shift = intersect(plans[name], attendance.get(name) or [])
            r['excess_break_minutes'] = minutes(intersect(excess_breaks[name], verified_shift))
            r['concurrent_break_minutes'] = minutes(intersect(concurrent_breaks[name], verified_shift))
        if not historical:
            for key in ('adherence_pct', 'adherence_minutes', 'actual_first', 'actual_last', 'late_minutes', 'early_minutes'):
                r.pop(key, None)
            r['attendance_state'] = 'Today · collecting' if day == datetime.now(DUBAI).date().isoformat() else 'Upcoming'
        rows.append(r)
    valid = [r for r in rows if r['adjusted_adherence_pct'] is not None]
    planned = sum(r['planned_minutes'] for r in valid)
    covered = sum(r['adherence_minutes'] for r in valid)
    bad = sum(r['unapproved_minutes'] for r in valid)
    return {'date': day, 'timezone': 'Asia/Dubai', 'state': 'available' if aux_available else 'unavailable',
            'agents': rows, 'events': events, 'overlaps': windows, 'policy': rules,
            'source_dates': files, 'historical': historical, 'supervisor':supervisor.view(root,day),
            'summary': {'adjusted_adherence_pct': (covered - bad) / planned * 100 if planned else None,
                        'login_coverage_pct': covered / planned * 100 if planned else None,
                        'unapproved_minutes': bad if valid else None,
                        'overlap_windows': len(windows), 'pending_approvals': sum(r['pending_approvals'] or 0 for r in rows)},
            'notes': ['AUX timestamps have minute precision; durations retain reported seconds. Shorter activities appear as markers.',
                      'Ready and calls can overlap and use separate tracks; their durations must not be added together.',
                      'Break, Lunch, Friday Prayer and Personal count toward the one-qualifier break limit. Chats, Training and Coaching need approval but are not break concurrency.',
                      'A planned break is automatically authorized only when its entire recorded interval fits the correct scheduled window and its duration is within the allowance. Outside-window breaks are unauthorized; manual approval can authorize an exception.',
                      'Without a break plan, duration rules still apply. Overlap time is charged to the later starter, not the first qualifier. Equal-minute starts require supervisor review and no automatic blame. Personal still requires approval.',
                      'Unapproved required activities and outside-window breaks deduct their full scheduled overlap; excessive unplanned breaks deduct excess time. Penalty intervals are united, never deducted twice.',
                      'Excess break minutes are duration beyond the break allowance; concurrent break minutes are attributable unapproved overlap. Both use verified logged-in scheduled time, can overlap, and are diagnostic components already included in unapproved minutes. Do not add them as further deductions.',
                      'Adjusted adherence = (verified logged-in scheduled minutes − unapproved minutes) ÷ scheduled minutes. Compliance uses verified logged-in scheduled minutes as its denominator.',
                      'Approving an activity authorizes its exception. Approving an overlap authorizes that window for all participants; it does not approve other duration or activity exceptions.',
                      'Scores remain unavailable for missing/unreconciled login evidence, unresolved leave, today and future dates. Supervisor decisions are saved locally and can be cleared.']}


def review(root, body):
    if not isinstance(body, dict) or body.get('decision') not in ('approved', 'unauthorized', 'clear'):
        raise ValueError('Choose approved, unauthorized or clear')
    day = body.get('date', '')
    ids = body.get('ids', [body.get('id', '')])
    if not isinstance(ids, list) or not 1 <= len(ids) <= 500 or any(not isinstance(i, str) for i in ids):
        raise ValueError('Select between 1 and 500 activities')
    ids = list(dict.fromkeys(ids))
    with REVIEW_LOCK:
        current = day_view(root, day)
        allowed = {e['id'] for e in current['events'] if e['reviewable']}
        allowed.update(w['id'] for w in current['overlaps'])
        if not set(ids).issubset(allowed):
            raise ValueError('This activity changed or is no longer present; reload the day before reviewing')
        if 'expected' in body:
            states={e['id']:e.get('decision','unreviewed') for e in current['events']+current['overlaps']}
            expected=body['expected']
            if not isinstance(expected,dict) or any(expected.get(i)!=states[i] for i in ids):
                raise ValueError('A review decision changed; reload this day before saving the batch')
        saved = read_reviews(root)
        record = {'decision': body['decision'], 'at': datetime.now(DUBAI).isoformat()}
        for ident in ids:
            key = day + ':' + ident
            if body['decision'] == 'clear':
                saved['decisions'].pop(key, None)
            else:
                saved['decisions'][key] = record
            saved['history'].append({'date': day, 'id': ident, **record})
        path = Path(root) / 'schedules' / 'activity-reviews.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        from state_io import write as durable_write
        durable_write(path,saved)
    return {'saved': True, 'count': len(ids), 'day': day_view(root, day)}


def call_number(root, day, ident):
    """Supervisor-only on-demand lookup. Never add numbers to day/Podium snapshots."""
    supervisor.valid_day(day)
    start = datetime.fromisoformat(day).replace(tzinfo=DUBAI)
    matches = set()
    for offset in (-1, 0, 1):
        path = Path(root) / 'source-reports' / (start + timedelta(days=offset)).date().isoformat() / 'brightpattern-aux.csv'
        if not path.exists():
            continue
        for r in read_csv(path, {'Agent', 'Activity Label', 'Entry Date', 'End Date', 'Duration Sec'}):
            name = roster_aliases().get(r['Agent'], r['Agent'])
            label = r['Activity Label']
            if name not in roster_names() or label not in ('Inbound Call', 'Outbound Call'):
                continue
            a, b = [(datetime.strptime(r[k], '%d-%m-%y %H:%M').replace(tzinfo=DUBAI) - start).total_seconds() / 60
                    for k in ('Entry Date', 'End Date')]
            if identity(name, a, b, label, '', number(r['Duration Sec']), r.get('Session ID', '')) != ident:
                continue
            detail = r.get('detail', '').strip()
            # Unknown free text is never shown: only a whole telephone value.
            if re.fullmatch(r'\+?[0-9 ()-]{5,28}', detail) and 5 <= len(re.sub(r'\D', '', detail)) <= 18:
                matches.add(detail)
    if len(matches) > 1:
        raise ValueError('Conflicting call numbers; inspect the source report locally')
    return {'number': next(iter(matches), None), 'message': 'Number unavailable in the collected call activity' if not matches else 'Supervisor view only'}
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
