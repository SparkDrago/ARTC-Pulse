"""Live operations list, supervisor stop for report waits."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from test_pilot import TestDirectory
from cloud_store import Database
from cloud_sources import CancelFlag
from source_clients import BrightPattern, Cancelled


class OperationsTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup)
        self.db = Database(sqlite_path=Path(folder.name) / 'ops.sqlite')

    def test_active_jobs_show_progress_and_cancel_state_without_credentials(self):
        ident = 'b' * 32
        self.db.enqueue('/api/connections', {'provider': 'brightpattern', 'action': 'collect', 'date': '2026-11-12', 'report': 'aux'}, 'supervisor', ident)
        with self.db.transaction() as q:q.execute("UPDATE pulse_jobs SET state='claimed',claimed=? WHERE id=?", (int(time.time()), ident))
        self.db.put('op-progress:' + ident, {'phase': 'Collecting brightpattern', 'done': None, 'total': None})
        self.db.put('op-cancel:' + ident, {'at': 1})
        [op] = self.db.active_jobs()
        self.assertEqual((op['provider'], op['report'], op['progress']['phase'], op['cancelling']), ('brightpattern', 'aux', 'Collecting brightpattern', True))
        self.assertNotIn('body', op)

    def test_finished_or_stale_jobs_are_not_listed(self):
        self.db.enqueue('/api/crm/refresh', {}, 'supervisor', 'c' * 32)
        with self.db.transaction() as q:q.execute("UPDATE pulse_jobs SET state='claimed',claimed=? WHERE id=?", (int(time.time()) - 900, 'c' * 32))
        self.assertEqual(self.db.active_jobs(), [])

    def test_stop_interrupts_brightpattern_report_wait(self):
        client = BrightPattern(); client.cancel_event = CancelFlag(lambda: True)
        with patch.object(client, 'call', side_effect=AssertionError('no vendor call after stop')), self.assertRaises(Cancelled):
            client.run(b'payload', timeout=5, job='12345678-1234-1234-1234-123456789012')


if __name__ == '__main__':
    unittest.main()
