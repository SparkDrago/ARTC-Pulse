import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from twixor_report import seconds, summarize


class TwixorTests(unittest.TestCase):
    def test_carryover_uses_completion_day(self):
        row = {'Agent': 'Agent A', 'Started Date': '2026-10-09T19:00:00Z',
               'Closed Date': '2026-10-10T08:00:00Z', 'Department': 'Support'}
        result = summarize([row], [], '2026-10-10')
        self.assertEqual(result['closed_rows'], 1)
        self.assertEqual(result['closed_carryover_rows'], 1)
        self.assertIsNone(result['agents'][0]['pickup_fr_mean_seconds'])

    def test_next_dubai_day_excluded(self):
        row = {'Started Date': '2026-10-10T19:00:00Z',
               'Closed Date': '2026-10-10T20:00:00Z'}
        with self.assertRaises(ValueError):
            summarize([row], [], '2026-10-10')

    def test_missing_response_is_not_zero(self):
        key = 'Agent PickUp FR Duration'
        row = {key: '0', key + '(Formatted)': '00:00:00'}
        self.assertIsNone(seconds(row, key))
        row['First Response Time (FR)'] = '2026-10-10T08:00:00Z'
        self.assertEqual(seconds(row, key), 0)
        row[key] = 'NaN'
        self.assertIsNone(seconds(row, key))


if __name__ == '__main__':
    unittest.main()
