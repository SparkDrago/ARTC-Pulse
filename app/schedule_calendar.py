"""Monthly roster with reconciled login evidence, independent of analytics focus."""
import json
from datetime import date
from pathlib import Path
from native_reports import AGENTS
from presence import verified_intervals, apply


def month_view(root, month):
    first = date.fromisoformat(month + '-01')
    if first.strftime('%Y-%m') != month:
        raise ValueError('Choose a month in YYYY-MM format')
    root = Path(root)
    path = root / 'schedules' / (month + '.json')
    source = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'days':[], 'collected_at':None}
    from supervisor import load, effective_rows
    saved = load(root)
    dates = {r['date'] for r in source['days']}
    dates.update(k.split(':')[0] for k in saved['overrides'] if k.startswith(month))
    from shift_activity import day_view, policy
    rows=[]
    for day in sorted(dates):
        roster=effective_rows(root,day,[r for r in source['days'] if r['date']==day],saved)
        attendance=verified_intervals(root/'source-reports'/day,day)[0]
        audit=day_view(root,day,roster,attendance)
        for result in audit['agents']:
            if result['name'] not in {r['name'] for r in roster}: continue
            if result['attendance_state']=='Unverified login intervals':
                folder=root/'source-reports'/day
                result['attendance_state']=('Awaiting Login/Logout report' if not (folder/'brightpattern-login_logout.csv').exists()
                    else 'Awaiting AUX report' if not (folder/'brightpattern-aux.csv').exists() else 'Login records do not reconcile')
            rows.append(result)
    return {'month':month,'state':'available' if rows else 'unavailable','agents':list(roster_names()),'days':rows,
            'collected_at':source['collected_at'],'note':source.get('note',''),'policy':policy(),
            # Roster diagnostics: registry people GreytHR did not list, with spelling suggestions.
            'roster_missing':source.get('missing_agents',[]),'roster_suggestions':source.get('name_suggestions',{}),
            'roster_employees_scanned':source.get('source_employee_count'),'roster_leave_shapes':source.get('leave_shapes',[])}
from rosters import names as roster_names, aliases as roster_aliases, logins as roster_logins
