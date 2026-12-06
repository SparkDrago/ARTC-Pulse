"""Source-grounded agent performance trends and reviewable duty target flags.

No customer identifiers, raw call IDs, messages or contact details are returned.
Missing and incomplete evidence remains unknown rather than becoming a zero.
"""
import hashlib
import json
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import operations_policy
import rosters
import shift_activity
import supervisor
from analytics import call_records, dates, stamp
from crm_actions import attribute_outbound, normalize_phone
from native_reports import number, read_csv
from podium import quality
from presence import merge, overlap, verified_intervals
from source_clients import DUBAI, SourceError
from twixor_report import read_export

VOICE_FIELDS = {'callId', 'start_time', 'caller_phone_type', 'callee_phone_type', 'talk_time', 'queue_time'}
AUX_FIELDS = {'Agent', 'Activity Label', 'Entry Date', 'End Date', 'Duration Sec', 'detail'}
BREAK_REASONS = {'Break', 'Lunch', 'Friday Prayer', 'Personal'}
SUM_FIELDS = ('inbound_calls', 'outbound_calls', 'internal_calls', 'outbound_answered',
              'outbound_shift_calls', 'productive_outbound_seconds', 'scheduled_seconds',
              'break_seconds', 'unauthorized_break_seconds', 'unauthorized_break_events',
              'break_allowance_seconds', 'break_excess_seconds', 'outbound_target', 'target_shortfall')


def coverage_catalog(root):
    """Small role-safe date inventory; this does not assert per-agent coverage."""
    result = []
    for folder in sorted((Path(root) / 'source-reports').glob('????-??-??')):
        try:
            operations_policy.valid_day(folder.name)
        except ValueError:
            continue
        result.append({'date': folder.name,
                       'voice': (folder / 'brightpattern-surveys.csv').exists(),
                       'aux': (folder / 'brightpattern-aux.csv').exists(),
                       'login_logout': (folder / 'brightpattern-login_logout.csv').exists(),
                       'chat_closed': (folder / 'twixor-closed.xlsx').exists(),
                       'chat': all((folder / ('twixor-' + state + '.xlsx')).exists() for state in ('closed', 'missed'))})
    return {'dates': result, 'voice_dates': [r['date'] for r in result if r['voice']],
            'chat_dates': [r['date'] for r in result if r['chat_closed']],
            'any_dates': [r['date'] for r in result if r['voice'] or r['chat_closed']],
            'note': 'Synced source dates; individual agent attribution can still be incomplete.'}


def seconds_union(intervals):
    return sum(b - a for a, b in merge(intervals)) * 60


def inside(at, day, windows):
    minute = (at - datetime.fromisoformat(day).replace(tzinfo=DUBAI)).total_seconds() / 60
    return any(a <= minute < b for a, b in windows)


def intersect(a, b):
    return shift_activity.intersect(a, b)


def outbound_time(records, aux, name, day, windows):
    """Match real Outbound Call activity; never count generic Outbound Task AUX.

    AUX has minute-resolution bounds and a seconds duration. A matched interval
    starts at its observed minute and is capped by both bounds and source seconds.
    Unioning these clipped intervals prevents duplicate legs/activity overlap.
    """
    matching = []
    for row in aux:
        if row.get('Activity Label') != 'Outbound Call' or rosters.aliases('aux', day).get(row.get('Agent')) != name:
            continue
        phone = normalize_phone(row.get('detail'))
        duration = number(row.get('Duration Sec'))
        if not phone or duration is None:
            continue
        a = datetime.strptime(row['Entry Date'], '%d-%m-%y %H:%M').replace(tzinfo=DUBAI)
        b = datetime.strptime(row['End Date'], '%d-%m-%y %H:%M').replace(tzinfo=DUBAI)
        if b < a:
            raise ValueError('Invalid outbound activity interval')
        origin = datetime.fromisoformat(day).replace(tzinfo=DUBAI)
        left = (a - origin).total_seconds() / 60
        right = min((b - origin).total_seconds() / 60, left + duration / 60)
        matching.append((phone, a, [left, right]))
    timed, intervals = 0, []
    for record in records:
        hits = [window for phone, at, window in matching
                if normalize_phone(record.get('destination')) == phone
                and abs((at - record['first_dt']).total_seconds()) <= 60]
        # Repeated identical export rows are harmless, but conflicting windows
        # cannot establish an exact interval for one call.
        distinct = {tuple(window) for window in hits}
        if len(distinct) == 1:
            timed += 1
            intervals += intersect([list(next(iter(distinct)))], windows)
    return {'seconds': seconds_union(intervals), 'timed_calls': timed,
            'complete': timed == len(records), 'precision': 'Minute-resolution AUX bounds; reported seconds cap'}


