import json
import sys
import unittest
from pathlib import Path
from copy import deepcopy
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from crm import project, queries, rules, snapshot, save
from test_pilot import TestDirectory


class CRMTests(unittest.TestCase):
    def response(self):
        owner = rules()['owner_ids']['Neha Singh']
        return {k: {'data': [{'Owner': {'id': owner}, 'total': n}],
                    'info': {'more_records': False}}
                for k, n in [('pending', 2), ('overdue', 3)]}

    def test_complete_aggregate_absent_owner_is_zero(self):
        result = project(self.response())
        self.assertEqual(result['totals'], {'pending': 2, 'overdue': 3})
        self.assertEqual(len(result['agents']), len(rules()['agents']))
        self.assertEqual(next(x for x in result['agents'] if x['name'] == 'Jaffar Ismail')['pending'], 0)

    def test_incomplete_response_never_fills_missing_owners_with_zero(self):
        data = self.response()
        data['overdue']['info']['more_records'] = True
        with self.assertRaises(ValueError): project(data)

    def test_unknown_or_duplicate_owner_rejected(self):
        data = self.response()
        data['pending']['data'].append(deepcopy(data['pending']['data'][0]))
        with self.assertRaises(ValueError): project(data)
        data = self.response()
        data['pending']['data'][0]['Owner']['id'] = 'not-a-qualifier'
        with self.assertRaises(ValueError): project(data)

    def test_confirmed_date_and_separate_status_rules(self):
        q = queries()
        self.assertIn("Created_Date > '2026-07-18'", q['pending'])
        self.assertIn('No_Answer is null', q['pending'])
        self.assertIn('No_Answer is not null', q['overdue'])
        self.assertIn("'Junk Lead / Lost Lead'", q['pending'])
        self.assertNotIn("'Junk Lead'", q['pending'])
        self.assertIn("'Quote'", q['pending'])
        self.assertNotIn("'Send Quote'", q['pending'])
        self.assertIn("'Closed'", q['overdue'])
        self.assertNotIn('Follow_Up', q['overdue'])

    def test_exclusion_query_keeps_pending_criteria_and_marks_disjoint_counts(self):
        self.assertIn('No_Answer is null',queries()['pending'])
        self.assertTrue(project(self.response())['pending_excluded_from_overdue'])
        config=rules();config['overdue']['after_value']='2026-07-19'
        with self.assertRaises(ValueError):queries(config)

    def test_old_overlapping_snapshot_is_adjusted_but_new_queries_are_not_subtracted_again(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        previous=project(self.response());previous.pop('pending_excluded_from_overdue')
        previous['criteria']['overdue'].pop('exclude_pending');previous['criteria']['overdue'].pop('nonempty_field')
        folder=Path(t.name)/'crm';folder.mkdir()
        (folder/'current.json').write_text(json.dumps(previous),encoding='utf-8')
        self.assertEqual(snapshot(t.name)['totals'],{'pending':2,'overdue':1})
        self.assertEqual(snapshot(t.name)['totals'],{'pending':2,'overdue':1})
        save(t.name,self.response())
        self.assertEqual(snapshot(t.name)['totals'],{'pending':2,'overdue':3})

    def test_inconsistent_legacy_overlap_remains_unavailable_until_refresh(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        previous=project(self.response());previous.pop('pending_excluded_from_overdue')
        previous['agents'][1]['pending']=10
        folder=Path(t.name)/'crm';folder.mkdir()
        (folder/'current.json').write_text(json.dumps(previous),encoding='utf-8')
        self.assertEqual(snapshot(t.name)['state'],'unavailable')
