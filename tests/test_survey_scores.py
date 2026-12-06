"""FCR counts false answers on offered calls; accepts true/false, yes/no and 1/0."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from analytics import call_records, voice_summary


def leg(call, start, **kw):
    r = {'callId': call, 'start_time': start, 'caller_phone_type': 'EXTERNAL', 'callee_phone_type': 'INTERNAL', 'talk_time': '30', 'queue_time': '5',
         'hold_time': '0', 'acw_time': '0', 'disposition': 'CALLER_TERMINATED', 'Brand': 'Suzuki', 'survey_csat': '', 'survey_fcr': ''}
    r.update(kw); return r


class SurveyScores(unittest.TestCase):
    def test_in_hours_false_answers_lower_fcr(self):
        rows = [leg('A', '2026-11-12T10:00:00+04:00', survey_fcr='true', survey_csat='5'),
                leg('B', '2026-11-12T11:00:00+04:00', survey_fcr='false', survey_csat='3'),
                leg('C', '2026-11-12T12:00:00+04:00', survey_fcr='No'),
                leg('D', '2026-11-12T20:00:00+04:00', survey_fcr='false')]   # after hours: outside the offered cohort
        v = voice_summary(call_records(rows))
        self.assertEqual(v['fcr_responses'], 3); self.assertEqual(v['fcr_true'], 1); self.assertAlmostEqual(v['fcr'], 100/3)
        self.assertEqual(v['fcr_raw_values'], {"'true'": 1, "'false'": 1, "'No'": 1})

if __name__ == '__main__':
    unittest.main()