def break_evidence(view, name, windows, attendance):
    """Reconstruct existing break-rule intervals, then union all deductions.

    Daily allowance excess is separately descriptive; it is not a second league
    deduction and does not overturn an explicitly approved exception.
    """
    events = [e for e in view['events'] if e['name'] == name and e.get('reason') in BREAK_REASONS]
    penalties, all_breaks, bad_events = [], [], set()
    verified = intersect(windows, attendance or [])
    for event in events:
        a, b = event['start'], event['end']
        all_breaks.append([a, b])
        if event.get('decision') == 'approved':
            continue
        bad = []
        if event.get('decision') == 'unauthorized' or event.get('schedule_match') is False or event.get('requires_approval'):
            bad.append([a, b])
        limit = event.get('limit_minutes')
        if limit is not None and event.get('recorded_seconds', 0) > limit * 60:
            bad.append([max(a, b - (event['recorded_seconds'] / 60 - limit)), b])
        if event['reason'] == 'Friday Prayer' and (date.fromisoformat(view['date']) + timedelta(days=int(a // 1440))).weekday() != 4:
            bad.append([a, b])
        for window in view['overlaps']:
            relevant = event['id'] in window['event_ids'] and (
                name in window['flagged_names'] or window.get('decision') == 'unauthorized'
                and window.get('attribution', '').startswith('simultaneous'))
            if relevant and window.get('decision') != 'approved' and event.get('schedule_match') is not True:
                bad.append([window['start'], window['end']])
        if intersect(bad, verified):
            bad_events.add(event['id'])
        penalties += bad
    return {'break_seconds': seconds_union(intersect(all_breaks, windows)),
            'unauthorized_break_seconds': seconds_union(intersect(penalties, verified)),
            'unauthorized_break_events': len(bad_events)}


def _chat_rows(path, day):
    source = read_export(path, 'CLOSED')
    if any(stamp(r['Closed Date']).date().isoformat() != day for r in source):
        raise ValueError('Chat export has a different completion date')
    grouped = defaultdict(list)
    for row in source:
        # Transient keyed/cloud-token identity only; fingerprints never leave.
        if not row.get('Customer Phone Number') or not row.get('Started Date'):
            continue
        grouped[(row['Customer Phone Number'], row['Started Date'], row.get('Channel Type'))].append(row)
    result = defaultdict(list)
    for rows in grouped.values():
        names = {rosters.aliases('chat', day).get(r.get('Agent')) for r in rows}
        if len(names) != 1 or None in names:
            continue
        latest = max(rows, key=lambda r: stamp(r['Closed Date']))
        rating = number(str(latest.get('Rating', '')).split(' ')[0])
        if rating is not None and 1 <= rating <= 5:
            result[next(iter(names))].append(rating)
    return result


def day_evidence(root, day, people, saved, audits, today):
    folder = Path(root) / 'source-reports' / day
    roster = {r['name']: r for r in supervisor.effective_rows(root, day)}
    calls, aux, voice_ok, aux_ok, chat_ok = [], [], False, False, False
    issues = []
    try:
        if (folder / 'brightpattern-aux.csv').exists():
            aux = read_csv(folder / 'brightpattern-aux.csv', AUX_FIELDS)
            aux_ok = True
        if (folder / 'brightpattern-surveys.csv').exists():
            calls = call_records(read_csv(folder / 'brightpattern-surveys.csv', VOICE_FIELDS))
            if any(c['date'] != day for c in calls):
                raise ValueError('Voice report date mismatch')
            if aux_ok:
                attribute_outbound(calls, aux, rosters.names(day), rosters.aliases('aux', day))
            voice_ok = True
    except (ValueError, KeyError, TypeError, SourceError):
        calls, voice_ok = [], False
        issues.append('Voice/AUX evidence needs source validation; no zero substituted.')
    attendance, attendance_note = {}, 'Login evidence unavailable'
    activity = None
    try:
        attendance, attendance_note = verified_intervals(folder, day)
        if aux_ok:
            activity = shift_activity.day_view(root, day, list(roster.values()), attendance)
    except (ValueError, KeyError, TypeError, SourceError):
        issues.append('Shift activity evidence needs validation.')
    chat_ratings = {}
    try:
        if (folder / 'twixor-closed.xlsx').exists():
            chat_ratings = _chat_rows(folder / 'twixor-closed.xlsx', day)
            chat_ok = True
    except (ValueError, KeyError, TypeError, SourceError):
        issues.append('Chat evidence needs source validation.')
    outbound = [c for c in calls if c['kind'] == 'Outbound']
    all_attributed = voice_ok and aux_ok and all(len(c['agents']) == 1 for c in outbound)
    rows = {}
    for person in people:
        name = person['name']
        in_roster = person['from'] <= day and (not person.get('through') or day <= person['through'])
        schedule = roster.get(name)
        windows = (schedule or {}).get('intervals', [])
        plan = (schedule or {}).get('planned_minutes')
        schedule_ok = bool(in_roster and schedule is not None and plan is not None and not (schedule.get('leave_recorded') and windows))
        working = schedule_ok and bool(plan and windows) and not schedule.get('leave_recorded', False) and schedule.get('day_type') not in ('OffDay', 'RestDay', 'Holiday', 'Leave')
        supported = {key: rosters.source_supported(root, day, name, key) for key in ('voice', 'aux', 'login_logout')}
        attributed = [c for c in calls if len(c['agents']) == 1 and c['agents'][0] == name]
        out = [c for c in attributed if c['kind'] == 'Outbound']
        in_shift = [c for c in out if inside(c['first_dt'], day, windows)] if working else []
        try:
            timed = outbound_time(in_shift, aux, name, day, windows) if aux_ok and working else None
        except (ValueError, KeyError, TypeError):
            timed = None
            issues.append('Outbound activity timing needs source validation.')
        login_ok = day < today and supported['login_logout'] and attendance.get(name) is not None and (folder / 'brightpattern-login_logout.csv').exists()
        voice_known = voice_ok and supported['voice'] and in_roster
        duty = operations_policy.duty(root, name, day, saved)
        allowance = operations_policy.break_allowance(root, name, day, saved)
        activity_row = next((r for r in activity['agents'] if r['name'] == name), {}) if activity else {}
        break_data = break_evidence(activity, name, windows, attendance.get(name)) if activity and working and supported['aux'] else {}
        ratings = [c['csat'] for c in attributed if c['csat'] is not None] if voice_known else []
        qa = [r['score'] for r in audits if r['name'] == name and r['date'] == day]
        daytime_complete = all(0 <= a < b <= 1440 for a, b in windows)
        target_known = bool(duty and working and day < today and voice_known and aux_ok and supported['aux'] and all_attributed and login_ok and daytime_complete)
        target_state = 'not_assigned' if not duty else 'not_working' if schedule_ok and not working else 'met' if target_known and len(in_shift) >= duty['target'] else 'shortfall' if target_known else 'awaiting_evidence'
        limitations = list(issues)
        if not schedule_ok:
            limitations.append('Working shift unavailable or unresolved; target and shift productivity are not scored.')
        if not login_ok:
            limitations.append(attendance_note)
        if not all_attributed:
            limitations.append('Not all outbound calls have a unique verified agent attribution; target shortfall checks are paused.')
        if timed and not timed['complete']:
            limitations.append('Some attributed outbound calls have no unique timed AUX match; productive duration remains unknown.')
        if allowance['seconds'] is None:
            limitations.append(allowance['basis'])
        if duty and not daytime_complete:
            limitations.append('An overnight shift needs cross-date report reconciliation; target shortfall notifications are paused.')
        if not in_roster:
            limitations.append('Date is outside this identity’s reporting history.')
        rows[name] = {
            'date': day, 'inbound_calls': sum(c['kind'] == 'Inbound' for c in attributed) if voice_known else None,
            'outbound_calls': len(out) if voice_known else None,
            'internal_calls': sum(c['kind'] == 'Internal' for c in attributed) if voice_known else None,
            'outbound_answered': sum(c['answered'] for c in out) if voice_known else None,
            'outbound_shift_calls': len(in_shift) if voice_known and working else None,
            'productive_outbound_seconds': timed['seconds'] if timed and timed['complete'] and voice_known and login_ok and all_attributed and daytime_complete else None,
            'observed_productive_outbound_seconds': timed['seconds'] if timed else None,
            'productive_outbound_timed_calls': timed['timed_calls'] if timed else None,
            'outbound_productivity_pct': timed['seconds'] / (plan * 60) * 100 if timed and timed['complete'] and voice_known and login_ok and all_attributed and daytime_complete and plan else None,
            'scheduled_seconds': plan * 60 if schedule_ok else None,
            'adherence_pct': activity_row.get('adherence_pct') if login_ok else None,
            'adjusted_adherence_pct': activity_row.get('adjusted_adherence_pct') if login_ok else None,
            'break_seconds': break_data.get('break_seconds'),
            'unauthorized_break_seconds': break_data.get('unauthorized_break_seconds') if login_ok else None,
            'unauthorized_break_events': break_data.get('unauthorized_break_events') if login_ok else None,
            'break_allowance_seconds': allowance['seconds'] if working else None,
            'break_allowance_basis': allowance['basis'],
            'break_excess_seconds': max(0, break_data['break_seconds'] - allowance['seconds']) if 'break_seconds' in break_data and allowance['seconds'] is not None else None,
            'voice_csat': statistics.mean(ratings) if ratings else None, 'voice_csat_samples': len(ratings) if voice_known else None,
            'chat_csat': statistics.mean(chat_ratings.get(name, [])) if chat_ratings.get(name) else None,
            'chat_csat_samples': len(chat_ratings.get(name, [])) if chat_ok else None,
            'qa_pct': statistics.mean(qa) if qa else None, 'qa_audits': len(qa),
            'outbound_target': duty['target'] if duty and working else None, 'duty': duty,
            'target_state': target_state, 'target_shortfall': max(0, duty['target'] - len(in_shift)) if target_known else None,
            'outbound_target_completion_pct': len(in_shift) / duty['target'] * 100 if target_known and duty['target'] else None,
            'coverage': {'voice': voice_known, 'aux': aux_ok and supported['aux'] and in_roster, 'login': bool(login_ok and in_roster),
                         'attribution': bool(all_attributed), 'schedule': schedule_ok, 'chat': chat_ok},
            'limitations': list(dict.fromkeys(limitations))}
    return rows


def aggregate(rows, period):
    """Sum observed values with coverage counts; never interpolate missing days."""
    result = {'period': period, 'from': rows[0]['date'], 'to': rows[-1]['date'], 'days': len(rows), 'known_days': {}}
    for key in SUM_FIELDS:
        values = [r[key] for r in rows if r.get(key) is not None]
        result[key] = sum(values) if values else None
        result['known_days'][key] = len(values)
    for key, sample in (('voice_csat', 'voice_csat_samples'), ('chat_csat', 'chat_csat_samples'), ('qa_pct', 'qa_audits')):
        known = [r for r in rows if r.get(key) is not None and r.get(sample)]
        count = sum(r[sample] for r in known)
        result[key] = sum(r[key] * r[sample] for r in known) / count if count else None
        result[sample] = sum(r.get(sample) or 0 for r in rows)
    for key in ('adherence_pct', 'adjusted_adherence_pct'):
        known = [r for r in rows if r.get(key) is not None and r.get('scheduled_seconds')]
        plan = sum(r['scheduled_seconds'] for r in known)
        result[key] = sum(r[key] * r['scheduled_seconds'] for r in known) / plan if plan else None
        result['known_days'][key] = len(known)
    timed = [r for r in rows if r.get('productive_outbound_seconds') is not None and r.get('scheduled_seconds')]
    planned = sum(r['scheduled_seconds'] for r in timed)
    result['outbound_productivity_pct'] = sum(r['productive_outbound_seconds'] for r in timed) / planned * 100 if planned else None
    result['known_days']['outbound_productivity_pct'] = len(timed)
    checked = [r for r in rows if r.get('target_shortfall') is not None and r.get('outbound_target')]
    target = sum(r['outbound_target'] for r in checked)
    result['outbound_target_completion_pct'] = sum(r['outbound_shift_calls'] for r in checked) / target * 100 if target else None
    result['known_days']['outbound_target_completion_pct'] = len(checked)
    result['target_state'] = 'shortfall' if any(r['target_state'] == 'shortfall' for r in rows) else 'awaiting_evidence' if any(r['target_state'] == 'awaiting_evidence' for r in rows) else 'met' if any(r['target_state'] == 'met' for r in rows) else 'not_working' if any(r['target_state'] == 'not_working' for r in rows) else 'not_assigned'
    result['coverage'] = {k: {'known': sum(bool(r['coverage'][k]) for r in rows), 'requested': len(rows)} for k in rows[0]['coverage']}
    result['limitations'] = list(dict.fromkeys(note for r in rows for note in r['limitations']))
    result['partial'] = any(v['known'] < v['requested'] for k, v in result['coverage'].items() if k in ('voice', 'aux', 'login', 'schedule'))
    return result


def report(root, start, end, names=None, comparison='day'):
    period = dates(start, end)
    if comparison not in ('day', 'month'):
        raise ValueError('Choose day or month comparison')
    people = rosters.members(root, start=start, end=end)
    if names is not None:
        if not isinstance(names, list) or not 1 <= len(names) <= 50 or any(not isinstance(n, str) for n in names):
            raise ValueError('Choose between one and 50 reporting identities')
        known = {r['name'] for r in people}
        if not set(names) <= known:
            raise ValueError('A selected identity has no reporting history in this period')
        people = [r for r in people if r['name'] in names]
    today = datetime.now(DUBAI).date().isoformat()
    saved = operations_policy.load(root)
    with rosters.scope(root, 'all', start, end):
        audits, qa_note = quality(root)
        daily = {d: day_evidence(root, d, people, saved, audits, today) for d in period}
    agents = []
    for person in people:
        rows = [daily[d][person['name']] for d in period]
        grouped = defaultdict(list)
        for row in rows:
            grouped[row['date'][:7] if comparison == 'month' else row['date']].append(row)
        agents.append({'name': person['name'], 'group': person['group'], 'active': person.get('active', True),
                       'days': rows, 'periods': [aggregate(v, k) for k, v in sorted(grouped.items())],
                       'summary': aggregate(rows, start + ' to ' + end)})
    catalog = coverage_catalog(root)
    return {'from': start, 'to': end, 'timezone': 'Asia/Dubai', 'comparison': comparison, 'agents': agents,
            'available_dates': catalog['any_dates'], 'coverage_catalog': catalog, 'qa_note': qa_note,
            'operations_hours': operations_policy.hours(root),
            'definitions': ['Call directions use deduplicated BrightPattern call IDs and unique agent attribution. Unattributed calls are excluded from personal totals.',
                            'Outbound shift calls count attempts whose first observed leg starts inside the verified effective shift; answered calls are separate.',
                            'Productive outbound duration is the union of uniquely matched Outbound Call AUX intervals, clipped to schedule and capped by reported seconds. Generic Outbound Task time is excluded. Minute-resolution timing is approximate; overlap is never added twice.',
                            'Unauthorized break time follows existing reviewed interval rules, clipped to verified login and schedule. Daily allowance excess is a separate diagnostic and never a second league deduction.',
                            'Friday 02:00:00 entitlement requires supervisor confirmation. Unknown entitlement stays unknown; names are never used to infer gender.',
                            'CSAT uses valid 1–5 ratings and explicit sample counts. QA uses verified Frappe audits; critical failures score zero. Missing evidence is unavailable.',
                            'Partial period sums describe only known dates; coverage and known-day counts accompany them. No missing date is filled with a zero.',
                            'Temporary outbound duties do not move the reporting roster or remove chat access. Target flags support supervisor review; they do not make employment or coaching decisions.']}


def notifications(root, today=None):
    current = date.fromisoformat(today) if today else datetime.now(DUBAI).date()
    day = (current - timedelta(days=1)).isoformat()
    active = {r['name'] for r in rosters.active_members(root)}
    result = report(root, day, day)
    items = []
    for agent in result['agents']:
        row = agent['days'][0]
        if agent['name'] not in active or row['target_state'] != 'shortfall':
            continue
        key = 'outbound-target:' + day + ':' + rosters.stable_id(agent['name'])
        items.append({'id': hashlib.sha256(key.encode()).hexdigest()[:24], 'kind': 'outbound_target',
                      'severity': 'review', 'name': agent['name'], 'date': day,
                      'title': agent['name'] + ' · yesterday’s outbound target',
                      'message': f"{row['outbound_shift_calls']} of {row['outbound_target']} calls during the verified shift; {row['target_shortfall']} below the reviewed target.",
                      'count': row['outbound_shift_calls'], 'target': row['outbound_target'],
                      'shortfall': row['target_shortfall'], 'href': '/#performance',
                      'note': 'Review lead availability or a dated target override before taking action.'})
    return {'date': day, 'items': items, 'checked_at': datetime.now(DUBAI).isoformat(),
            'awaiting_evidence': sum(a['days'][0]['target_state'] == 'awaiting_evidence' for a in result['agents'] if a['name'] in active),
            'note': 'Only complete uniquely attributable yesterday shifts can raise target shortfall notifications.'}
