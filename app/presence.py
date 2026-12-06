"""Minute-level login adherence reconciled against BrightPattern session totals."""
from datetime import datetime
from native_reports import read_csv, AGENTS, ALIASES, number
from source_clients import DUBAI


def merge(intervals):
    result = []
    for a, b in sorted(intervals):
        if b <= a:
            continue
        if result and a <= result[-1][1]:
            result[-1][1] = max(result[-1][1], b)
        else:
            result.append([a, b])
    return result


def overlap(actual, planned):
    return sum(max(0, min(b, d) - max(a, c))
               for a, b in merge(actual) for c, d in merge(planned))


def duration(value):
    try:
        h, m, s = value.strip().split(':')
        h, m, s = int(h), int(m), float(s)
        if h < 0 or not 0 <= m < 60 or not 0 <= s < 60:
            return None
        return h * 60 + m + s / 60
    except (ValueError, AttributeError):
        return None


def verified_intervals(folder, day):
    aux, login = folder / 'brightpattern-aux.csv', folder / 'brightpattern-login_logout.csv'
    if not aux.exists() or not login.exists():
        return {}, 'AUX and Login/Logout reports required'
    start = datetime.fromisoformat(day).replace(tzinfo=DUBAI)
    groups = {}
    for r in read_csv(aux, {'Agent', 'Activity Label', 'Entry Date', 'End Date', 'Session ID'}):
        name = roster_aliases().get(r['Agent'], r['Agent'])
        # Call activity IDs are interaction sessions, not login sessions.
        if name not in roster_names() or r['Activity Label'] not in ('Ready', 'Not Ready', 'SUPERVISION'):
            continue
        if not r['Session ID']:
            return {}, 'AUX session identity is missing'
        a = datetime.strptime(r['Entry Date'], '%d-%m-%y %H:%M').replace(tzinfo=DUBAI)
        b = datetime.strptime(r['End Date'], '%d-%m-%y %H:%M').replace(tzinfo=DUBAI)
        if b < a:
            return {}, 'AUX interval ends before it starts'
        key = name, r['Session ID']
        v = groups.setdefault(key, [a, b])
        v[0], v[1] = min(v[0], a), max(v[1], b)
    rows = read_csv(login, {'date_dubai', 'Agent', 'Login Duration', 'session_count', 'First Login', 'Last Logout'})
    result, seen = {}, set()
    for r in rows:
        name = roster_aliases().get(r['Agent'], r['Agent'])
        if name not in roster_names():
            continue
        if datetime.strptime(r['date_dubai'], '%d-%m-%y').date().isoformat() != day:
            return {}, 'Login/Logout report has a different business date'
        if name in seen:
            return {}, 'Login/Logout has duplicate daily agent summaries'
        seen.add(name)
        intervals = [[(a-start).total_seconds()/60, (b-start).total_seconds()/60]
                     for (n, key), (a, b) in groups.items() if n == name]
        count, total = number(r['session_count']), duration(r['Login Duration'])
        if count != len(intervals) or total is None or not intervals:
            result[name] = None
            continue
        joined = merge(intervals)
        # The CSV timestamps omit seconds. Reconcile boundaries and session
        # count before reporting minute-level schedule coverage.
        span = sum(b-a for a, b in joined)
        first = datetime.strptime(day+' '+r['First Login'], '%Y-%m-%d %H:%M').replace(tzinfo=DUBAI)
        last = datetime.strptime(day+' '+r['Last Logout'], '%Y-%m-%d %H:%M').replace(tzinfo=DUBAI)
        if last < first:
            from datetime import timedelta
            last += timedelta(days=1)
        if abs(span-total) > 2*count or abs(joined[0][0]-(first-start).total_seconds()/60) > 1 or abs(joined[-1][1]-(last-start).total_seconds()/60) > 1:
            result[name] = None
        else:
            result[name] = joined
    for name in roster_names():
        if name not in seen:
            result[name] = None if any(n == name for n, key in groups) else []
    return result, 'AUX session intervals reconciled with Login/Logout; minute precision'


def apply(schedule, intervals):
    result = dict(schedule)
    actual = intervals.get(schedule['name'])
    planned = schedule['planned_minutes']
    if actual is None:
        result['attendance_state'] = 'Unverified login intervals'
        return result
    result['attendance_state'] = 'Logged in' if actual else 'No login recorded'
    result['actual_first'] = actual[0][0] if actual else None
    result['actual_last'] = actual[-1][1] if actual else None
    if not planned or not schedule['intervals']:
        return result
    result['adherence_minutes'] = overlap(actual, schedule['intervals'])
    result['adherence_pct'] = result['adherence_minutes'] / planned * 100
    result['late_minutes'] = max(0, actual[0][0]-schedule['intervals'][0][0]) if actual else None
    result['early_minutes'] = max(0, schedule['intervals'][-1][1]-actual[-1][1]) if actual else None
    return result
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
