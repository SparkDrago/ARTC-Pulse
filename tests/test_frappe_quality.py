"""Frappe quality: sign-in, report fetch, safe projection, name matching and monthly merge."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import frappe_quality as fq
from source_clients import Challenge, SourceError
from rosters import AliasMap, name_key

KNOWN = ['Neha Singh', 'Gadera Soliman', 'Ahmed Siddig', 'Arya Mohite']
ALIASES = AliasMap({name_key(n): n for n in KNOWN})


def row(**kw):
    r = {'name': 'SHQA-1', 'docstatus': 1, 'agent_name': 'Neha Singh', 'agent_email': 'neha.singh@ibtevolve.net', 'date': '2026-09-23',
         'transaction_type': 'Call', 'project_name': 'ARTC', 'overall_total_score': 86, 'total_policies_and_procedures_score': 40,
         'total_soft_skills_score': 46, 'soft_skills': 'No', 'call_answered_within_10_seconds': 'Yes', 'call_recording_link': 'https://x/?giid=SECRET',
         'quality_comments': 'private comment'}
    r.update(kw); return r


class FakeFrappe(fq.Frappe):
    def __init__(self, replies):
        super().__init__(); self.replies = list(replies); self.calls = []
    def json(self, path, form=None, headers=None):
        self.calls.append((path, form)); reply = self.replies.pop(0)
        if isinstance(reply, Exception): raise reply
        return reply


class FrappeQuality(unittest.TestCase):
    def test_login_then_check(self):
        c = FakeFrappe([{'message': 'Logged In'}, {'message': 'ali@ibtevolve.com'}])
        c.login('ali@ibtevolve.com', 'pw')
        self.assertEqual(c.calls[0], ('/api/method/login', {'usr': 'ali@ibtevolve.com', 'pwd': 'pw'}))

    def test_wrong_password_and_two_factor(self):
        with self.assertRaises(SourceError): FakeFrappe([Challenge('login', 'x')]).login('a', 'b')
        c = FakeFrappe([{'verification': {'method': 'Email'}, 'tmp_id': 't1'}])
        with self.assertRaises(Challenge) as e: c.login('a', 'b')
        self.assertEqual(e.exception.kind, 'otp')
        c.replies = [{'message': 'Logged In'}, {'message': 'a'}]; c.login('a', 'b', otp='123456')
        self.assertEqual(c.calls[1][1], {'cmd': 'login', 'otp': '123456', 'tmp_id': 't1'})

    def test_guest_session_needs_sign_in(self):
        with self.assertRaises(Challenge): FakeFrappe([{'message': 'Guest'}]).check()

    def test_report_fetch_pages_and_filters(self):
        keys = ['name', 'agent_name']
        c = FakeFrappe([{'message': {'keys': keys, 'values': [['A', 'x']] * 2}}, {'message': {'keys': keys, 'values': [['B', 'y']]}}])
        rows = c.audits('2026-09-01', '2026-09-30', page=2)
        self.assertEqual(len(rows), 3); self.assertIn('frappe.desk.reportview.get', c.calls[0][0])
        self.assertIn('ARTC', c.calls[0][0]); self.assertIn('Call', c.calls[0][0]); self.assertIn('start=2', c.calls[1][0])

    def test_projection_is_safe_and_matches_names(self):
        rows = [row(), row(name='SHQA-2', agent_name='Gadira Soliman', agent_email='gadira.soliman@x'), row(name='SHQA-3', agent_name='Hend Georgy', agent_email='hend.georgy@x'),
                row(name='SHQA-4', docstatus=0), row(name='SHQA-5', overall_total_score='bad')]
        audits, unmatched, close = fq.project(rows, ALIASES, KNOWN)
        self.assertEqual([a['name'] for a in audits], ['Neha Singh', 'Gadera Soliman'])
        self.assertEqual(unmatched, ['Hend Georgy']); self.assertEqual(close, {'Gadira Soliman': 'Gadera Soliman'})
        self.assertEqual(audits[0]['missed'], ['Tone and choice of words']); self.assertEqual(audits[0]['earned'], 86.0)
        self.assertNotIn('SECRET', str(audits)); self.assertNotIn('private comment', str(audits))

    def test_merge_replaces_only_the_month(self):
        old = {'audits': [{'id': 'A', 'date': '2026-08-30'}, {'id': 'B', 'date': '2026-09-02'}]}
        merged = fq.merge(old, [{'id': 'C', 'date': '2026-09-10'}], '2026-09-01', '2026-09-30')
        self.assertEqual([a['id'] for a in merged['audits']], ['A', 'C']); self.assertTrue(merged['verified'])

    def test_month_span(self):
        self.assertEqual(fq.month_span('2026-02-14'), ('2026-02-01', '2026-02-28'))


if __name__ == '__main__':
    unittest.main()
