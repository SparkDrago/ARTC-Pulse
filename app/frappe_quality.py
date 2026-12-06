"""Frappe (ibtevolve.frappe.cloud) quality audits for ARTC: sign-in, fetch, and a safe projection.

Only scores, dates, agent names and the checklist items an audit marked "No" are kept.
Call recording links and free-text comments are never stored.
"""
import calendar
import json
import urllib.parse
from datetime import date, datetime
from difflib import SequenceMatcher

from source_clients import HTTP, Challenge, SourceError, DUBAI

ORIGIN = 'https://ibtevolve.frappe.cloud'
DOCTYPE = 'Shared Quality'
PROJECT = 'ARTC'
TRANSACTION = 'Call'

# Checklist questions (Yes / No) in plain words for agents. Order = how they appear in coaching.
CHECKS = [
    ('call_answered_within_10_seconds', 'Answer within 10 seconds'),
    ('follow_proper_openingbrandinggreetings_script', 'Use the opening and greeting script'),
    ('probing_skills', 'Ask the right questions'),
    ('call_handling_skills', 'Handle the call smoothly'),
    ('soft_skills', 'Tone and choice of words'),
    ('call_handled_as_per_process', 'Follow the process and solve it first time'),
    ('improper_hold_procedure', 'Use the hold procedure correctly'),
    ('incorrect_information', 'Give correct information'),
    ('captured_complete_and_correct_details_on_crm', 'Log complete, correct details in the CRM'),
    ('assigned_request_to_correct_department', 'Send the request to the right department'),
    ('call_transferred_to_ivr', 'Transfer to the survey (IVR)'),
    ('offered_further_assistance', 'Offer further help'),
    ('follow_proper_closing_and_branding_script', 'Use the closing script'),
    ('promised_call_back_failure', 'Do promised call-backs'),
    ('unprofessional_behavior', 'Stay professional'),
    ('security_and_compliance_policy_adhered', 'Follow security and compliance rules'),
]
FIELDS = ['name', 'docstatus', 'agent_name', 'agent_email', 'date', 'transaction_type', 'project_name',
          'overall_total_score', 'total_policies_and_procedures_score', 'total_soft_skills_score'] + [k for k, _ in CHECKS]


class Frappe(HTTP):
    def __init__(self, saved=None):
        super().__init__(ORIGIN, saved)
        self.challenge = (saved or {}).get('challenge', {})

    def state(self):
        return {'cookies': self.cookie_state(), 'challenge': self.challenge}

    def login(self, username, password, otp='', **_):
        if otp:
            if not self.challenge.get('tmp_id'):
                raise SourceError('Sign in before entering a verification code')
            r = self.json('/api/method/login', {'cmd': 'login', 'otp': otp, 'tmp_id': self.challenge['tmp_id']})
        else:
            try:r = self.json('/api/method/login', {'usr': username, 'pwd': password})
            except Challenge:
                raise SourceError('Frappe rejected the email or password') from None
        if isinstance(r, dict) and r.get('verification') and r.get('tmp_id'):
            self.challenge = {'tmp_id': r['tmp_id']}
            raise Challenge('otp', 'Frappe sent a verification code. Enter it to finish signing in.')
        self.challenge = {}
        self.check()

    def check(self):
        try:
            r = self.json('/api/method/frappe.auth.get_logged_user')
        except Challenge:
            raise Challenge('login', 'Enter your Frappe email and password') from None
        user = r.get('message') if isinstance(r, dict) else None
        if not user or user == 'Guest':
            raise Challenge('login', 'Enter your Frappe email and password')
        return user

    def audits(self, start, end, page=500):
        """All submitted ARTC call audits monitored between start and end (inclusive)."""
        filters = [[DOCTYPE, 'date', 'Between', [start, end]], [DOCTYPE, 'transaction_type', '=', TRANSACTION],
                   [DOCTYPE, 'docstatus', '=', 1], [DOCTYPE, 'project_name', '=', PROJECT]]
        rows, offset = [], 0
        while True:
            query = urllib.parse.urlencode({
                'doctype': DOCTYPE, 'fields': json.dumps(['`tab%s`.`%s`' % (DOCTYPE, f) for f in FIELDS]),
                'filters': json.dumps(filters), 'order_by': '`tab%s`.`date` asc' % DOCTYPE,
                'start': offset, 'page_length': page, 'view': 'Report', 'with_comment_count': 0})
            r = self.json('/api/method/frappe.desk.reportview.get?' + query)
            batch = table((r or {}).get('message'))
            rows += batch
            if len(batch) < page:
                return rows
            offset += page
            if offset > 20000:
                raise SourceError('Frappe returned more audits than expected; narrow the month')


