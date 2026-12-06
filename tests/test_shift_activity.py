import csv
import json
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from shift_activity import day_view, review, overlap_windows, policy
from schedule_calendar import month_view
from native_reports import AGENTS
from test_pilot import TestDirectory


class ShiftActivityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TestDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.day='2026-10-09';self.names=['Neha Singh','Taufeeq Ahmed']

    def fixture(self, events, names=None, intervals=None, day=None):
        day=day or self.day;names=names or ['Neha Singh'];intervals=intervals or [[480,1080]]
        s=self.root/'schedules';s.mkdir(exist_ok=True)
        roster=[dict(name=n,date=day,shift='SECRET-CODE',intervals=intervals,planned_minutes=sum(b-a for a,b in intervals),day_type='Regular',leave_recorded=False,adherence_pct=None) for n in names]
        (s/(day[:7]+'.json')).write_text(json.dumps({'collected_at':day+'T00:00:00+04:00','days':roster}),encoding='utf-8')
        folder=self.root/'source-reports'/day;folder.mkdir(parents=True,exist_ok=True)
        fields=['Agent','Activity Label','Entry Date','End Date','Duration Sec','detail','Session ID']
        origin=datetime.fromisoformat(day)
        def stamp(m):return (origin+timedelta(minutes=m)).strftime('%d-%m-%y %H:%M')
        rows=[]
        for n in names:
            rows.append(dict(zip(fields,[n,'Ready',stamp(intervals[0][0]),stamp(intervals[-1][1]),(intervals[-1][1]-intervals[0][0])*60,'','session-private-'+n])))
        for n,a,b,reason,seconds in events:
            rows.append(dict(zip(fields,[n,'Not Ready',stamp(a),stamp(b),seconds,reason,'session-private-'+n])))
        with (folder/'brightpattern-aux.csv').open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fields);w.writeheader();w.writerows(rows)
        fields=['date_dubai','Agent','Login Duration','session_count','First Login','Last Logout']
        with (folder/'brightpattern-login_logout.csv').open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fields);w.writeheader()
            for n in names:
                span=intervals[-1][1]-intervals[0][0]
                w.writerow(dict(zip(fields,[origin.strftime('%d-%m-%y'),n,f'{span//60:02d}:{span%60:02d}:00',1,stamp(intervals[0][0])[-5:],stamp(intervals[-1][1])[-5:]])))
        return folder

    def score(self,r,name='Neha Singh'):
        return next(a for a in r['agents'] if a['name']==name)

    def event(self,r,reason):
        return next(e for e in r['events'] if e['reason']==reason)

    def test_exact_short_lunch_and_friday_limits_are_allowed(self):
        self.fixture([('Neha Singh',540,555,'Break',900),('Neha Singh',720,750,'Lunch',1800),('Neha Singh',780,810,'Friday Prayer',1800)])
        r=day_view(self.root,self.day)
        self.assertEqual(self.score(r)['adjusted_adherence_pct'],100)
        self.assertEqual(self.score(r)['unapproved_minutes'],0)

    def test_excess_deducted_using_reported_seconds(self):
        self.fixture([('Neha Singh',540,555,'Break',901),('Neha Singh',720,760,'Lunch',2400)])
        s=self.score(day_view(self.root,self.day))
        self.assertAlmostEqual(s['unapproved_minutes'],10+1/60)
        self.assertEqual(s['adherence_pct'],100)
        self.assertLess(s['adjusted_adherence_pct'],100)

    def test_all_required_reasons_start_unapproved(self):
        self.fixture([('Neha Singh',540+i*20,550+i*20,reason,600) for i,reason in enumerate(['Personal','Chats','Training','Coaching'])])
        s=self.score(day_view(self.root,self.day))
        self.assertEqual(s['pending_approvals'],4);self.assertEqual(s['unapproved_minutes'],40)

    def test_manual_approval_rejection_and_clear_recalculate_and_audit(self):
        self.fixture([('Neha Singh',540,560,'Personal',1200)])
        e=self.event(day_view(self.root,self.day),'Personal');body={'date':self.day,'id':e['id']}
        approved=review(self.root,{**body,'decision':'approved'})['day']
        self.assertEqual(self.score(approved)['adjusted_adherence_pct'],100)
        self.assertEqual(self.score(approved)['pending_approvals'],0)
        rejected=review(self.root,{**body,'decision':'unauthorized'})['day']
        self.assertEqual(self.score(rejected)['unapproved_minutes'],20)
        cleared=review(self.root,{**body,'decision':'clear'})['day']
        self.assertEqual(self.score(cleared)['pending_approvals'],1)
        self.assertEqual(len(json.loads((self.root/'schedules/activity-reviews.json').read_text())['history']),3)

    def test_overlap_penalizes_only_later_starter(self):
        self.fixture([('Neha Singh',540,555,'Break',900),('Taufeeq Ahmed',550,565,'Break',900)],self.names)
        r=day_view(self.root,self.day)
        self.assertEqual(len(r['overlaps']),1);self.assertEqual(r['overlaps'][0]['minutes'],5)
        self.assertEqual(self.score(r,'Neha Singh')['unapproved_minutes'],0)
        self.assertEqual(self.score(r,'Taufeeq Ahmed')['unapproved_minutes'],5)

    def test_touching_boundaries_are_not_overlapping(self):
        self.fixture([('Neha Singh',540,555,'Break',900),('Taufeeq Ahmed',555,570,'Break',900)],self.names)
        self.assertFalse(day_view(self.root,self.day)['overlaps'])

    def test_overlapping_records_for_same_person_count_one_person(self):
        events=[{'id':'a','name':'Neha Singh','reason':'Break','start':540,'end':555},
                {'id':'b','name':'Neha Singh','reason':'Lunch','start':545,'end':575}]
        self.assertFalse(overlap_windows(events,{'Neha Singh':[[480,1080]]},policy()))

    def test_approved_overlap_does_not_approve_other_exceptions(self):
        self.fixture([('Neha Singh',540,560,'Personal',1200),('Taufeeq Ahmed',550,565,'Break',900)],self.names)
        w=day_view(self.root,self.day)['overlaps'][0]
        r=review(self.root,{'date':self.day,'id':w['id'],'decision':'approved'})['day']
        self.assertEqual(self.score(r)['unapproved_minutes'],20)
        self.assertEqual(self.score(r,'Taufeeq Ahmed')['unapproved_minutes'],0)

    def test_overrun_and_overlap_union_is_not_deducted_twice(self):
        self.fixture([('Neha Singh',540,570,'Break',1800),('Taufeeq Ahmed',555,570,'Break',900)],self.names)
        r=day_view(self.root,self.day)
        self.assertEqual(self.score(r)['unapproved_minutes'],15)

    def test_adjacent_break_fragments_do_not_restart_allowance(self):
        self.fixture([('Neha Singh',540,555,'Break',900),('Neha Singh',555,570,'Break',900)])
        r=day_view(self.root,self.day);e=self.event(r,'Break')
        self.assertEqual(e['source_rows'],2);self.assertEqual(e['recorded_seconds'],1800)
        self.assertEqual(self.score(r)['unapproved_minutes'],15)

    def test_calls_and_private_details_are_sanitized_and_other_agents_excluded(self):
        p=self.fixture([])/'brightpattern-aux.csv'
        with p.open('a',encoding='utf-8') as f:
            f.write('Neha Singh,Outbound Call,09-10-26 09:00,09-10-26 09:10,600,+971500000000,private-call-session\n')
            f.write('Sales Closer,Not Ready,09-10-26 09:00,09-10-26 09:10,600,Personal,private-sales-session\n')
            f.write('Neha Singh,Not Ready,09-10-26 10:00,09-10-26 10:10,600,Customer private note,session-private-Neha Singh\n')
        r=day_view(self.root,self.day);s=json.dumps(r)
        for private in ['+971500000000','private-call-session','private-sales-session','Sales Closer','Customer private note']:
            self.assertNotIn(private,s)
        self.assertEqual(self.score(r)['call_activities'],1)
        self.assertEqual(self.score(r)['adherence_pct'],100)

    def test_missing_aux_and_conflicting_login_never_create_score(self):
        folder=self.fixture([('Neha Singh',540,560,'Personal',1200)])
        path=folder/'brightpattern-login_logout.csv'
        path.write_text(path.read_text().replace('10:00:00','09:00:00'))
        self.assertIsNone(self.score(day_view(self.root,self.day))['adjusted_adherence_pct'])
        (folder/'brightpattern-aux.csv').unlink()
        r=day_view(self.root,self.day);self.assertEqual(r['state'],'unavailable')
        self.assertIsNone(self.score(r)['unapproved_minutes'])

    def test_future_is_unscored(self):
        self.fixture([('Neha Singh',540,560,'Personal',1200)],day='2099-10-09')
        r=self.score(day_view(self.root,'2099-10-09'))
        self.assertEqual(r['attendance_state'],'Upcoming');self.assertIsNone(r['adjusted_adherence_pct'])

    def test_friday_prayer_on_other_day_requires_exception(self):
        self.fixture([('Neha Singh',540,570,'Friday Prayer',1800)],day='2026-10-08')
        r=day_view(self.root,'2026-10-08');self.assertEqual(self.score(r)['unapproved_minutes'],30)
        e=self.event(r,'Friday Prayer')
        approved=review(self.root,{'date':'2026-10-08','id':e['id'],'decision':'approved'})['day']
        self.assertEqual(self.score(approved)['unapproved_minutes'],0)

    def test_overnight_shift_reads_next_day_activity_without_exposing_contacts(self):
        folder=self.fixture([],intervals=[[1320,1560]])
        next_folder=folder.parent/'2026-10-10';next_folder.mkdir()
        (next_folder/'brightpattern-aux.csv').write_text('Agent,Activity Label,Entry Date,End Date,Duration Sec,detail,Session ID\nNeha Singh,Not Ready,10-10-26 00:00,10-10-26 00:20,1200,Personal,session-private-Neha Singh\n',encoding='utf-8')
        r=day_view(self.root,self.day);e=self.event(r,'Personal')
        self.assertEqual(e['start'],1440);self.assertTrue(e['within_shift'])
        self.assertEqual(self.score(r)['unapproved_minutes'],20)

    def test_invalid_or_changed_activity_cannot_be_approved(self):
        folder=self.fixture([('Neha Singh',540,555,'Break',900)]);r=day_view(self.root,self.day)
        ready=next(e for e in r['events'] if e['activity']=='Ready')
        with self.assertRaises(ValueError):review(self.root,{'date':self.day,'id':ready['id'],'decision':'approved'})
        old=self.event(r,'Break')['id'];p=folder/'brightpattern-aux.csv';p.write_text(p.read_text().replace(',900,',',901,'))
        with self.assertRaises(ValueError):review(self.root,{'date':self.day,'id':old,'decision':'approved'})
        self.assertFalse((self.root/'schedules/activity-reviews.json').exists())

    def test_duplicate_adjacent_export_rows_and_overnight_prayer_date(self):
        folder=self.fixture([('Neha Singh',1440,1470,'Friday Prayer',1800)],intervals=[[1320,1560]])
        next_folder=folder.parent/'2026-10-10';next_folder.mkdir()
        (next_folder/'brightpattern-aux.csv').write_bytes((folder/'brightpattern-aux.csv').read_bytes())
        r=day_view(self.root,self.day)
        self.assertEqual(len([e for e in r['events'] if e['reason']=='Friday Prayer']),1)
        self.assertEqual(self.score(r)['unapproved_minutes'],30)

    def test_month_calendar_gets_adjusted_metrics_and_persists_approval(self):
        self.fixture([('Neha Singh',540,560,'Coaching',1200)])
        r=month_view(self.root,'2026-10')['days'][0]
        self.assertEqual(r['unapproved_minutes'],20);self.assertEqual(r['adherence_pct'],100)
        e=self.event(day_view(self.root,self.day),'Coaching')
        review(self.root,{'date':self.day,'id':e['id'],'decision':'approved'})
        self.assertEqual(month_view(self.root,'2026-10')['days'][0]['adjusted_adherence_pct'],100)


if __name__=='__main__':unittest.main()
