import sys,io,zipfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from native_reports import daily,csv_bytes
from source_clients import SourceError
from test_pilot import TestDirectory

class NativeReportsTests(unittest.TestCase):
    def test_archive_and_html_validation(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr('report.csv','Agent,Calls\nA,1\n')
        self.assertEqual(csv_bytes(b.getvalue()),b'Agent,Calls\nA,1\n')
        with self.assertRaises(SourceError):csv_bytes(b'<html>Sign in</html>')
    def test_qualifier_alias_scope_and_unique_calls(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        root=Path(t.name);folder=root/'source-reports'/'2026-10-10';folder.mkdir(parents=True)
        (folder/'brightpattern-aux.csv').write_text('Agent,Duration Sec,Activity Label,Entry Date\nHend Gergis,60,Ready,2026-10-10\nSales Person,999,Ready,2026-10-10\n')
        (folder/'brightpattern-surveys.csv').write_text('callId,callee_login_id,talk_time,call_type\na,hend,10,Inbound\na,hend,2,Transfer\nb,,20,Outbound\nc,sales,20,Inbound\n')
        r=daily(root,'2026-10-10');hend=next(a for a in r['agents'] if a['name']=='Hend Georgy')
        self.assertEqual(hend['aux_seconds'],60)
        self.assertEqual(hend['attributed_calls'],1)
        self.assertEqual(r['excluded_nonqualifier_aux_rows'],1)
        self.assertEqual(r['unassigned_voice_rows'],1)
        self.assertIsNone(hend['closed_chats'])
        self.assertEqual(len(r['agents']),7)
    def test_missing_reports_not_zero_and_invalid_day(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        r=daily(Path(t.name),'2026-10-10')
        self.assertTrue(all(a['attributed_calls'] is None for a in r['agents']))
        with self.assertRaises(ValueError):daily(Path(t.name),'../../secret')

    def test_partial_collection_keeps_successful_reports(self):
        from unittest.mock import Mock
        from bp_reports import collect_reports
        t=TestDirectory();self.addCleanup(t.cleanup)
        client=Mock();client.origin='https://artc.voxvantage.com';client.REPORT_POLICY='policy';client.REPORT_IFACE='iface';client.token.return_value='token'
        client.run.side_effect=[b'Agent,Duration Sec\nA,1\n',b'callId,talk_time\na,1\n',SourceError('timeout')]
        with self.assertRaises(SourceError):collect_reports(client,'2026-10-10',Path(t.name))
        self.assertTrue((Path(t.name)/'brightpattern-aux.csv').exists())
        self.assertFalse((Path(t.name)/'brightpattern-login_logout.csv').exists())
