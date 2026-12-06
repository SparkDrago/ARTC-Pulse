"""Manual GreytHR sync matches people added in Accounts (live registry), not only the built-in seed list."""
import sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from test_pilot import TestDirectory
import rosters
from cloud_sources import Sources


class FakeGreytHR:
    def __init__(self): self.seen = None
    def collect_month(self, day):
        self.seen = (rosters.names(), dict(rosters.aliases()))
        return {'month': day[:7], 'complete': True, 'days': [], 'missing_agents': [], 'name_suggestions': {}}


class Runtime:
    def __init__(self): self.store = {}; self.db = mock.Mock(); self.db.cache.return_value = None
    def secret(self, provider, value=None):
        if value is not None: self.store[provider] = value
        return self.store.get(provider, {})


class GreytHRRegistryScope(unittest.TestCase):
    def test_registry_person_is_searched_in_manual_sync(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); root = Path(folder.name)
        with mock.patch.object(rosters, 'today', return_value='2026-11-05'):
            rosters.save(root, {'name': 'New Person', 'group': 'qualifiers', 'revision': rosters.public(root)['revision'],
                                'calls': [], 'aux': [], 'chat': [], 'hr': ['Nu Person']}, 'supervisor')
        fake = FakeGreytHR(); sources = Sources(Runtime())
        with mock.patch.object(sources, 'client', return_value=fake), mock.patch('cloud_sources.record_coverage'):
            sources.collect(root, lambda *a: None, 'greythr', '2026-11-13')
        names, aliases = fake.seen
        self.assertIn('New Person', names)
        self.assertEqual(aliases.get('nu person'), 'New Person')


if __name__ == '__main__':
    unittest.main()