def table(message):
    """Frappe returns {keys, values} (current) or a list of dicts / [header, *rows] (older)."""
    if isinstance(message, dict) and isinstance(message.get('keys'), list) and isinstance(message.get('values'), list):
        return [dict(zip(message['keys'], v)) for v in message['values']]
    if isinstance(message, list):
        if message and all(isinstance(r, dict) for r in message):
            return message
        if message and isinstance(message[0], list):
            return [dict(zip(message[0], v)) for v in message[1:]]
        if not message:
            return []
    raise SourceError('Frappe quality report format changed')


def month_span(day):
    d = date.fromisoformat(day)
    return d.replace(day=1).isoformat(), d.replace(day=calendar.monthrange(d.year, d.month)[1]).isoformat()


def match_name(name, email, aliases, known):
    """Registry name for an audit: exact alias, email name, or one clearly closest spelling."""
    for candidate in (name, ' '.join(str(email or '').split('@')[0].replace('.', ' ').replace('_', ' ').split())):
        hit = aliases.get(candidate) if candidate else None
        if hit:
            return hit, False
    key = ' '.join(str(name or '').split()).casefold()
    if not key:
        return None, False
    scored = sorted(((SequenceMatcher(None, key, k.casefold()).ratio(), k) for k in known), reverse=True)
    if scored and scored[0][0] >= 0.85 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08):
        return scored[0][1], True
    return None, False


def project(rows, aliases, known):
    """Safe audit records keyed to registry names; returns (audits, unmatched names, close matches)."""
    audits, unmatched, close = [], set(), {}
    for r in rows:
        try:
            ident = str(r['name']); score = float(r.get('overall_total_score'))
            day = str(r.get('date'))[:10]; date.fromisoformat(day)
        except (KeyError, TypeError, ValueError):
            continue
        if str(r.get('docstatus')) != '1' or not 0 <= score <= 100:
            continue
        name, fuzzy = match_name(r.get('agent_name'), r.get('agent_email'), aliases, known)
        if not name:
            unmatched.add(' '.join(str(r.get('agent_name') or 'Unknown').split())[:60]); continue
        if fuzzy:
            close[str(r.get('agent_name'))[:60]] = name
        missed = [label for key, label in CHECKS if str(r.get(key) or '').strip().casefold() == 'no']
        number = lambda k: (float(r[k]) if r.get(k) not in (None, '') else None)
        audits.append({'id': ident, 'name': name, 'date': day, 'earned': score, 'possible': 100.0, 'critical_failure': False,
                       'process_score': number('total_policies_and_procedures_score'), 'soft_skills_score': number('total_soft_skills_score'),
                       'missed': missed})
    return audits, sorted(unmatched), close


def merge(previous, audits, start, end):
    """Replace this month's audits, keep other months."""
    kept = [a for a in (previous or {}).get('audits', []) if isinstance(a, dict) and not start <= str(a.get('date', '')) <= end]
    combined = sorted(kept + audits, key=lambda a: (a['date'], a['id']))
    seen, unique = set(), []
    for a in combined:
        if a['id'] not in seen:
            seen.add(a['id']); unique.append(a)
    return {'source': 'frappe', 'verified': True, 'project': PROJECT, 'transaction_type': TRANSACTION,
            'collected_at': datetime.now(DUBAI).isoformat(), 'audits': unique}
