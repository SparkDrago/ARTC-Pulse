"""Reference break metrics reuse attributable penalty intervals without double scoring."""
import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import test_shift_activity as fixtures
from shift_activity import day_view, review
from source_clients import DUBAI
import supervisor


class FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        value = cls(2026, 10, 13, 12, tzinfo=DUBAI)
        return value.astimezone(tz) if tz else value.replace(tzinfo=None)


class BreakMetricComponentTests(unittest.TestCase):
    fixture = fixtures.ShiftActivityTests.fixture
    score = fixtures.ShiftActivityTests.score
    event = fixtures.ShiftActivityTests.event

    def setUp(self):
        fixtures.ShiftActivityTests.setUp(self)
        clock = patch('shift_activity.datetime', FixedDateTime)
        clock.start()
        self.addCleanup(clock.stop)

    def plan(self, name, breaks):
        return supervisor.save(self.root, {
            'date': self.day, 'name': name, 'action': 'breaks', 'breaks': breaks,
            'revision': supervisor.revision(supervisor.load(self.root))})

    def test_overrun_and_concurrency_overlap_are_components_of_one_penalty(self):
        self.fixture([('Neha Singh', 540, 570, 'Break', 1800),
                      ('Taufeeq Ahmed', 550, 580, 'Break', 1800)], self.names)
        data = day_view(self.root, self.day)
        early = self.score(data)
        later = self.score(data, 'Taufeeq Ahmed')
        self.assertEqual(early['excess_break_minutes'], 15)
        self.assertEqual(early['concurrent_break_minutes'], 0)
        self.assertEqual(later['excess_break_minutes'], 15)
        self.assertEqual(later['concurrent_break_minutes'], 20)
        self.assertEqual(later['unapproved_minutes'], 30)
        self.assertEqual(later['adjusted_adherence_pct'], 95)
        self.assertLess(later['unapproved_minutes'], later['excess_break_minutes'] + later['concurrent_break_minutes'])

    def test_each_component_unites_overlapping_source_intervals(self):
        self.fixture([('Neha Singh', 540, 580, 'Break', 2400),
                      ('Neha Singh', 545, 595, 'Lunch', 3000),
                      ('Taufeeq Ahmed', 550, 580, 'Break', 1800)], self.names)
        data = day_view(self.root, self.day)
        self.assertEqual(self.score(data)['excess_break_minutes'], 40)
        # Two Neha activities are one competing person. The overlapping
        # windows are united, so Taufeeq has 30 minutes rather than 60.
        later = self.score(data, 'Taufeeq Ahmed')
        self.assertEqual(later['concurrent_break_minutes'], 30)
        self.assertEqual(later['unapproved_minutes'], 30)

    def test_overlap_approval_preserves_overrun_and_activity_approval_clears_both(self):
        self.fixture([('Neha Singh', 540, 570, 'Break', 1800),
                      ('Taufeeq Ahmed', 550, 580, 'Break', 1800)], self.names)
        data = day_view(self.root, self.day)
        approved_overlap = review(self.root, {
            'date': self.day, 'id': data['overlaps'][0]['id'], 'decision': 'approved'})['day']
        later = self.score(approved_overlap, 'Taufeeq Ahmed')
        self.assertEqual(later['excess_break_minutes'], 15)
        self.assertEqual(later['concurrent_break_minutes'], 0)
        self.assertEqual(later['unapproved_minutes'], 15)
        activity = next(e for e in data['events'] if e['name'] == 'Taufeeq Ahmed' and e['reason'] == 'Break')
        approved_activity = review(self.root, {
            'date': self.day, 'id': activity['id'], 'decision': 'approved'})['day']
        later = self.score(approved_activity, 'Taufeeq Ahmed')
        self.assertEqual(later['excess_break_minutes'], 0)
        self.assertEqual(later['concurrent_break_minutes'], 0)
        self.assertEqual(later['unapproved_minutes'], 0)

    def test_scheduled_break_protects_later_starter_from_concurrency(self):
        self.fixture([('Neha Singh', 540, 555, 'Break', 900),
                      ('Taufeeq Ahmed', 550, 565, 'Break', 900)], self.names)
        self.plan('Taufeeq Ahmed', [{'reason': 'Break', 'start': 550, 'end': 565}])
        later = self.score(day_view(self.root, self.day), 'Taufeeq Ahmed')
        self.assertEqual(later['concurrent_break_minutes'], 0)
        self.assertEqual(later['excess_break_minutes'], 0)
        self.assertEqual(later['unapproved_minutes'], 0)

    def test_outside_window_penalty_is_not_mislabeled_duration_excess(self):
        self.fixture([('Neha Singh', 600, 630, 'Break', 1800)])
        self.plan('Neha Singh', [{'reason': 'Break', 'start': 540, 'end': 555}])
        agent = self.score(day_view(self.root, self.day))
        self.assertEqual(agent['excess_break_minutes'], 15)
        self.assertEqual(agent['concurrent_break_minutes'], 0)
        self.assertEqual(agent['unapproved_minutes'], 30)

    def test_simultaneous_start_needs_review_before_attribution(self):
        self.fixture([('Neha Singh', 540, 555, 'Break', 900),
                      ('Taufeeq Ahmed', 540, 555, 'Break', 900)], self.names)
        data = day_view(self.root, self.day)
        for name in self.names:
            self.assertEqual(self.score(data, name)['concurrent_break_minutes'], 0)
        reviewed = review(self.root, {
            'date': self.day, 'id': data['overlaps'][0]['id'], 'decision': 'unauthorized'})['day']
        for name in self.names:
            self.assertEqual(self.score(reviewed, name)['concurrent_break_minutes'], 15)
            self.assertEqual(self.score(reviewed, name)['unapproved_minutes'], 15)

    def test_components_only_count_verified_login_within_scheduled_time(self):
        self.fixture([('Neha Singh', 540, 580, 'Break', 2400),
                      ('Taufeeq Ahmed', 530, 570, 'Break', 2400)], self.names, [[480, 600]])
        attendance = {'Neha Singh': [[480, 560]], 'Taufeeq Ahmed': [[480, 600]]}
        agent = self.score(day_view(self.root, self.day, attendance=attendance))
        self.assertEqual(agent['excess_break_minutes'], 5)
        self.assertEqual(agent['concurrent_break_minutes'], 20)
        self.assertEqual(agent['unapproved_minutes'], 20)

    def test_missing_unverified_leave_today_and_future_are_unavailable(self):
        folder = self.fixture([('Neha Singh', 540, 570, 'Break', 1800)])
        for attendance in ({}, {'Neha Singh': None}):
            agent = self.score(day_view(self.root, self.day, attendance=attendance))
            for key in ('excess_break_minutes', 'concurrent_break_minutes'):
                self.assertIsNone(agent[key])
        roster_path = self.root / 'schedules' / '2026-10.json'
        roster = json.loads(roster_path.read_text(encoding='utf-8'))['days']
        roster[0].update(intervals=[], planned_minutes=0, leave_recorded=True, day_type='AL')
        agent = self.score(day_view(self.root, self.day, roster=roster, attendance={'Neha Singh': []}))
        self.assertIsNone(agent['excess_break_minutes'])
        self.assertIsNone(agent['concurrent_break_minutes'])
        (folder / 'brightpattern-aux.csv').unlink()
        agent = self.score(day_view(self.root, self.day, attendance={'Neha Singh': [[480, 1080]]}))
        self.assertIsNone(agent['excess_break_minutes'])
        self.assertIsNone(agent['concurrent_break_minutes'])
        now = datetime.now(DUBAI)
        today = now.date()
        # Freeze this actual Dubai date while evaluating both dates so a
        # midnight boundary cannot turn the first fixture historical.
        with patch('shift_activity.datetime', wraps=datetime) as current_clock:
            current_clock.now.return_value = now
            for day in (today.isoformat(), (today + timedelta(days=1)).isoformat()):
                self.fixture([('Neha Singh', 540, 570, 'Break', 1800)], day=day)
                agent = self.score(day_view(self.root, day))
                self.assertIsNone(agent['excess_break_minutes'])
                self.assertIsNone(agent['concurrent_break_minutes'])

    def test_verified_absence_with_valid_schedule_is_zero(self):
        self.fixture([('Neha Singh', 540, 570, 'Break', 1800)])
        agent = self.score(day_view(self.root, self.day, attendance={'Neha Singh': []}))
        self.assertEqual(agent['excess_break_minutes'], 0)
        self.assertEqual(agent['concurrent_break_minutes'], 0)
        self.assertEqual(agent['unapproved_minutes'], 0)
        self.assertEqual(agent['adjusted_adherence_pct'], 0)


if __name__ == '__main__':
    unittest.main()
