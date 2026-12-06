"""User-defined Pending/Overdue filters and Fair Play availability (11 Nov 2026)."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from test_pilot import TestDirectory
from cloud_store import Database
from cloud_runtime import Runtime
from cloud_engine import Engine
import crm
import fair_play
import zoho_config

FIELDS = [{'api_name': 'Created_Date', 'data_type': 'date'}, {'api_name': 'Lead_Status', 'data_type': 'picklist'},
          {'api_name': 'No_Answer', 'data_type': 'text'}, {'api_name': 'Brand', 'data_type': 'picklist'},
          {'api_name': 'Lead_Score', 'data_type': 'integer'}, {'api_name': 'Photo', 'data_type': 'profileimage'},
          {'api_name': 'Owner', 'data_type': 'ownerlookup'}]


def custom():
    return {'version': 2, 'sections': {
        'pending': [{'field': 'Brand', 'operator': 'in', 'value': ['Suzuki']}, {'field': 'No_Answer', 'operator': 'is_empty', 'value': None}],
        'overdue': [{'field': 'Lead_Score', 'operator': 'greater_or_equal', 'value': 5}, {'field': 'Lead_Status', 'operator': 'not_in', 'value': ['Closed']}]}}


class FilterModelTests(unittest.TestCase):
    def test_saved_v1_filters_migrate_to_editable_conditions(self):
        value = zoho_config.defaults()
        self.assertEqual(value['version'], 2)
        self.assertEqual([r['operator'] for r in value['sections']['pending']], ['greater_than', 'not_in', 'is_empty'])
        self.assertEqual(value['sections']['overdue'][-1]['operator'], 'is_not_empty')
        self.assertIn('No_Answer empty', zoho_config.describe(value)['pending'])

    def test_custom_conditions_build_coql_and_classify_rows(self):
        value = zoho_config.validate(custom(), FIELDS)
        self.assertEqual(zoho_config.clauses(value, FIELDS, 'pending'), ["Brand in ('Suzuki')", 'No_Answer is null'])
        self.assertEqual(zoho_config.clauses(value, FIELDS, 'overdue'), ['Lead_Score >= 5', "Lead_Status not in ('Closed')"])
        self.assertEqual(zoho_config.classify(value, {'Brand': 'Suzuki', 'No_Answer': None, 'Lead_Score': 9, 'Lead_Status': 'New'}), 'pending')
        self.assertEqual(zoho_config.classify(value, {'Brand': 'Citroen', 'No_Answer': '1', 'Lead_Score': 9, 'Lead_Status': 'New'}), 'overdue')
        self.assertIsNone(zoho_config.classify(value, {'Brand': 'Citroen', 'No_Answer': '1', 'Lead_Score': 2, 'Lead_Status': 'New'}))

    def test_server_rejects_unsafe_or_invalid_conditions(self):
        bad = [
            {'field': 'Not_A_Field', 'operator': 'equals', 'value': 'x'},
            {'field': 'Photo', 'operator': 'is_empty', 'value': None},
            {'field': 'Brand', 'operator': 'greater_than', 'value': 'x'},
            {'field': 'Lead_Score', 'operator': 'equals', 'value': "1) or (1=1"},
            {'field': 'Created_Date', 'operator': 'greater_than', 'value': '2026-13-45'},
            {'field': 'Brand', 'operator': 'equals', 'value': ''},
            {'field': 'Brand', 'operator': 'equals', 'value': 'x', 'raw': 'or 1=1'},
        ]
        for row in bad:
            value = custom(); value['sections']['pending'] = [row]
            with self.assertRaises(ValueError, msg=row):zoho_config.validate(value, FIELDS)
        empty = custom(); empty['sections']['overdue'] = []
        with self.assertRaisesRegex(ValueError, 'between 1 and'):zoho_config.validate(empty, FIELDS)

    def test_quotes_are_escaped_in_values(self):
        value = custom(); value['sections']['pending'] = [{'field': 'Lead_Status', 'operator': 'equals', 'value': "O'Neil"}]
        self.assertEqual(zoho_config.clauses(zoho_config.validate(value, FIELDS), FIELDS, 'pending'), ["Lead_Status = 'O\\'Neil'"])

    def test_crm_counts_leads_matching_both_lists_once(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); root = Path(folder.name)
        fair_play.configure(root, {'zoho_filters': custom(), '_zoho_fields': FIELDS})
        queries = crm.queries(root=root, fields=FIELDS)
        self.assertEqual(set(queries), {'pending', 'overdue', 'overlap'})
        self.assertIn("(((Brand in ('Suzuki') and No_Answer is null) and Lead_Score >= 5) and Lead_Status not in ('Closed'))", queries['overlap'])
        owner = crm.rules(root)['owner_ids']['Neha Singh']
        row = lambda n: {'data': [{'Owner': {'id': owner}, 'total': n}], 'info': {'more_records': False}}
        value = crm.project({'pending': row(4), 'overdue': row(10), 'overlap': row(3)}, crm.rules(root), root)
        neha = next(r for r in value['agents'] if r['name'] == 'Neha Singh')
        self.assertEqual((neha['pending'], neha['overdue']), (4, 7))
        self.assertIn('Brand is one of Suzuki', value['criteria']['pending']['summary'])

    def test_fair_play_query_uses_custom_conditions(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); root = Path(folder.name)
        fair_play.configure(root, {'zoho_filters': custom(), '_zoho_fields': FIELDS})
        statement = fair_play.query(root=root, fields=FIELDS)
        self.assertIn("((Brand in ('Suzuki') and No_Answer is null) or (Lead_Score >= 5 and Lead_Status not in ('Closed')))", statement)
        self.assertIn('Lead_Score', statement.split(' from ')[0])


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); self.root = Path(folder.name)
        env = patch.dict(os.environ, {'PULSE_DATA_KEY': 'synthetic-availability-tests-only-key-1234567890'}); env.start(); self.addCleanup(env.stop)
        self.db = Database(sqlite_path=self.root / 'test.sqlite'); self.rt = Runtime(self.db); self.engine = Engine(self.db)

    def test_opt_out_saves_instantly_with_reason_and_no_zoho_call(self):
        with patch('cloud_engine.Zoho', side_effect=AssertionError('no Zoho call for availability')):
            with self.rt.workspace() as (root, _):names = list(fair_play.recipients(root))
            eligible = [n for n in names if n != 'Sonu Shah']
            result = self.engine.execute('/api/zoho/config', {'eligible_agents': eligible, 'opt_out_reasons': {'Sonu Shah': 'Sick leave', 'Neha Singh': 'stale'}}, 'a' * 32, 0, 0)
        self.assertIn('Fair Play availability', result['message'])
        self.assertEqual(set(result['settings']['excluded_agents']), {'Hend Georgy', 'Sonu Shah'})
        self.assertEqual(result['settings']['opt_out_reasons'], {'Sonu Shah': 'Sick leave'})  # reasons only for opted-out people
        with self.rt.workspace() as (root, _):
            self.assertNotIn('Sonu Shah', fair_play.recipients(root))
            agent = next(a for a in fair_play.context(root, '2026-11-11')['agents'] if a['name'] == 'Sonu Shah')
            self.assertEqual((agent['availability'], agent['opt_out_reason']), ('Opted out', 'Sick leave'))
        view = self.engine.view('/api/zoho/config')
        self.assertEqual(view['settings']['opt_out_reasons'], {'Sonu Shah': 'Sick leave'})
        self.assertIn('pending', view['settings']['summary'])

    def test_opting_back_in_clears_reason(self):
        with self.rt.workspace() as (root, _):names = list(fair_play.recipients(root))
        self.engine.execute('/api/zoho/config', {'eligible_agents': [n for n in names if n != 'Sonu Shah'], 'opt_out_reasons': {'Sonu Shah': 'Training'}}, 'b' * 32, 0, 0)
        result = self.engine.execute('/api/zoho/config', {'eligible_agents': names, 'opt_out_reasons': {}}, 'c' * 32, 0, 0)
        self.assertEqual(result['settings']['opt_out_reasons'], {})
        self.assertNotIn('Sonu Shah', result['settings']['excluded_agents'])

    def test_reason_length_and_archived_agents_are_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.execute('/api/zoho/config', {'opt_out_reasons': {'Sonu Shah': 'x' * 61}}, 'd' * 32, 0, 0)
        with self.assertRaisesRegex(ValueError, 'Archived'):
            self.engine.execute('/api/zoho/config', {'eligible_agents': ['Hend Georgy']}, 'e' * 32, 0, 0)


if __name__ == '__main__':
    unittest.main()
