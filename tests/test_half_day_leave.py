"""GreytHR half-day leave keeps the worked session; ambiguous leave stays a full day off."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import greythr

LEGENDS = [{'id': 1, 'type': 'SHIFT', 'code': 'G1', 'session1InTime': 540, 'session1OutTime': 810, 'session2InTime': 811, 'session2OutTime': 1080}]


def day(leave):
    row = {'employee': 'e', 'date': '2026-11-12', 'shift': {'id': 1}, 'dayType': {'description': 'Regular'}, 'leave': leave}
    return greythr.project({'e': 'Taufeeq Ahmed'}, [row], LEGENDS, '2026-11')


class HalfDayLeaveTests(unittest.TestCase):
    def test_first_half_leave_keeps_afternoon(self):
        value = day([{'code': 'AL', 'fromSession': 'Session 1', 'toSession': 'Session 1', 'days': 0.5}])['days'][0]
        self.assertEqual(value['intervals'], [[811, 1080]]); self.assertFalse(value['leave_recorded'])
        self.assertEqual(value['leave_code'], 'AL · half day'); self.assertEqual(value['planned_minutes'], 269)

    def test_second_half_flag_keeps_morning(self):
        value = day({'code': 'AL', 'isHalfDay': True, 'session': 'SECOND_HALF'})['days'][0]
        self.assertEqual(value['intervals'], [[540, 810]])

    def test_full_or_ambiguous_leave_is_a_day_off(self):
        for leave in ([{'code': 'AL', 'days': 1}], [{'code': 'AL'}], [{'code': 'AL', 'fromSession': 1, 'toSession': 1}], ['AL']):
            value = day(leave)['days'][0]
            self.assertEqual(value['intervals'], [], leave); self.assertTrue(value['leave_recorded'], leave)

    def test_greythr_session_fields(self):
        # Live GreytHR format: full day = days 1, session1 1, session2 2.
        full = day([{'code': 'AL', 'days': 1, 'session1': 1, 'session2': 2}])['days'][0]
        self.assertTrue(full['leave_recorded']); self.assertEqual(full['intervals'], [])
        morning_off = day([{'code': 'AL', 'days': 0.5, 'session1': 1, 'session2': 1}])['days'][0]
        self.assertEqual(morning_off['intervals'], [[811, 1080]]); self.assertEqual(morning_off['leave_code'], 'AL · half day')
        afternoon_off = day([{'code': 'AL', 'days': 0.5, 'session1': 2, 'session2': 2}])['days'][0]
        self.assertEqual(afternoon_off['intervals'], [[540, 810]])

    def test_leave_format_is_recorded_without_values(self):
        shapes = day([{'code': 'AL', 'fromSession': 'Session 1', 'reason': 'private'}])['leave_shapes']
        self.assertIn('fromSession', shapes[0]['leave_keys']); self.assertNotIn('private', str(shapes))


if __name__ == '__main__':
    unittest.main()
