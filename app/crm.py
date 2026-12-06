"""Zoho aggregate snapshots. No customer records or connector credentials are stored."""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent


def rules(root=None):
    value=json.loads((BASE / 'qualifier-rules.json').read_text(encoding='utf-8'))
    if root is not None:
        import rosters
        mapped={r['name']:r['zoho_user_id'] for r in rosters.qualifier_rows(root) if r.get('zoho_user_id')}
        if mapped:
            value['agents']=list(mapped)
            value['owner_ids']=mapped
    return value


def queries(config=None,root=None,fields=None):
    config = config or rules(root)
    if root is not None and fields is not None:
        import zoho_config
        import rosters
        filters=zoho_config.settings(root)
        zoho_config.validate(filters,fields)
        active={r['name'] for r in rosters.active_members(root,'qualifiers')}
        names=[name for name in config['agents'] if name in active]
        if not names:raise ValueError('No active qualifier identities are configured in the shared registry')
        owners=','.join("'" + config['owner_ids'][name] + "'" for name in names)
        parts={kind:zoho_config.clauses(filters,fields,kind) for kind in zoho_config.SECTIONS}
        parts['overlap']=parts['pending']+parts['overdue']  # leads matching both lists count as pending only
        return {kind:'select Owner, COUNT(id) as total from Leads where '+zoho_config.group(['Owner in ('+owners+')',zoho_config.group(rows)])+' group by Owner'
            for kind,rows in parts.items()}
    owners = ','.join("'" + config['owner_ids'][name] + "'" for name in config['agents'])
    result = {}
    for kind in ('pending', 'overdue'):
        r = config[kind]
        statuses = ','.join("'" + value.replace("'", "''") + "'" for value in r['excluded_status_query_values'])
        clause = f"Lead_Status not in ({statuses})"
        if r.get('empty_field'):
            clause = f"({r['empty_field']} is null and {clause})"
        if r.get('exclude_pending'):
            pending = config['pending']
            # With the confirmed shared owner/date/status cohort, pending is
            # precisely the subset with No Answer empty. Its complement is
            # queried directly so repeated refreshes never subtract twice.
            if not same_cohort(pending,r) or r.get('nonempty_field') != pending.get('empty_field'):
                raise ValueError('Pending exclusion requires the confirmed shared date/status cohort')
            clause = f"({r['nonempty_field']} is not null and {clause})"
        result[kind] = (f"select Owner, COUNT(id) as total from Leads where "
                       f"((Owner in ({owners}) and {r['after_field']} > '{r['after_value']}') "
                       f"and {clause}) group by Owner")
    return result


def same_cohort(a,b):
    return (a.get('after_field') == b.get('after_field')
            and a.get('after_value') == b.get('after_value')
            and set(a.get('excluded_status_query_values',[])) == set(b.get('excluded_status_query_values',[])))


def project(payload, config=None,root=None):
    config = config or rules(root)
    agents = {name: {'name': name, 'pending': 0, 'overdue': 0, 'overlap': 0} for name in config['agents']}
    by_id = {value: name for name, value in config['owner_ids'].items()}
    for kind in ('pending', 'overdue', 'overlap'):
        if kind == 'overlap' and kind not in payload:continue
        response = payload.get(kind)
        if not isinstance(response, dict) or not isinstance(response.get('data'), list):
            raise ValueError(f'{kind}: expected a successful, complete Zoho aggregate response')
        if response.get('info', {}).get('more_records') is not False:
            raise ValueError(f'{kind}: incomplete aggregate response')
        seen = set()
        for row in response['data']:
            owner = row.get('Owner', {}).get('id')
            count = row.get('total')
            if owner not in by_id or owner in seen or type(count) is not int or count < 0:
                raise ValueError(f'{kind}: invalid owner or aggregate count')
            seen.add(owner)
            agents[by_id[owner]][kind] = count
    for row in agents.values():
        overlap=row.pop('overlap')
        if overlap>row['overdue']:raise ValueError('overlap: aggregate counts are inconsistent')
        row['overdue']-=overlap
    criteria={k:config[k] for k in ('pending','overdue')}
    if root is not None:
        import zoho_config
        filters=zoho_config.settings(root);summary=zoho_config.describe(filters)
        criteria={k:{'summary':summary[k],'conditions':filters['sections'][k]} for k in zoho_config.SECTIONS}
    return {'state': 'available', 'as_of': datetime.now(timezone.utc).isoformat(),
            'source': 'Connected Zoho CRM account', 'scope': 'Current qualifier backlog',
            'agents': list(agents.values()),
            'totals': {k: sum(row[k] for row in agents.values()) for k in ('pending', 'overdue')},
            'criteria': criteria,
            'pending_excluded_from_overdue': True if root is not None else bool(config['overdue'].get('exclude_pending'))}


def save(root, payload,config=None):
    result = project(payload,config,root)
    path = Path(root) / 'crm' / 'current.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    from state_io import write as durable_write
    durable_write(path,result)
    return result


def snapshot(root):
    path = Path(root) / 'crm' / 'current.json'
    if not path.exists():
        return {'state': 'unavailable', 'agents': [], 'totals': {}, 'as_of': None}
    result = json.loads(path.read_text(encoding='utf-8'))
    current_rules=rules(root)
    if current_rules['overdue'].get('exclude_pending') and not result.get('pending_excluded_from_overdue'):
        criteria=result.get('criteria',{})
        if not same_cohort(criteria.get('pending',{}),criteria.get('overdue',{})) or not criteria.get('pending',{}).get('empty_field'):
            return {'state':'unavailable','agents':[],'totals':{},'as_of':result.get('as_of'),
                    'note':'Refresh required to exclude overlapping pending leads safely.'}
        for row in result['agents']:
            if row['pending']>row['overdue']:
                return {'state':'unavailable','agents':[],'totals':{},'as_of':result.get('as_of'),
                        'note':'Refresh required: saved backlog counts cannot establish the pending overlap.'}
            row['overdue']-=row['pending']
        result['totals']['overdue']=sum(r['overdue'] for r in result['agents'])
        result['pending_excluded_from_overdue']=True
        result['criteria']['overdue']=current_rules['overdue']
    result['age_hours'] = (datetime.now(timezone.utc) - datetime.fromisoformat(result['as_of'])).total_seconds() / 3600
    result['stale'] = result['age_hours'] > 26
    return result


def operational_snapshot(root):
    """Current recipients plus a separate orphaned-backlog warning; totals stay complete."""
    import rosters
    value=snapshot(root);active={r['name'] for r in rosters.active_members(root,'qualifiers')}
    value['inactive_owners']=[r for r in value['agents'] if r['name'] not in active and r['pending']+r['overdue']>0]
    value['agents']=[r for r in value['agents'] if r['name'] in active]
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('queries', 'save'))
    parser.add_argument('--data', default=str(BASE.parent / 'data'))
    args = parser.parse_args()
    if args.action == 'queries':
        print(json.dumps(queries()))
    else:
        result = save(args.data, json.load(sys.stdin))
        print(json.dumps({'saved': True, 'as_of': result['as_of'], 'totals': result['totals']}))
