"""Range jobs retain daily evidence, full call legs, privacy and old snapshots."""
import csv,io,json,os,sys,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from test_pilot import TestDirectory
from cloud_sources import split_bp_report,Sources
from cloud_store import Database
from cloud_runtime import Runtime
from source_clients import SourceError,day_bounds
import rosters

AUX='Agent,Duration Sec,Activity Label,Entry Date,End Date,Session ID,detail\n'

class BrightPatternRangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TestDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.env=patch.dict(os.environ,{'PULSE_DATA_KEY':'synthetic-range-test-key-only-123456789','PULSE_TEMP_ROOT':self.tmp.name});self.env.start();self.addCleanup(self.env.stop)

    def test_payload_requests_complete_dubai_range_with_current_token_and_outbound(self):
        from bp_reports import payload
        client=MagicMock();client.origin='https://artc.voxvantage.com';client.REPORT_POLICY='synthetic-policy';client.REPORT_IFACE='synthetic-interface';client.token.return_value='fresh-synthetic-session'
        with rosters.scope(self.root,'all','2026-10-01','2026-10-17'):
            text=payload(client,'2026-10-01','aux',through='2026-10-17').decode()
        start,_=day_bounds('2026-10-01');_,end=day_bounds('2026-10-17')
        for value in (str(int(start.timestamp()*1000)),str(int(end.timestamp()*1000)),'fresh-synthetic-session','arya','gadira','Gadira Soliman','moustafa'):self.assertIn(value,text)

    def test_calls_crossing_midnight_keep_all_legs_on_the_final_business_day(self):
        raw=b'callId,start_time,caller_phone_type,callee_phone_type,talk_time,queue_time\na,2026-10-01T23:59:00+04:00,EXTERNAL,INTERNAL,0,10\na,2026-10-02T00:01:00+04:00,EXTERNAL,INTERNAL,60,10\n'
        days=split_bp_report(raw,'surveys','2026-10-01','2026-10-02')
        self.assertEqual(list(csv.DictReader(io.StringIO(days['2026-10-01'].decode()))),[])
        rows=list(csv.DictReader(io.StringIO(days['2026-10-02'].decode())))
        self.assertEqual(len(rows),2)
        from analytics import call_records
        records=call_records(rows);self.assertEqual(len(records),1);self.assertEqual(records[0]['date'],'2026-10-02');self.assertEqual(records[0]['handle'],60)

    def test_login_daily_summaries_and_overnight_aux_partition_by_business_date(self):
        raw=(AUX+'Gadira Soliman,120,Ready,01-10-26 23:59,02-10-26 00:01,a,\nGadira Soliman,60,Ready,02-10-26 08:00,02-10-26 08:01,b,\n').encode()
        values=split_bp_report(raw,'aux','2026-10-01','2026-10-02')
        self.assertIn(b'02-10-26 00:01',values['2026-10-01']);self.assertNotIn(b'02-10-26 08:00',values['2026-10-01'])
        login=b'date_dubai,Agent,Login Duration,session_count,First Login,Last Logout\n01-10-26,Gadira Soliman,01:00:00,1,08:00,09:00\n02-10-26,Gadira Soliman,01:00:00,1,08:00,09:00\n'
        values=split_bp_report(login,'login_logout','2026-10-01','2026-10-02')
        self.assertNotIn(b'02-10-26,Gadira',values['2026-10-01']);self.assertIn(b'02-10-26,Gadira',values['2026-10-02'])

    def test_one_range_download_saves_all_days_and_maps_confirmed_spelling(self):
        runtime=Runtime(Database(sqlite_path=self.root/'test.sqlite'));sources=Sources(runtime);client=MagicMock();client.state.return_value={}
        raw=(AUX+'Gadira Soliman,60,Ready,01-10-26 08:00,01-10-26 08:01,a,\nGadira Soliman,60,Ready,02-10-26 08:00,02-10-26 08:01,b,\n').encode()
        with runtime.workspace(mutate=True) as (root,persist),rosters.scope(self.root,'all','2026-10-01','2026-10-02'):
            with patch.object(sources,'client',return_value=client),patch.object(sources,'bp',return_value=raw) as download:
                result=sources.collect(root,persist,'brightpattern','2026-10-01',{'report':'aux','to':'2026-10-02'})
            self.assertEqual(result['state'],'done');self.assertEqual(result['days'],2);download.assert_called_once()
            self.assertEqual(download.call_args.kwargs['through'],'2026-10-02')
            for day in ('2026-10-01','2026-10-02'):
                self.assertIn(b'Gadira Soliman',(root/'source-reports'/day/'brightpattern-aux.csv').read_bytes())
                self.assertTrue(rosters.source_supported(root,day,'Gadera Soliman','aux'))

    def test_invalid_range_never_replaces_an_earlier_snapshot(self):
        runtime=Runtime(Database(sqlite_path=self.root/'test.sqlite'));sources=Sources(runtime);client=MagicMock();client.state.return_value={}
        raw=(AUX+'Gadira Soliman,60,Ready,01-10-26 08:00,01-10-26 08:01,a,\nGadira Soliman,60,Ready,03-10-26 08:00,03-10-26 08:01,b,\n').encode()
        with runtime.workspace(mutate=True) as (root,persist):
            target=root/'source-reports/2026-10-01/brightpattern-aux.csv';target.parent.mkdir(parents=True);target.write_bytes(b'previous-snapshot')
            with patch.object(sources,'client',return_value=client),patch.object(sources,'bp',return_value=raw):
                result=sources.collect(root,persist,'brightpattern','2026-10-01',{'report':'aux','to':'2026-10-02'})
            self.assertEqual(result['state'],'partial');self.assertEqual(target.read_bytes(),b'previous-snapshot')
            self.assertFalse((root/'source-reports/2026-10-02/brightpattern-aux.csv').exists())

    def test_saved_roster_gains_alias_without_changing_identity_or_career(self):
        value=rosters.defaults();row=next(r for r in value['agents'] if r['name']=='Gadera Soliman');ident=row['id']
        for channel in ('aux','chat','hr'):row[channel]=['Gadera Soliman']
        folder=self.root/'rosters';folder.mkdir();(folder/'agents.json').write_text(json.dumps(value))
        with rosters.scope(self.root,'outbound','2026-10-01'):
            self.assertEqual(rosters.aliases('hr').get('Gadira Soliman'),'Gadera Soliman')
            self.assertIn(('gadira','Gadira Soliman'),rosters.bp_agents())
        self.assertEqual(rosters.find(self.root,'Gadera Soliman')['id'],ident)

    def test_range_limit_is_enforced_before_vendor_access(self):
        sources=Sources(MagicMock())
        with patch.object(sources,'client') as vendor:
            with self.assertRaisesRegex(ValueError,'31 days'):sources.collect(self.root,MagicMock(),'brightpattern','2026-10-01',{'to':'2026-11-01','report':'aux'})
            vendor.assert_not_called()

if __name__=='__main__':unittest.main()
