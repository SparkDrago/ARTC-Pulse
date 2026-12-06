import csv
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from analytics import call_records,apply_recovery,voice_summary,report,stamp
import test_analytics as helpers
from test_pilot import TestDirectory


class RecoveryTests(unittest.TestCase):
    def row(self,**kw):
        return helpers.AnalyticsTests().row(**kw)

    def write(self,root,day,rows):
        folder=Path(root)/'source-reports'/day
        folder.mkdir(parents=True,exist_ok=True)
        with (folder/'brightpattern-surveys.csv').open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(self.row()))
            writer.writeheader();writer.writerows(rows)

    def test_next_day_attempt_can_match_original_destination_without_answer(self):
        rows=[self.row(start_time='10/10/26 6:00:00 PM GST'),self.row(callId='b',start_time='10/11/26 9:00:00 AM GST',from_phone='another-number',original_destination_phone='test-a')]
        calls=call_records(rows)
        self.assertTrue(calls[0]['recovered'])
        self.assertFalse(calls[1]['answered'])

    def test_equal_time_or_later_outbound_is_not_inbound_recovery(self):
        calls=call_records([self.row(),self.row(callId='b'),self.row(callId='c',start_time='10/10/26 9:00:00 AM GST',caller_phone_type='INTERNAL',callee_phone_type='EXTERNAL')])
        self.assertFalse(any(r['recovered'] for r in calls))

    def test_missing_next_day_is_pending_and_excluded_from_percentage(self):
        calls=call_records([self.row()])
        apply_recovery(calls,covered_days={'2026-10-10'},observed_until=stamp('2026-10-12T00:00:00+04:00'))
        s=voice_summary(calls)
        self.assertEqual(s['recovery_pending'],1)
        self.assertEqual(s['not_recovered'],0)
        self.assertIsNone(s['recovery_pct'])

    def test_current_window_remains_pending_even_with_partial_next_day_file(self):
        calls=call_records([self.row()])
        apply_recovery(calls,covered_days={'2026-10-10','2026-10-11'},observed_until=stamp('2026-10-11T07:59:59+04:00'))
        self.assertEqual(calls[0]['recovery_state'],'pending')
        apply_recovery(calls,covered_days={'2026-10-10','2026-10-11'},observed_until=stamp('2026-10-11T08:00:00+04:00'))
        self.assertEqual(calls[0]['recovery_state'],'not_recovered')

    def test_known_recovery_resolves_without_waiting_for_full_window(self):
        calls=call_records([self.row(),self.row(callId='b',start_time='10/10/26 9:00:00 AM GST')])
        apply_recovery(calls,covered_days={'2026-10-10'},observed_until=stamp('2026-10-10T10:00:00+04:00'))
        s=voice_summary(calls)
        self.assertEqual((s['recovered'],s['recovery_pending'],s['recovery_resolved'],s['recovery_pct']),(1,1,1,100))

    def test_report_checks_next_day_outside_range_without_counting_its_calls(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        self.write(t.name,'2020-01-01',[self.row(start_time='01/01/20 6:00:00 PM GST')])
        self.write(t.name,'2020-01-02',[self.row(callId='b',start_time='01/02/20 9:00:00 AM GST')])
        r=report(t.name,'2020-01-01','2020-01-01')
        self.assertEqual((r['voice']['transactions'],r['voice']['recovered']),(1,1))
        self.assertEqual(r['days'][0]['voice']['recovered'],1)
        self.assertEqual(len(r['coverage']),1)

    def test_nonconsecutive_focus_reads_unselected_next_day(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        self.write(t.name,'2020-01-01',[self.row(start_time='01/01/20 8:00:00 AM GST')])
        self.write(t.name,'2020-01-02',[self.row(callId='b',start_time='01/02/20 8:00:00 AM GST')])
        r=report(t.name,'2020-01-01','2020-01-03',['2020-01-01','2020-01-03'])
        self.assertEqual(r['voice']['recovered'],1)
        self.assertEqual(r['voice']['transactions'],1)
        self.assertIsNone(r['days'][1]['voice'])

    def test_next_day_evidence_must_match_collection_date(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        self.write(t.name,'2020-01-01',[self.row(start_time='01/01/20 8:00:00 AM GST')])
        self.write(t.name,'2020-01-02',[self.row(callId='b',start_time='01/03/20 8:00:00 AM GST')])
        with self.assertRaisesRegex(ValueError,'Recovery evidence date'):
            report(t.name,'2020-01-01','2020-01-01')
