import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from presence import merge, overlap, apply, verified_intervals
from test_pilot import TestDirectory


class PresenceTests(unittest.TestCase):
    def test_union_does_not_double_count_overlap_or_bridge_logout(self):
        self.assertEqual(merge([[480, 600], [500, 620], [660, 720]]), [[480, 620], [660, 720]])
        self.assertEqual(overlap([[480, 620], [660, 720]], [[480, 720]]), 200)

    def test_verified_absence_is_zero_but_missing_evidence_is_unknown(self):
        shift = {'name': 'Neha Singh', 'planned_minutes': 240, 'intervals': [[480, 720]], 'adherence_pct': None}
        self.assertEqual(apply(shift, {'Neha Singh': []})['adherence_pct'], 0)
        self.assertIsNone(apply(shift, {})['adherence_pct'])

    def test_leave_unknown_denominator_not_scored(self):
        shift = {'name': 'Neha Singh', 'planned_minutes': None, 'intervals': [], 'adherence_pct': None}
        self.assertIsNone(apply(shift, {'Neha Singh': [[480, 720]]})['adherence_pct'])

    def test_report_reconciliation_rejects_unexplained_session_gap(self):
        t = TestDirectory(); self.addCleanup(t.cleanup); p = Path(t.name)
        (p/'brightpattern-aux.csv').write_text('Agent,Activity Label,Entry Date,End Date,Session ID\nNeha Singh,Ready,01-10-26 08:00,01-10-26 12:00,a\nNeha Singh,Ready,01-10-26 14:00,01-10-26 18:00,b\n', encoding='utf-8')
        header = 'date_dubai,Agent,Login Duration,session_count,First Login,Last Logout\n'
        (p/'brightpattern-login_logout.csv').write_text(header+'01-10-26,Neha Singh,08:00:00,2,08:00,18:00\n', encoding='utf-8')
        actual, message = verified_intervals(p, '2026-10-01')
        self.assertEqual(actual['Neha Singh'], [[480, 720], [840, 1080]])
        (p/'brightpattern-login_logout.csv').write_text(header+'01-10-26,Neha Singh,10:00:00,2,08:00,18:00\n', encoding='utf-8')
        actual, message = verified_intervals(p, '2026-10-01')
        self.assertIsNone(actual['Neha Singh'])
