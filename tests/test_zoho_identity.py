"""Zoho user IDs in the registry: clear, reassign from archived people, no silent refill."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from test_pilot import TestDirectory
from cloud_store import Database
from cloud_runtime import Runtime
from cloud_engine import Engine
import rosters

HEND_ID = '6605568000026641131'


def save(root, name, **body):
    row = rosters.find(root, name) or {}
    payload = {'id': row.get('id'), 'name': name, 'group': 'qualifiers', 'revision': rosters.public(root)['revision'],
               'calls': row.get('calls', []), 'aux': row.get('aux', [name]), 'chat': row.get('chat', [name]), 'hr': row.get('hr', [name])}
    if not row:payload.pop('id')
    payload.update(body)
    return rosters.save(root, payload, 'supervisor')


class ZohoIdentityTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); self.root = Path(folder.name)

    def test_cleared_id_is_not_refilled_from_seed_data(self):
        save(self.root, 'Hend Georgy', zoho_user_id='')
        self.assertIsNone(rosters.find(self.root, 'Hend Georgy')['zoho_user_id'])
        self.assertIsNone(rosters.find(self.root, 'Hend Georgy')['zoho_user_id'])  # still empty on the next load

    def test_archived_persons_id_moves_to_new_person(self):
        save(self.root, 'Jumana Mutasim')
        save(self.root, 'Jumana Mutasim', zoho_user_id=HEND_ID)
        self.assertEqual(rosters.find(self.root, 'Jumana Mutasim')['zoho_user_id'], HEND_ID)
        self.assertIsNone(rosters.find(self.root, 'Hend Georgy')['zoho_user_id'])
        history = json.loads((self.root / 'rosters/agents.json').read_text())['history']
        self.assertIn('zoho_id_transferred', [h['action'] for h in history])

    def test_active_holder_blocks_with_their_name(self):
        save(self.root, 'Jumana Mutasim')
        neha = rosters.find(self.root, 'Neha Singh')['zoho_user_id']
        with self.assertRaisesRegex(ValueError, 'belongs to Neha Singh'):save(self.root, 'Jumana Mutasim', zoho_user_id=neha)

    def test_duplicate_ids_in_saved_registry_are_resolved_for_the_active_person(self):
        value = rosters.load(self.root)
        value['agents'].append({'id': rosters.stable_id('Jumana Mutasim'), 'name': 'Jumana Mutasim', 'group': 'qualifiers', 'active': True,
                                'from': '2026-11-11', 'through': None, 'zoho_user_id': HEND_ID, 'calls': [], 'aux': ['Jumana Mutasim'], 'chat': ['Jumana Mutasim'], 'hr': ['Jumana Mutasim']})
        path = self.root / 'rosters/agents.json'; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(value))
        self.assertEqual(rosters.find(self.root, 'Jumana Mutasim')['zoho_user_id'], HEND_ID)
        self.assertIsNone(rosters.find(self.root, 'Hend Georgy')['zoho_user_id'])
        save(self.root, 'Sonu Shah')  # saving anyone works again (no false "already assigned")


class RosterEndpointTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); self.root = Path(folder.name)
        env = patch.dict(os.environ, {'PULSE_DATA_KEY': 'synthetic-identity-tests-only-key-1234567890'}); env.start(); self.addCleanup(env.stop)
        self.db = Database(sqlite_path=self.root / 'test.sqlite'); self.rt = Runtime(self.db); self.engine = Engine(self.db)

    def body(self, name, zoho):
        with self.rt.workspace() as (root, _):
            row = rosters.find(root, name) or {}; revision = rosters.public(root)['revision']
        body = {'name': name, 'group': 'qualifiers', 'revision': revision, 'zoho_user_id': zoho, 'calls': [], 'aux': [name], 'chat': [name], 'hr': [name]}
        if row:body['id'] = row['id']
        return body

    def zoho(self, status):
        z = MagicMock(); z.schema.return_value = {'users': [{'id': HEND_ID, 'name': 'Reused licence', 'status': status}]}
        return z

    def test_inactive_zoho_user_can_be_mapped_with_a_warning(self):
        self.engine.execute('/api/rosters', self.body('Jumana Mutasim', ''), 'a' * 32, 0, 0)
        with patch('cloud_engine.Zoho', return_value=self.zoho('inactive')):
            result = self.engine.execute('/api/rosters', self.body('Jumana Mutasim', HEND_ID), 'b' * 32, 0, 0)
        self.assertIn('skip them until the Zoho user is active', result['message'])

    def test_unknown_zoho_user_is_rejected_clearly(self):
        with patch('cloud_engine.Zoho', return_value=self.zoho('active')), self.assertRaisesRegex(ValueError, 'no user with ID 99999999'):
            self.engine.execute('/api/rosters', self.body('Sonu Shah', '99999999'), 'c' * 32, 0, 0)

    def test_saving_unchanged_id_does_not_call_zoho(self):
        with self.rt.workspace() as (root, _):same = rosters.find(root, 'Sonu Shah')['zoho_user_id']
        with patch('cloud_engine.Zoho', side_effect=AssertionError('no Zoho call')):
            self.engine.execute('/api/rosters', self.body('Sonu Shah', same), 'd' * 32, 0, 0)


if __name__ == '__main__':
    unittest.main()
