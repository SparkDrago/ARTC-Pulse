"""Missing GreytHR rosters: tolerant matching, name suggestions, opted-out people never block."""
import json
import sys
import unittest
from unittest import mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from test_pilot import TestDirectory
from source_clients import DUBAI
import fair_play
import greythr
import rosters

DAY = '2026-11-12'; NOW = datetime(2026, 11, 12, 9, 0, tzinfo=DUBAI)


class RosterResolutionTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); self.root = Path(folder.name)
        # Pin the registry clock so a person added in setUp is a member on DAY whatever today's date is.
        clock = mock.patch.object(rosters, 'today', return_value=DAY); clock.start(); self.addCleanup(clock.stop)
        rosters.save(self.root, {'name': 'Jumana Mutasim', 'group': 'qualifiers', 'revision': rosters.public(self.root)['revision'], 'zoho_user_id': '6605568000099990001',
                                 'calls': ['jumana'], 'aux': [], 'chat': [], 'hr': ['Jumana Mustafa']}, 'supervisor')
        names = [r['name'] for r in rosters.active_members(self.root, 'qualifiers', DAY) if r['name'] != 'Jumana Mutasim']
        days = [{'name': n, 'date': DAY, 'shift': 'G', 'day_type': 'Regular', 'leave_recorded': False, 'intervals': [[480, 1020]], 'planned_minutes': 540, 'adherence_pct': None, 'leave_code': None} for n in names]
        path = self.root / 'schedules' / '2026-11.json'; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'month': '2026-11', 'complete': True, 'collected_at': NOW.isoformat(), 'days': days,
                                    'name_suggestions': {'Jumana Mutasim': ['Jumana Mutasim Elhassan']}}))

    def test_missing_roster_blocks_with_greythr_suggestion(self):
        ctx = fair_play.context(self.root, DAY, NOW)
        self.assertFalse(ctx['ready']); self.assertEqual(ctx['unknown'], ['Jumana Mutasim'])
        self.assertIn('GreytHR has: Jumana Mutasim Elhassan', ctx['reasons'][0])
        self.assertIn('switch them off in Who takes leads', ctx['reasons'][0])

    def test_opted_out_person_no_longer_blocks(self):
        fair_play.configure(self.root, {'excluded_agents': ['Jumana Mutasim'], 'eligibility_revision': fair_play.settings(self.root)['eligibility_revision']})
        ctx = fair_play.context(self.root, DAY, NOW)
        self.assertEqual(ctx['unknown'], []); self.assertTrue(ctx['ready'], ctx['reasons'])
        self.assertNotIn('Jumana Mutasim', ctx['eligible'])

    def test_registry_person_with_greythr_shift_is_resolved_without_ambient_scope(self):
        path = self.root / 'schedules' / '2026-11.json'; value = json.loads(path.read_text())
        value['days'].append({'name': 'Jumana Mutasim', 'date': DAY, 'shift': 'G1', 'day_type': 'Regular', 'leave_recorded': False, 'intervals': [[540, 810], [811, 1080]], 'planned_minutes': 539, 'adherence_pct': None, 'leave_code': None})
        path.write_text(json.dumps(value))
        ctx = fair_play.context(self.root, DAY, NOW)   # called outside any rosters.scope, like allocation does
        self.assertEqual(ctx['unknown'], []); self.assertIn('Jumana Mutasim', ctx['eligible']); self.assertTrue(ctx['ready'], ctx['reasons'])

    def test_name_matching_ignores_case_and_spacing(self):
        with rosters.scope(self.root, 'all', DAY):
            self.assertEqual(rosters.aliases().get('  JUMANA   mustafa '), 'Jumana Mutasim')

    def test_suggestions_share_a_name_part_and_skip_known_people(self):
        with rosters.scope(self.root, 'all', DAY):
            result = greythr.suggest(['Jumana Mutasim'], {'Jumana Mutasim Elhassan', 'Neha Singh', 'Omar Khalid', 'Mutasim Ali'})
        self.assertEqual(result['Jumana Mutasim'][0], 'Jumana Mutasim Elhassan')
        self.assertIn('Mutasim Ali', result['Jumana Mutasim']); self.assertNotIn('Neha Singh', result['Jumana Mutasim'])

    def test_suggestions_tolerate_spelling_variants(self):
        with rosters.scope(self.root, 'all', DAY):
            result = greythr.suggest(['Jumana Mutasim'], {'Joumana Abdelrahman', 'Omar Khalid', 'Neha Singh'})
        self.assertEqual(result['Jumana Mutasim'], ['Joumana Abdelrahman'])


if __name__ == '__main__':
    unittest.main()
