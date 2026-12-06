"""Recipient readiness, Hend Georgy's retirement and BrightPattern protocol drift (11 Nov 2026)."""
import json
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
from cloud_zoho import Zoho, RecipientError
from source_clients import BrightPattern, ProtocolChanged, SourceError, gwt_policies, BP_PROTOCOL, rpc
import crm
import fair_play
import rosters

FIELDS = [{'api_name': n, 'data_type': t} for n, t in (('Brand', 'picklist'), ('Lead_Status', 'picklist'), ('Created_Date', 'date'),
          ('No_Answer', 'text'), ('Modified_Time', 'datetime'), ('Modified_By', 'ownerlookup'), ('Phone', 'phone'), ('Mobile', 'phone'))]
FIELDS.append({'api_name': 'Owner', 'data_type': 'ownerlookup', 'operation_type': {'api_update': True}})


def zoho_api(inactive=(), missing=()):
    ids = crm.rules()['owner_ids']
    users = [{'id': ident, 'full_name': name, 'status': 'inactive' if name in inactive else 'active'} for name, ident in ids.items() if name not in missing]
    def api(path, body=None, method=None, headers=None):
        if path.startswith('/settings/fields'):return {'fields': FIELDS}
        if path.startswith('/users'):return {'users': users, 'info': {'more_records': False}}
        raise AssertionError('Unexpected Zoho call ' + path)
    return api


class RetirementTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); self.root = Path(folder.name)

    def test_hend_is_archived_with_history_and_identity_retained(self):
        row = rosters.find(self.root, 'Hend Georgy')
        self.assertFalse(row['active']); self.assertEqual(row['through'], '2026-11-10')
        self.assertEqual(row['zoho_user_id'], crm.rules()['owner_ids']['Hend Georgy'])
        self.assertIn('Hend Gergis', row['aux'])
        self.assertNotIn('Hend Georgy', [r['name'] for r in rosters.active_members(self.root, 'qualifiers', '2026-11-11')])
        self.assertIn('Hend Georgy', [r['name'] for r in rosters.members(self.root, 'qualifiers', '2026-10-01', '2026-10-31')])
        self.assertNotIn('Hend Georgy', fair_play.recipients(self.root, '2026-11-11'))
        self.assertEqual(len(fair_play.recipients(self.root, '2026-11-11')), 6)

    def test_active_lists_are_derived_not_duplicated(self):
        import native_reports, auth, connections, bp_reports
        for agents in (native_reports.AGENTS, auth.AGENTS, connections.AGENTS):
            self.assertNotIn('Hend Georgy', agents); self.assertEqual(len(agents), 6)
        self.assertNotIn('hend', dict(bp_reports.AGENTS))
        self.assertEqual(native_reports.ALIASES['Hend Gergis'], 'Hend Georgy')  # historical files stay attributed
        self.assertNotIn('Hend Georgy', crm.rules()['agents'])

    def test_legacy_saved_registry_is_migrated_once_and_restore_is_respected(self):
        legacy = rosters.defaults(); legacy.pop('migrations')
        for row in legacy['agents']:
            if row['name'] == 'Hend Georgy':row.update(active=True, through=None)
        path = self.root / 'rosters/agents.json'; path.parent.mkdir(parents=True); path.write_text(json.dumps(legacy))
        self.assertFalse(rosters.find(self.root, 'Hend Georgy')['active'])
        rosters.save(self.root, {'id': rosters.find(self.root, 'Hend Georgy')['id'], 'action': 'restore', 'revision': rosters.public(self.root)['revision']}, 'supervisor')
        self.assertTrue(rosters.find(self.root, 'Hend Georgy')['active'])
        self.assertIn('retire:Hend Georgy@2026-11-10', json.loads(path.read_text())['migrations'])


class RecipientValidationTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); self.root = Path(folder.name)
        env = patch.dict(os.environ, {'PULSE_DATA_KEY': 'synthetic-recipient-tests-only-key-1234567890'}); env.start(); self.addCleanup(env.stop)
        self.db = Database(sqlite_path=self.root / 'test.sqlite'); self.rt = Runtime(self.db)

    def test_inactive_retired_owner_no_longer_blocks_the_check(self):
        z = Zoho(self.rt)
        with patch.object(z, 'api', side_effect=zoho_api(inactive=('Hend Georgy',))):z.schema(root=self.root)
        self.assertEqual(len(z.write_owner_ids), 6); self.assertTrue(all(r['ready'] for r in z.recipients))
        self.assertNotIn(crm.rules()['owner_ids']['Hend Georgy'], z.write_owner_ids)

    def test_inactive_recipient_is_named_without_ids(self):
        z = Zoho(self.rt)
        with patch.object(z, 'api', side_effect=zoho_api(inactive=('Neha Singh',), missing=('Sonu Shah',))), self.assertRaises(RecipientError) as caught:
            z.schema(root=self.root)
        message = str(caught.exception)
        self.assertIn('Neha Singh is inactive', message); self.assertIn('Sonu Shah is not found', message)
        self.assertNotRegex(message, r'\d{12,}')
        self.assertEqual({r['name'] for r in caught.exception.recipients if not r['ready']}, {'Neha Singh', 'Sonu Shah'})

    def test_opted_out_inactive_agent_is_a_warning_not_a_blocker(self):
        fair_play.configure(self.root, {'excluded_agents': ['Neha Singh'], 'eligibility_revision': fair_play.settings(self.root)['eligibility_revision']})
        z = Zoho(self.rt)
        with patch.object(z, 'api', side_effect=zoho_api(inactive=('Neha Singh',))):z.schema(root=self.root)
        self.assertIn('Neha Singh', z.warnings[0]); self.assertEqual(len(z.write_owner_ids), 5)

    def test_read_only_schema_never_authorizes_owner_writes(self):
        z = Zoho(self.rt)
        with patch.object(z, 'api', side_effect=zoho_api(inactive=('Neha Singh',))):z.schema(root=self.root, validate_owners=False)
        self.assertEqual(z.write_owner_ids, set())
        row = {'id': '1000', 'Owner': {'id': crm.rules()['owner_ids']['Taufeeq Ahmed']}}
        body = {'path_variables': {'module': 'Leads'}, 'body': {'data': [row], 'trigger': [], 'skip_feature_execution': [{'name': 'cadences'}]}}
        with self.assertRaises(ValueError):z.update_owner(body, '2026-11-11T10:00:00+04:00')

    def test_connection_check_skips_inactive_recipient_dynamically(self):
        engine = Engine(self.db)
        with self.rt.workspace(mutate=True) as (root, _):
            z = Zoho(self.rt)
            with patch.object(z, 'api', side_effect=zoho_api(inactive=('Jaffar Ismail',))):result = engine.zoho_check(root, z)
        self.assertEqual(result['state'], 'ready_with_skips'); self.assertTrue(result['fair_play_ready'])
        self.assertEqual(result['skipped'], ['Jaffar Ismail']); self.assertIn('skip Jaffar Ismail', result['message'])
        self.assertNotIn(crm.rules()['owner_ids']['Jaffar Ismail'], z.write_owner_ids)
        self.assertEqual([r['name'] for r in result['recipients'] if not r['ready']], ['Jaffar Ismail'])

    def test_connection_check_blocks_only_when_nobody_is_active(self):
        engine = Engine(self.db)
        with self.rt.workspace(mutate=True) as (root, _):
            z = Zoho(self.rt)
            with patch.object(z, 'api', side_effect=zoho_api(inactive=tuple(crm.rules()['owner_ids']))):result = engine.zoho_check(root, z)
        self.assertEqual(result['state'], 'blocked'); self.assertFalse(result['fair_play_ready'])


class ConnectionCheckWorkspaceTests(RecipientValidationTests):
    def test_check_through_engine_honours_saved_opt_outs(self):
        engine = Engine(self.db)
        with self.rt.workspace(mutate=True) as (root, _):
            fair_play.configure(root, {'excluded_agents': ['Neha Singh'], 'eligibility_revision': fair_play.settings(root)['eligibility_revision']})
        z = Zoho(self.rt)
        with patch('cloud_engine.Zoho', return_value=z), patch.object(z, 'api', side_effect=zoho_api(inactive=('Neha Singh',))):
            result = engine.execute('/api/connections', {'provider': 'zoho', 'action': 'check'}, 'a' * 32, 0, 0)
        self.assertEqual(result['state'], 'ready'); self.assertNotIn('Neha Singh', [r['name'] for r in result['recipients']])
        self.assertIn('Neha Singh', result['warnings'][0])


class ArchivedOwnerAllocationTests(unittest.TestCase):
    def rows(self, owner):
        return [{'id': str(1000 + i), 'owner': owner if i == 0 else 'Neha Singh', 'brand': 'Suzuki', 'brand_source': 'Suzuki', 'status': 'Not Contacted',
                 'created': '2026-10-01', 'kind': 'pending', 'no_answer': None, 'modified': '2026-11-11T08:00:00+04:00'} for i in range(4)]

    def test_human_handoff_to_archived_owner_is_redistributed(self):
        agents = list(rosters.QUALIFIERS); eligible = ['Neha Singh', 'Sonu Shah', 'Taufeeq Ahmed']
        locked = {'1000': {'owner': 'Neha Singh', 'run': 'prior'}}  # later human handoff to Hend
        kept = fair_play.allocate(self.rows('Hend Georgy'), eligible, '2026-11-11', locked, {'jaffar_include_suzuki': False}, agents)
        self.assertEqual(kept['assignments']['1000'], 'Hend Georgy')  # on leave: handoff respected
        moved = fair_play.allocate(self.rows('Hend Georgy'), eligible, '2026-11-11', locked, {'jaffar_include_suzuki': False}, agents, archived=['Hend Georgy'])
        self.assertIn(moved['assignments']['1000'], eligible)
        self.assertEqual(moved['availability_changes'], 1)


