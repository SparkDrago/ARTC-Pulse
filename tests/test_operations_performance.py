import csv
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import operations_policy as policy
import performance
import rosters
from test_pilot import TestDirectory
from cohort import full_cohort


class OperationsPolicyTests(unittest.TestCase):
    def setUp(self):
        full_cohort(self);self.temp = TestDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def save(self, **body):
        return policy.save(self.root, {'revision': policy.public(self.root)['revision'], **body}, 'supervisor-test')

    def test_default_chart_hours_are_display_only_and_end_exclusive(self):
        self.assertEqual(policy.hour_slots(self.root), list(range(8, 18)))
        self.save(action='hours', start='08:30', end='17:15')
        self.assertEqual(policy.hour_slots(self.root), list(range(8, 18)))
        self.assertEqual(policy.hours(self.root)['start_minute'], 510)
        self.assertFalse((self.root / 'source-reports').exists())

    def test_stale_revision_and_invalid_hours_do_not_write(self):
        original = policy.public(self.root)['revision']
        self.save(action='hours', start='09:00', end='18:00')
        with self.assertRaisesRegex(ValueError, 'changed'):
            policy.save(self.root, {'revision': original, 'action': 'defaults', 'outbound_target': 50}, 'other')
        for start, end in [('18:00', '08:00'), ('8:00', '18:00'), ('08:00', '08:00')]:
            with self.assertRaises(ValueError):
                self.save(action='hours', start=start, end=end)
        self.assertEqual(policy.hours(self.root)['start'], '09:00')

    def test_temporary_duty_does_not_move_roster_or_chat_aliases(self):
        before = rosters.load(self.root)
        self.save(action='duty', name='Taufeeq Ahmed', date='2026-10-20', to='2026-10-21', target=85, reason='Reduced lead supply')
        self.assertEqual(rosters.load(self.root), before)
        self.assertIsNone(policy.duty(self.root, 'Taufeeq Ahmed', '2026-10-19'))
        duty = policy.duty(self.root, 'Taufeeq Ahmed', '2026-10-20')
        self.assertTrue(duty['temporary'])
        self.assertEqual(duty['target'], 85)
        self.assertFalse(duty['chat_eligibility_changed'])
        self.save(action='clear_duty', name='Taufeeq Ahmed', date='2026-10-20')
        self.assertIsNone(policy.duty(self.root, 'Taufeeq Ahmed', '2026-10-20'))
        self.assertEqual(policy.duty(self.root, 'Taufeeq Ahmed', '2026-10-21')['target'], 85)
        self.assertEqual(policy.duty(self.root, 'Arya Mohite', '2026-10-21')['target'], 120)

    def test_friday_entitlement_never_guesses_gender(self):
        self.assertEqual(policy.break_allowance(self.root, 'Taufeeq Ahmed', '2026-10-22')['seconds'], 3600)
        self.assertIsNone(policy.break_allowance(self.root, 'Taufeeq Ahmed', '2026-10-23')['seconds'])
        self.save(action='friday_entitlement', name='Taufeeq Ahmed', eligible=True)
        self.assertEqual(policy.break_allowance(self.root, 'Taufeeq Ahmed', '2026-10-23')['seconds'], 7200)
        self.save(action='friday_entitlement', name='Neha Singh', eligible=False)
        self.assertEqual(policy.break_allowance(self.root, 'Neha Singh', '2026-10-23')['seconds'], 3600)
        self.save(action='break_override', name='Neha Singh', date='2026-10-23', minutes=90, reason='Approved shift exception')
        self.assertEqual(policy.break_allowance(self.root, 'Neha Singh', '2026-10-23')['seconds'], 5400)

    def test_archived_agent_cannot_receive_new_duty_but_history_is_retained(self):
        self.save(action='duty', name='Hend Georgy', date='2026-10-20', reason='Cover outbound')
        roster = rosters.load(self.root)
        rosters.save(self.root, {'revision': rosters.revision(roster), 'id': rosters.stable_id('Hend Georgy'), 'action': 'archive'}, 'test')
        with self.assertRaisesRegex(ValueError, 'archived'):
            self.save(action='duty', name='Hend Georgy', date='2026-10-21', reason='Another duty')
        self.assertEqual(policy.duty(self.root, 'Hend Georgy', '2026-10-20')['target'], 120)

    def test_boolean_or_unreasoned_targets_rejected(self):
        for target in (True, -1, 2001, 1.5):
            with self.assertRaises(ValueError):
                self.save(action='duty', name='Taufeeq Ahmed', date='2026-10-20', target=target, reason='Cover')
        with self.assertRaisesRegex(ValueError, 'reason'):
            self.save(action='duty', name='Taufeeq Ahmed', date='2026-10-20', target=40)

    def test_archived_friday_entitlement_cannot_be_set_but_history_can_be_cleared(self):
        name = 'Hend Georgy'
        self.save(action='friday_entitlement', name=name, eligible=True)
        roster = rosters.load(self.root)
        rosters.save(self.root, {'revision': rosters.revision(roster), 'id': rosters.stable_id(name), 'action': 'archive'}, 'test')
        previous = policy.load(self.root)
        for eligible in (True, False):
            with self.assertRaisesRegex(ValueError, 'Archived or inactive'):
                self.save(action='friday_entitlement', name=name, eligible=eligible)
        self.assertEqual(policy.load(self.root), previous)
        self.assertTrue(policy.load(self.root)['friday_entitlements'][name])
        self.save(action='friday_entitlement', name=name, eligible=None)
        saved = policy.load(self.root)
        self.assertIsNone(saved['friday_entitlements'][name])
        self.assertTrue(saved['history'][0]['eligible'])
        self.assertIsNone(saved['history'][-1]['eligible'])

    def test_current_roster_dates_gate_new_entitlements_and_duties_not_only_active_flag(self):
        name = 'Taufeeq Ahmed'
        for dates in ({'through': '2020-01-02'}, {'from': '2099-01-01'}):
            roster = rosters.defaults()
            next(row for row in roster['agents'] if row['name'] == name).update(dates)
            path = self.root / 'rosters' / 'agents.json'
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(roster), encoding='utf-8')
            self.assertTrue(next(row for row in roster['agents'] if row['name'] == name)['active'])
            with self.assertRaisesRegex(ValueError, 'inactive'):
                self.save(action='friday_entitlement', name=name, eligible=True)
            with self.assertRaisesRegex(ValueError, 'inactive'):
                self.save(action='duty', name=name, date='2026-10-20', reason='Stale roster request')
            self.save(action='friday_entitlement', name=name, eligible=None)
            self.save(action='clear_duty', name=name, date='2026-10-20')


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        full_cohort(self);self.temp = TestDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.day = '2026-10-20'
        self.name = 'Taufeeq Ahmed'

    def csv(self, path, rows, fields=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        fields = fields or list(rows[0])
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fields)
            writer.writeheader()
            writer.writerows(rows)

    def fixture(self, day=None, calls=None, breaks=None, off=False):
        day = day or self.day
        folder = self.root / 'source-reports' / day
        origin = datetime.fromisoformat(day)
        fmt = lambda minute: (origin + timedelta(minutes=minute)).strftime('%d-%m-%y %H:%M')
        schedule = self.root / 'schedules' / (day[:7] + '.json')
        schedule.parent.mkdir(exist_ok=True)
        body = json.loads(schedule.read_text(encoding='utf-8')) if schedule.exists() else {'days': []}
        body['days'].append({'name': self.name, 'date': day, 'intervals': [] if off else [[480, 1080]],
                             'planned_minutes': 0 if off else 600, 'day_type': 'OffDay' if off else 'Regular',
                             'leave_recorded': False, 'adherence_pct': None})
        schedule.write_text(json.dumps(body), encoding='utf-8')
        aux = [{'Agent': self.name, 'Activity Label': 'Ready', 'Entry Date': fmt(480), 'End Date': fmt(1080),
                'Duration Sec': 36000, 'detail': '', 'Session ID': 'synthetic-session'}]
        voice = []
        for i, (start, end, answered) in enumerate(calls or [(540, 550, True)]):
            phone = '+97150000000' + str(i)
            aux.append({'Agent': self.name, 'Activity Label': 'Outbound Call', 'Entry Date': fmt(start), 'End Date': fmt(end),
                        'Duration Sec': (end - start) * 60, 'detail': phone, 'Session ID': 'synthetic-call-' + str(i)})
            voice.append({'callId': 'synthetic-' + str(i), 'start_time': (origin + timedelta(minutes=start)).isoformat() + '+04:00',
                          'caller_phone_type': 'INTERNAL', 'callee_phone_type': 'EXTERNAL', 'talk_time': 30 if answered else 0,
                          'hold_time': 0, 'acw_time': 0, 'queue_time': 0, 'disposition': 'ANSWERED' if answered else 'NO_ANSWER',
                          'Brand': 'Suzuki', 'from_phone': 'withheld', 'original_destination_phone': phone,
                          'callee_login_id': '', 'survey_csat': 5 if answered else ''})
        for start, end, reason in breaks or []:
            aux.append({'Agent': self.name, 'Activity Label': 'Not Ready', 'Entry Date': fmt(start), 'End Date': fmt(end),
                        'Duration Sec': (end - start) * 60, 'detail': reason, 'Session ID': 'synthetic-session'})
        self.csv(folder / 'brightpattern-aux.csv', aux)
        self.csv(folder / 'brightpattern-surveys.csv', voice)
        self.csv(folder / 'brightpattern-login_logout.csv', [{'date_dubai': origin.strftime('%d-%m-%y'), 'Agent': self.name,
                                                            'Login Duration': '10:00:00', 'session_count': 1,
                                                            'First Login': '08:00', 'Last Logout': '18:00'}])
        with rosters.scope(self.root, 'all', day):
            rosters.record_coverage(self.root, day, ['voice', 'aux', 'login_logout'], seen={self.name}, unmatched=set())
        return folder

    def duty(self, target=120):
        policy.save(self.root, {'revision': policy.public(self.root)['revision'], 'action': 'duty', 'name': self.name,
                               'date': self.day, 'target': target, 'reason': 'Outbound cover'}, 'test')

    def row(self, day=None):
        return performance.report(self.root, day or self.day, day or self.day, [self.name])['agents'][0]['days'][0]

    def test_dedup_and_union_productive_call_time_clip_shift_exclude_task(self):
        folder = self.fixture(calls=[(475, 490, True), (540, 550, True), (545, 555, False)])
        rows = read_rows(folder / 'brightpattern-surveys.csv')
        rows.append(dict(rows[1]))
        self.csv(folder / 'brightpattern-surveys.csv', rows)
        aux = read_rows(folder / 'brightpattern-aux.csv')
        aux.append({'Agent': self.name, 'Activity Label': 'Not Ready', 'Entry Date': '20-10-26 12:00', 'End Date': '20-10-26 14:00',
                    'Duration Sec': 7200, 'detail': 'Outbound Task', 'Session ID': 'synthetic-session'})
        self.csv(folder / 'brightpattern-aux.csv', aux)
        self.duty()
        row = self.row()
        self.assertEqual(row['outbound_calls'], 3)
        self.assertEqual(row['outbound_shift_calls'], 2)
        self.assertEqual(row['outbound_answered'], 2)
        self.assertEqual(row['productive_outbound_seconds'], 900)
        self.assertEqual(row['outbound_productivity_pct'], 2.5)
        self.assertNotIn('synthetic-', json.dumps(performance.report(self.root, self.day, self.day, [self.name])))
        self.assertNotIn('+971', json.dumps(row))

    def test_yesterday_shortfall_notification_suppressed_by_missing_or_off_or_ambiguous(self):
        folder = self.fixture()
        self.duty(2)
        notice = performance.notifications(self.root, '2026-10-21')
        self.assertEqual(len(notice['items']), 1)
        self.assertEqual(notice['items'][0]['shortfall'], 1)
        (folder / 'brightpattern-login_logout.csv').unlink()
        self.assertFalse(performance.notifications(self.root, '2026-10-21')['items'])
        self.fixture(day='2026-10-19', off=True)
        self.assertFalse(performance.notifications(self.root, '2026-10-20')['items'])
        self.assertEqual(self.row()['target_state'], 'awaiting_evidence')

    def test_target_override_matches_actual_shift_calls_and_history(self):
        self.fixture(calls=[(540, 550, True), (1100, 1110, True)])
        self.duty(1)
        row = self.row()
        self.assertEqual(row['outbound_calls'], 2)
        self.assertEqual(row['outbound_shift_calls'], 1)
        self.assertEqual(row['target_state'], 'met')
        self.assertFalse(performance.notifications(self.root, '2026-10-21')['items'])

    def test_unattributed_call_pauses_target_flags_and_total_productive_claim(self):
        folder = self.fixture()
        rows = read_rows(folder / 'brightpattern-surveys.csv')
        unknown = dict(rows[0], callId='unknown-private-call', original_destination_phone='+971599999999')
        rows.append(unknown)
        self.csv(folder / 'brightpattern-surveys.csv', rows)
        self.duty(3)
        row = self.row()
        self.assertEqual(row['outbound_calls'], 1)
        self.assertFalse(row['coverage']['attribution'])
        self.assertIsNone(row['productive_outbound_seconds'])
        self.assertEqual(row['observed_productive_outbound_seconds'], 600)
        self.assertEqual(row['target_state'], 'awaiting_evidence')
        self.assertFalse(performance.notifications(self.root, '2026-10-21')['items'])

    def test_duplicate_aux_rows_do_not_inflate_productive_duration(self):
        folder = self.fixture()
        aux = read_rows(folder / 'brightpattern-aux.csv')
        aux.append(dict(aux[-1]))
        self.csv(folder / 'brightpattern-aux.csv', aux)
        self.assertEqual(self.row()['productive_outbound_seconds'], 600)

    def test_overnight_target_stays_pending_cross_date_reconciliation(self):
        self.fixture()
        path = self.root / 'schedules' / (self.day[:7] + '.json')
        body = json.loads(path.read_text(encoding='utf-8'))
        body['days'][0].update(intervals=[[1200, 1560]], planned_minutes=360)
        path.write_text(json.dumps(body), encoding='utf-8')
        self.duty(2)
        row = self.row()
        self.assertEqual(row['target_state'], 'awaiting_evidence')
        self.assertTrue(any('overnight' in s for s in row['limitations']))
        self.assertFalse(performance.notifications(self.root, '2026-10-21')['items'])

    def test_break_union_and_daily_cap_do_not_double_deduct(self):
        self.fixture(breaks=[(540, 580, 'Lunch'), (560, 590, 'Personal')])
        row = self.row()
        self.assertEqual(row['break_seconds'], 3000)
        self.assertEqual(row['unauthorized_break_seconds'], 1800)
        self.assertEqual(row['unauthorized_break_events'], 2)
        self.assertEqual(row['break_excess_seconds'], 0)
        self.assertEqual(row['break_allowance_seconds'], 3600)

    def test_missing_sources_remain_null_and_monthly_sums_show_coverage(self):
        self.fixture()
        result = performance.report(self.root, self.day, '2026-10-21', [self.name], comparison='month')
        agent = result['agents'][0]
        self.assertIsNone(agent['days'][1]['outbound_calls'])
        self.assertIsNone(agent['days'][1]['qa_pct'])
        month = agent['periods'][0]
        self.assertEqual(month['outbound_calls'], 1)
        self.assertEqual(month['known_days']['outbound_calls'], 1)
        self.assertEqual(month['coverage']['voice'], {'known': 1, 'requested': 2})
        self.assertTrue(month['partial'])
        self.assertEqual(result['available_dates'], [self.day])

    def test_unknown_friday_entitlement_and_verified_qa_critical_failure(self):
        day = '2026-10-23'
        self.fixture(day=day)
        path = self.root / 'quality' / 'call-audits.json'
        path.parent.mkdir()
        path.write_text(json.dumps({'source': 'frappe', 'verified': True, 'audits': [
            {'id': 'synthetic-audit', 'name': self.name, 'date': day, 'earned': 95, 'possible': 100, 'critical_failure': True}]}), encoding='utf-8')
        row = self.row(day)
        self.assertIsNone(row['break_allowance_seconds'])
        self.assertIsNone(row['break_excess_seconds'])
        self.assertEqual(row['qa_pct'], 0)
        self.assertEqual(row['qa_audits'], 1)

    def test_unknown_agent_and_comparison_rejected(self):
        with self.assertRaises(ValueError):
            performance.report(self.root, self.day, self.day, ['Not an agent'])
        with self.assertRaises(ValueError):
            performance.report(self.root, self.day, self.day, [self.name], comparison='guess')


def read_rows(path):
    with path.open(encoding='utf-8', newline='') as handle:
        return list(csv.DictReader(handle))


if __name__ == '__main__':
    unittest.main()
