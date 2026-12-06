"""Reviewed operating hours, temporary duties and explicit break entitlements.

These settings affect operational displays and target checks. They never move a
reporting identity, change Twixor routing or rewrite historical league scores.
"""
import copy
import hashlib
import json
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import rosters
from source_clients import DUBAI
from state_io import write

LOCK = threading.RLock()
PATH = 'operations/policy.json'


def defaults():
    return {'version': 1, 'hours': {'start': '08:00', 'end': '18:00'},
            'outbound_target': 120, 'duties': {}, 'friday_entitlements': {},
            'break_overrides': {}, 'history': []}


def load(root):
    path = Path(root) / PATH
    value = json.loads(path.read_text(encoding='utf-8')) if path.exists() else defaults()
    for key, fallback in defaults().items():
        value.setdefault(key, copy.deepcopy(fallback))
    return value


def revision(value):
    source = {k: v for k, v in value.items() if k != 'history'}
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()[:24]


def valid_day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError('Choose a date in YYYY-MM-DD format')
    return value


def clock(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value):
        raise ValueError('Enter operating hours as HH:MM')
    h, m = map(int, value.split(':'))
    return h * 60 + m


def integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{label} must be a whole number from {minimum} to {maximum}')
    return value


def hours(root):
    value = load(root)['hours']
    return {**value, 'timezone': 'Asia/Dubai', 'start_minute': clock(value['start']),
            'end_minute': clock(value['end']), 'end_exclusive': True}


def hour_slots(root):
    """Chart buckets intersecting the configured window; no scoring mutation."""
    value = hours(root)
    return list(range(value['start_minute'] // 60, (value['end_minute'] + 59) // 60))


def duty(root, name, day, saved=None):
    valid_day(day)
    saved = load(root) if saved is None else saved
    row = rosters.find(root, name)
    if not row or not row['from'] <= day or row.get('through') and row['through'] < day:
        return None
    explicit = saved['duties'].get(day + ':' + name)
    if not explicit and row['group'] != 'outbound':
        return None
    return {'name': name, 'date': day, 'kind': 'outbound',
            'temporary': row['group'] != 'outbound',
            'target': (explicit or {}).get('target', saved['outbound_target']),
            'basis': 'Supervisor dated duty' if explicit else 'Outbound roster default',
            'reason': (explicit or {}).get('reason', ''),
            'reviewed_at': (explicit or {}).get('at'),
            'chat_eligibility_changed': False, 'roster_group_changed': False}


def break_allowance(root, name, day, saved=None):
    valid_day(day)
    saved = load(root) if saved is None else saved
    override = saved['break_overrides'].get(day + ':' + name)
    if override:
        return {'seconds': override['minutes'] * 60, 'basis': 'Supervisor dated allowance', 'reviewed': True}
    if date.fromisoformat(day).weekday() != 4:
        return {'seconds': 3600, 'basis': 'Regular-day allowance', 'reviewed': True}
    eligible = saved['friday_entitlements'].get(name)
    if eligible is None:
        return {'seconds': None, 'basis': 'Friday entitlement awaits supervisor confirmation', 'reviewed': False}
    return {'seconds': 7200 if eligible else 3600,
            'basis': 'Supervisor-confirmed Friday entitlement' if eligible else 'Supervisor-confirmed regular allowance',
            'reviewed': True}


def public(root):
    saved = load(root)
    return {**saved, 'revision': revision(saved), 'hours': hours(root),
            'agents': [{'id': r['id'], 'name': r['name'], 'group': r['group'],
                        'friday_entitlement': saved['friday_entitlements'].get(r['name'])}
                       for r in rosters.active_members(root)],
            'history': saved['history'][-50:],
            'notes': ['Temporary outbound duties preserve the permanent roster and chat access.',
                      'Operating hours control chart visibility; historical SLA definitions and league scores are unchanged.',
                      'Friday extended allowance requires explicit supervisor confirmation; no gender is inferred from a name.',
                      'Target notifications require yesterday’s complete attributable calls and a verified working shift.']}


def save(root, body, actor):
    if not isinstance(body, dict):
        raise ValueError('Provide operations settings')
    with LOCK:
        saved = load(root)
        if body.get('revision') != revision(saved):
            raise ValueError('Operations settings changed; reload before saving')
        action = body.get('action')
        at = datetime.now(DUBAI).isoformat()
        record = {'at': at, 'actor': str(actor)[:100], 'action': action}
        if action == 'hours':
            start, end = body.get('start'), body.get('end')
            if clock(end) <= clock(start):
                raise ValueError('Operating hours must end after they start on the same Dubai day')
            saved['hours'] = {'start': start, 'end': end}
            record.update(start=start, end=end)
        elif action == 'defaults':
            saved['outbound_target'] = integer(body.get('outbound_target'), 0, 2000, 'Daily outbound target')
            record['outbound_target'] = saved['outbound_target']
        else:
            name = body.get('name')
            row = rosters.find(root, name)
            if not row:
                raise ValueError('Choose a reporting identity')
            record['name'] = name
            if action == 'friday_entitlement':
                eligible = body.get('eligible')
                if eligible is not None and type(eligible) is not bool:
                    raise ValueError('Confirm, decline or leave Friday entitlement unknown')
                if eligible is not None and name not in {r['name'] for r in rosters.active_members(root)}:
                    raise ValueError('Archived or inactive agents cannot receive a new Friday entitlement. Clear the existing entitlement or restore an active current roster identity.')
                saved['friday_entitlements'][name] = eligible
                record['eligible'] = eligible
            elif action in ('duty', 'clear_duty', 'break_override', 'clear_break_override'):
                day = valid_day(body.get('date'))
                end = valid_day(body.get('to', day))
                count = (date.fromisoformat(end) - date.fromisoformat(day)).days
                if not 0 <= count <= 365:
                    raise ValueError('Choose an ordered range of up to 366 dates')
                if action == 'duty' and name not in {r['name'] for r in rosters.active_members(root)}:
                    raise ValueError('Choose an active current roster identity; archived or inactive agents cannot receive new duties')
                target = integer(body.get('target', saved['outbound_target']), 0, 2000, 'Daily outbound target') if action == 'duty' else None
                minutes = integer(body.get('minutes'), 0, 240, 'Daily break allowance') if action == 'break_override' else None
                reason = str(body.get('reason', '')).strip()
                if len(reason) > 240 or any(ord(c) < 32 for c in reason):
                    raise ValueError('Use an operational reason of up to 240 characters without line breaks')
                if action in ('duty', 'break_override') and not reason:
                    raise ValueError('Record an operational reason for this dated override')
                target_map = saved['duties' if 'duty' in action else 'break_overrides']
                for i in range(count + 1):
                    current = (date.fromisoformat(day) + timedelta(days=i)).isoformat()
                    key = current + ':' + name
                    if action.startswith('clear_'):
                        target_map.pop(key, None)
                    else:
                        target_map[key] = {'at': at, 'actor': str(actor)[:100], 'reason': reason,
                                           **({'target': target} if action == 'duty' else {'minutes': minutes})}
                record.update(date=day, to=end, target=target, minutes=minutes, reason=reason)
            else:
                raise ValueError('Unknown operations setting')
        saved['history'].append(record)
        write(Path(root) / PATH, saved)
    return {'saved': True, **public(root)}
