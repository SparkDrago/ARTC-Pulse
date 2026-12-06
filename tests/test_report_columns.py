import csv, io, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from cloud_sources import canonical_columns, split_bp_report, SourceError
from presence import duration

NEW = ('Date,Agent,Team,Login Duration,Working Duration,Sessions,First Login,Last Logout\n'
       '12-11-26,Jane Roe,Sales,08:01:05,07:00:00,2,08:58,17:10\n'
       '13-11-26,Jane Roe,Sales,07:59:00,07:00:00,1,09:00,17:00\n')
OLD = ('date_dubai,Agent,Login Duration,session_count,First Login,Last Logout\n'
       '12-11-26,Jane Roe,08:01:05,2,08:58,17:10\n')


class ReportColumns(unittest.TestCase):
    def test_new_login_report_headers_are_mapped(self):
        header = next(csv.reader(io.StringIO(canonical_columns(NEW.encode(), 'login_logout').decode())))
        self.assertIn('date_dubai', header); self.assertIn('session_count', header)
        self.assertNotIn('Date', header); self.assertNotIn('Sessions', header)

    def test_old_headers_unchanged(self):
        self.assertEqual(canonical_columns(OLD.encode(), 'login_logout').decode(), OLD)

    def test_range_split_accepts_new_report(self):
        parts = split_bp_report(NEW.encode(), 'login_logout', '2026-11-12', '2026-11-13')
        day = list(csv.DictReader(io.StringIO(parts['2026-11-12'].decode())))
        self.assertEqual(day[0]['session_count'], '2'); self.assertEqual(day[0]['date_dubai'], '12-11-26')
        self.assertEqual(len(list(csv.DictReader(io.StringIO(parts['2026-11-13'].decode())))), 1)

    def test_missing_column_is_named(self):
        with self.assertRaises(SourceError) as e:
            split_bp_report(b'Agent,Login Duration\nJane,01:00:00\n', 'login_logout', '2026-11-12', '2026-11-12')
        self.assertIn('date_dubai', str(e.exception)); self.assertIn('Login / logout', str(e.exception))

    def test_calls_report_without_survey_columns_is_named(self):
        from cloud_sources import project_csv
        raw = b'callId,start_time,caller_phone_type,callee_phone_type,talk_time,queue_time\n1,2026-11-12T10:00:00+04:00,EXTERNAL,INTERNAL,5,1\n'
        with self.assertRaises(SourceError) as e: project_csv(raw, 'surveys', b's' * 32)
        self.assertIn('survey_csat', str(e.exception)); self.assertIn('Calls', str(e.exception))

    def test_existing_canonical_column_not_overwritten(self):
        raw = b'date_dubai,Date,Agent\n12-11-26,x,Jane\n'
        header = next(csv.reader(io.StringIO(canonical_columns(raw, 'login_logout').decode())))
        self.assertEqual(header, ['date_dubai', 'Date', 'Agent'])

    def test_duration_accepts_fractional_seconds(self):
        self.assertAlmostEqual(duration('08:01:06.000000'), 8*60+1.1)
        self.assertAlmostEqual(duration('08:01:06'), 8*60+1.1)
        self.assertIsNone(duration('08:61:00'))


if __name__ == '__main__':
    unittest.main()
