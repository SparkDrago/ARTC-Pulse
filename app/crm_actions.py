"""Conservative outbound/CRM correlations. Customer numbers stay out of API responses."""
import argparse
import hashlib
import hmac
import json
import re
import secrets
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from crm import rules
from native_reports import AGENTS, ALIASES, read_csv
from source_clients import DUBAI


def normalize_phone(value):
    if isinstance(value,str) and re.fullmatch(r'hmac:[a-f0-9]{64}',value):return value
    raw = str(value or '').strip()
    if not re.fullmatch(r'[+\d\s().-]+', raw):
        return None
    digits = re.sub(r'\D', '', raw)
    if digits.startswith('00'):
        digits = digits[2:]
    if digits.startswith('971') and len(digits) == 12:
        return digits
    if digits.startswith('0') and len(digits) in (9, 10):
        return '971' + digits[1:]
    if len(digits) == 9 and digits.startswith('5'):
        return '971' + digits
    return digits if len(digits) >= 8 else None


def key(root):
    path = Path(root) / 'crm' / 'correlation.key'
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(secrets.token_bytes(32))
    return path.read_bytes()


def phone_token(value, secret):
    if isinstance(value,str) and re.fullmatch(r'hmac:[a-f0-9]{64}',value):return value[5:]
    phone = normalize_phone(value)
    return hmac.new(secret, phone.encode(), hashlib.sha256).hexdigest() if phone else None


def query(start, end, offset=0):
    owners = ','.join("'" + v + "'" for v in rules()['owner_ids'].values())
    # Latest edits only; this is explicitly not a complete activity history.
    return ("select id, Modified_By, Modified_Time, Phone, Mobile from Leads where "
            f"(Modified_By in ({owners}) and Modified_Time between "
            f"'{start}T00:00:00+04:00' and '{end}T23:59:59+04:00') order by id asc limit {int(offset)}, 2000")


def save(root, payload, start, end):
    if payload.get('info', {}).get('more_records') is not False or not isinstance(payload.get('data'), list):
        raise ValueError('Lead activity snapshot must be complete before saving')
    secret = key(root)
    owners = {v: n for n, v in rules()['owner_ids'].items()}
    rows = []
    seen = set()
    allocation_edits = set()
    uncertain_allocation_windows = []
    for path in list((Path(root)/'fair-play').glob('????-??-??.json'))+list((Path(root)/'fair-play'/'runs').glob('*.json'))+list((Path(root)/'fair-play'/'scheduled').glob('*.json')):
        run=json.loads(path.read_text(encoding='utf-8'))
        for item in run.get('results',[]):
            if item.get('success') and item.get('modified'):
                allocation_edits.add((item['id'],datetime.fromisoformat(item['modified']).astimezone(DUBAI).isoformat()))
            elif item.get('success') and run.get('started_at') and run.get('finished_at'):
                uncertain_allocation_windows.append((item['id'],datetime.fromisoformat(run['started_at']).astimezone(DUBAI),datetime.fromisoformat(run['finished_at']).astimezone(DUBAI)))
    for r in payload['data']:
        ident = r.get('id')
        editor = (r.get('Modified_By') or {}).get('id')
        if not ident or ident in seen or editor not in owners:
            raise ValueError('Unexpected lead editor or duplicate record')
        dt = datetime.fromisoformat(r['Modified_Time']).astimezone(DUBAI)
        if not start <= dt.date().isoformat() <= end:
            raise ValueError('Lead action outside requested period')
        seen.add(ident)
        if (ident,dt.isoformat()) in allocation_edits:
            continue  # Automatic owner changes are not qualifier activity.
        if any(lead==ident and a<=dt<=b for lead,a,b in uncertain_allocation_windows):
            continue  # A timestamp-omitting owner response cannot earn qualification credit.
        rows.append({'lead': hmac.new(secret, ident.encode(), hashlib.sha256).hexdigest(),
                     'name': owners[editor], 'at': dt.isoformat(),
                     'phones': sorted({t for value in (r.get('Phone'), r.get('Mobile')) if (t := phone_token(value, secret))})})
    result = {'from': start, 'to': end, 'as_of': datetime.now(timezone.utc).isoformat(), 'rows': rows}
    p = Path(root) / 'crm' / 'actions.json'
    from state_io import write as durable_write
    durable_write(p,result)
    return {'count': len(rows), 'from': start, 'to': end}


