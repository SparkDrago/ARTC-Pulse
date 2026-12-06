"""Training / another-task overrides: no Fair Play leads, no adherence, not counted as leave."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from test_pilot import TestDirectory
import rosters, supervisor


class AssignmentOverride(unittest.TestCase):
    def test_training_override(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); root = Path(folder.name)
        day = '2026-11-13'
        with rosters.scope(root, 'all', day):
            name = rosters.names()[0]
            rows = [{'name': name, 'date': day, 'shift': 'G1', 'day_type': 'Regular', 'leave_recorded': False, 'intervals': [[540, 1080]], 'planned_minutes': 540, 'leave_code': None}]
            saved = supervisor.load(root)
            supervisor.save(root, {'name': name, 'date': day, 'to': day, 'action': 'override', 'kind': 'training', 'revision': supervisor.revision(saved)})
            row = [r for r in supervisor.effective_rows(root, day, rows) if r['name'] == name][0]
        self.assertEqual(row['intervals'], []); self.assertEqual(row['leave_code'], 'Training')
        self.assertTrue(row['assignment']); self.assertEqual(row['planned_minutes'], 0)

    def test_unknown_kind_rejected(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); root = Path(folder.name)
        with rosters.scope(root, 'all', '2026-11-13'):
            with self.assertRaises(ValueError):
                supervisor.save(root, {'name': rosters.names()[0], 'date': '2026-11-13', 'action': 'override', 'kind': 'nap', 'revision': supervisor.revision(supervisor.load(root))})


if __name__ == '__main__':
    unittest.main()