class BrightPatternProtocolTests(unittest.TestCase):
    PAGE = b'<script src="tenantmgmt/tenantmgmt.nocache.js?build=5.37.0.1"></script>'
    LOADER = b"rc='AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',sc='BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB'"
    SCRIPT = ("zUI=\\'LoginService_Proxy\\',EUI=\\'login\\',FUI=1;\nfunction wD(){iD();bD.call(this,kkC(),EUI,'11111111111111111111111111111111',hD)}\n"
              "function gbk(){Pak();bD.call(this,kkC(),'service/qmReport','22222222222222222222222222222222',Oak)}\n"
              "function x(){bD.call(this,kkC(),'service/report','33333333333333333333333333333333',Q)}").encode()

    def fake(self, responses):
        calls = []
        def request(path, data=None, headers=None):
            calls.append((path, data, headers))
            value = responses(path, data)
            if isinstance(value, Exception):raise value
            return value, {}
        return request, calls

    def test_policy_parser_resolves_literal_and_variable_paths(self):
        self.assertEqual(gwt_policies(self.SCRIPT.decode()), {'login': {'1' * 32}, 'service/qmReport': {'2' * 32}, 'service/report': {'3' * 32}})

    def test_default_protocol_matches_verified_build(self):
        client = BrightPattern()
        self.assertEqual(client.LOGIN_POLICY, '6C40168585970779AE6E0CC604BAFF5A'); self.assertEqual(client.REPORT_POLICY, '710D721C262002122F68C18C4E0C6B54')
        self.assertEqual(client.state()['protocol']['build'], '5.36.4.12')
        self.assertEqual(BrightPattern({'protocol': {'login': 'bad'}}).protocol, BP_PROTOCOL)

    def test_rejected_policy_is_rediscovered_once_and_report_payload_is_rewritten(self):
        client = BrightPattern()
        payload = rpc('runReport2', client.REPORT_POLICY, client.REPORT_IFACE, (), 'synthetic-token')
        def responses(path, data):
            if path == '/admin/':return self.PAGE
            if path.endswith('nocache.js?build=5.37.0.1'):return self.LOADER
            if path.endswith('AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA.cache.js'):return self.SCRIPT
            if path.endswith('service/qmReport'):
                return b'//OK[1,["ok"],0,7]' if b'2' * 32 in data else ProtocolChanged('changed')
            raise AssertionError(path)
        client.request, calls = self.fake(responses)
        self.assertEqual(client.call('runReport2', payload=payload), b'//OK[1,["ok"],0,7]')
        self.assertEqual(client.protocol, {'build': '5.37.0.1', 'permutation': 'A' * 32, 'login': '1' * 32, 'report': '2' * 32})
        self.assertEqual(sum(p.endswith('service/qmReport') for p, _, _ in calls), 2)
        self.assertEqual(calls[-1][2]['X-GWT-Permutation'], 'A' * 32)

    def test_unreadable_new_client_fails_safely_without_retry_loop(self):
        client = BrightPattern()
        def responses(path, data):
            if path == '/admin/':return self.PAGE
            if 'nocache' in path:return self.LOADER
            if path.endswith('.cache.js'):return b'no services here'
            return ProtocolChanged('changed')
        client.request, calls = self.fake(responses)
        with self.assertRaisesRegex(SourceError, 'could not read the new reporting client'):client.call('isAuthenticated', login=True)
        self.assertEqual(sum(p.endswith('/login') for p, _, _ in calls), 1)

    def test_new_build_is_detected_before_credentials_are_sent(self):
        client = BrightPattern(); sent = []
        def responses(path, data):
            if path == '/admin/':return self.PAGE
            if 'nocache' in path:return self.LOADER
            if path.endswith('.cache.js'):return self.SCRIPT
            sent.append(data); return SourceError('stop after first login attempt')
        client.request, _ = self.fake(responses)
        with self.assertRaises(SourceError):client.login('synthetic-user', 'synthetic-password-only')
        self.assertIn(b'1' * 32, sent[0]); self.assertNotIn(b'6C40168585970779AE6E0CC604BAFF5A', sent[0])
        self.assertEqual(client.app_version(), '5.37.0.1')

    def test_http_599_serialization_rejection_is_protocol_drift(self):
        import urllib.error, io
        client = BrightPattern()
        error = urllib.error.HTTPError('https://artc.voxvantage.com/admin/tenantmgmt/login', 599, 'x', {}, io.BytesIO(b"Type 'X' was not assignable to 'com.google.gwt.user.client.rpc.IsSerializable'"))
        with patch.object(client.opener, 'open', side_effect=error), self.assertRaises(ProtocolChanged):
            client.request('/admin/tenantmgmt/login', b'x')


if __name__ == '__main__':
    unittest.main()