def attribute_outbound(records, aux_rows, reporting_names=None, reporting_aliases=None):
    reporting_names=AGENTS if reporting_names is None else reporting_names
    reporting_aliases=ALIASES if reporting_aliases is None else reporting_aliases
    events = []
    for r in aux_rows:
        name = reporting_aliases.get(r.get('Agent'), r.get('Agent'))
        phone = normalize_phone(r.get('detail'))
        if name not in reporting_names or r.get('Activity Label') != 'Outbound Call' or not phone:
            continue
        at = datetime.strptime(r['Entry Date'], '%d-%m-%y %H:%M').replace(tzinfo=DUBAI)
        events.append((name, phone, at))
    for r in records:
        if r['kind'] != 'Outbound':
            continue
        phone = normalize_phone(r['destination'])
        # Minute-resolution AUX evidence: unique qualifier + exact number,
        # within 60 seconds of the first leg's timestamp.
        names = {name for name, number, at in events if number == phone and abs((at-r['first_dt']).total_seconds()) <= 60}
        if len(names) == 1:
            r['agents'] = sorted(names)
            r['attribution'] = 'AUX phone/start match'


def correlate(root, records, days):
    path = Path(root) / 'crm' / 'actions.json'
    if not path.exists():
        return {'state': 'unavailable', 'matched_calls': None, 'agents': []}
    data = json.loads(path.read_text(encoding='utf-8'))
    secret = key(root)
    known = [d for d in days if data['from'] <= d <= data['to']]
    if not known:
        return {'state':'unavailable','as_of':data['as_of'],'covered_days':0,'requested_days':len(days),'matched_calls':None,'agents':[],
                'note':'Zoho lead activity has not been collected for these dates. The saved snapshot covers '+data['from']+' through '+data['to']+'.'}
    edits = []
    for row in data['rows']:
        dt = datetime.fromisoformat(row['at'])
        if dt.date().isoformat() in days:
            edits.append((row, dt))
    matched = set()
    leads = set()
    by_agent = Counter()
    for r in records:
        if r['kind'] != 'Outbound' or len(r['agents']) != 1:
            continue
        token = phone_token(r['destination'], secret)
        candidates = {row['lead'] for row, at in edits if token and token in row['phones'] and row['name'] == r['agents'][0] and at.date() == r['dt'].date() and 0 <= (at-r['first_dt']).total_seconds() <= 900}
        # More than one CRM lead is ambiguous; don't assign a match.
        if len(candidates) == 1:
            matched.add(r['id']);leads.update(candidates);by_agent[r['agents'][0]] += 1
    outbound = [r for r in records if r['kind'] == 'Outbound' and r['date'] in known]
    return {'state': 'available', 'as_of': data['as_of'], 'covered_days': len(known), 'requested_days': len(days),
            'lead_edits': len(edits), 'matched_calls': len(matched), 'matched_leads': len(leads),
            'outbound_calls': len(outbound), 'attributed_outbound': sum(bool(r['agents']) for r in outbound),
            'agents': [{'name': name, 'matched_calls': by_agent[name]} for name in AGENTS],
            'note': 'Possible qualification calls: same customer number and qualifier, followed by a lead edit within 15 minutes on the same Dubai day. Ambiguous leads are excluded. Latest lead edits only; this is a correlation, not proof of qualification or complete activity history.'}


if __name__ == '__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['query','save']);p.add_argument('--from',dest='start',required=True);p.add_argument('--to',dest='end',required=True);p.add_argument('--root',default=str(Path(__file__).resolve().parents[1]/'data'));a=p.parse_args()
    print(json.dumps(query(a.start,a.end) if a.action=='query' else save(a.root,json.load(sys.stdin),a.start,a.end)))
