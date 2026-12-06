import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from analytics import call_records,voice_summary,chat_summary,report
from twixor_report import missed_pickups
from sharing import render
import test_analytics as helpers
from test_pilot import TestDirectory


class MetricChangesTests(unittest.TestCase):
    def chat(self,**kwargs):
        r={'Started Date':'2026-10-10T05:00:00Z','Started Date(Local)':'2026-10-10 09:00:00 AM',
           'Closed Date':'2026-10-11T06:00:00Z','Missed Chat PickUp Interval':'1','Status':'CLOSED'}
        r.update(kwargs);return r

    def test_aht_minutes_preserves_per_call_denominator_and_source_seconds(self):
        make=helpers.AnalyticsTests().row
        calls=call_records([make(talk_time='60',hold_time='30',acw_time='30'),
                            make(caller_phone_type='INTERNAL',callee_phone_type='INTERNAL',talk_time='60'),
                            make(callId='b',talk_time='30',acw_time='30'),
                            make(callId='c',talk_time='0')])
        v=voice_summary(calls)
        self.assertEqual(v['aht'],120)
        self.assertEqual(v['aht_minutes'],2)
        self.assertIsNone(voice_summary([])['aht_minutes'])

    def test_positive_pickup_interval_counts_without_first_response(self):
        rows=[self.chat(),self.chat(**{'Missed Chat PickUp Interval':'0'}),self.chat(**{'Missed Chat PickUp Interval':'-1'}),
              self.chat(**{'Missed Chat PickUp Interval':''}),self.chat(**{'Missed Chat PickUp Interval':'NaN'})]
        self.assertEqual(missed_pickups(rows),{'2026-10-10':1})
        self.assertEqual(chat_summary(rows,[])['missed'],1)

    def test_never_picked_up_missed_chats_count(self):
        missed=[{'Status':'MISSED','Started Date':'2026-10-10T06:00:00Z','Started Date(Local)':'2026-10-10 10:00:00 AM','Missed Date':'2026-10-10T06:05:00Z'},
                {'Status':'MISSED','Started Date':'2026-10-10T16:00:00Z','Started Date(Local)':'2026-10-10 08:00:00 PM','Missed Date':'2026-10-10T16:05:00Z'}]
        self.assertEqual(chat_summary([self.chat()],missed)['missed'],2)  # one picked up after a miss + one in-hours never picked up

    def test_missed_duration_alias_and_clock_format(self):
        self.assertEqual(missed_pickups([self.chat(**{'Missed Chat PickUp Interval':'','Missed Duration':'00:01:30'})]),{'2026-10-10':1})

    def test_working_hours_inclusive_boundaries_noon_and_outside_hours(self):
        times=['07:59:59 AM','08:00:00 AM','12:00:00 PM','06:00:00 PM','06:00:01 PM','12:00:00 AM']
        rows=[self.chat(**{'Started Date(Local)':'2026-10-10 '+t}) for t in times]
        self.assertEqual(missed_pickups(rows),{'2026-10-10':3})

    def test_date_is_extracted_from_local_start_not_closure_and_filter_applies(self):
        r=self.chat(**{'Started Date(Local)':'2026-10-09 09:00:00 AM'})
        self.assertEqual(missed_pickups([r]),{'2026-10-09':1})
        self.assertFalse(missed_pickups([r],{'2026-10-10'}))
        self.assertEqual(missed_pickups([self.chat(**{'Started Date(Local)':'2026-10-10T09:00:00'})]),{'2026-10-10':1})

    def test_utc_fallback_converts_to_dubai_hours(self):
        r=self.chat();r.pop('Started Date(Local)')
        self.assertEqual(missed_pickups([r]),{'2026-10-10':1})
        r['Started Date']='2026-10-10T15:00:00Z'
        self.assertFalse(missed_pickups([r]))

    def test_focused_start_day_checks_later_closures_without_inflating_closed_count(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        base=Path(t.name)/'source-reports'
        for day in ['2026-10-10','2026-10-11']:
            folder=base/day;folder.mkdir(parents=True)
            for name in ['twixor-closed.xlsx','twixor-missed.xlsx']:(folder/name).touch()
        future=self.chat()
        def rows(path,status):return [future] if status=='CLOSED' and path.parent.name=='2026-10-11' else []
        with patch('analytics.read_export',side_effect=rows):
            r=report(t.name,'2026-10-10','2026-10-10')
        self.assertEqual(r['chat']['closed'],0)
        self.assertEqual(r['chat']['missed'],1)
        self.assertEqual(r['days'][0]['chat']['missed'],1)
        self.assertEqual(len(r['coverage']),1)

    def test_sharing_preview_uses_readable_sections_standard_durations_and_exclusive_backlog(self):
        make=helpers.AnalyticsTests().row
        v=voice_summary(call_records([make(talk_time='120')]))
        r={'voice':v,'chat':None,'from':'2026-10-10','to':'2026-10-10','voice_days':1,'chat_days':0,'requested_days':1,
           'coverage':[],'agents':[],'crm':{'state':'available','as_of':'2026-10-27T18:41:58+00:00','totals':{'pending':2,'overdue':3},'agents':[]}}
        text=render(r)
        self.assertIn('• AHT: 00:02:00',text);self.assertIn('*📞 Voice Performance*',text);self.assertIn('27 Oct 2026, 18:41:58 UTC',text)
        self.assertIn('• Overdue: 3 (pending excluded)',text)
