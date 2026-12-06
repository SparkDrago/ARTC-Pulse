import base64
import json
import os
import sys
import unittest
import threading
from datetime import datetime
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from cloud_store import Database
from cloud_runtime import Runtime,allowed
from cloud_engine import Engine
from cloud_zoho import Zoho
from cloud_sources import project_csv,project_chat
from crm_actions import phone_token
from state_io import write
from test_pilot import TestDirectory
from test_supervisor_fair_play import FairPlayTests
import fair_play as fair


class CloudRuntimeTests(unittest.TestCase):
    def test_export_mode_completes_reallocation_without_any_direct_roster_post(self):
        from test_roster_import import workbook,LEGENDS,NOW
        from roster_import import parse
        from crm import rules
        from native_reports import AGENTS
        from datetime import timedelta
        owners=rules()['owner_ids'];day=NOW.date().isoformat()
        class Frozen(datetime):
            @classmethod
            def now(cls,tz=None):return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)
        payload={'data':[{'id':str(9000+i),'Owner':{'id':owners['Neha Singh']},'Brand':'Suzuki','Lead_Status':'Not Contacted','Created_Date':'2026-10-01','No_Answer':None,'Modified_Time':NOW.isoformat()} for i in range(10)],'info':{'more_records':False}}
        zoho=MagicMock();zoho.schema_checked=True
        def backlog(ids=None,root=None):return {'data':json.loads(json.dumps([r for r in payload['data'] if ids is None or r['id'] in ids])),'info':{'more_records':False}}
        def update(arguments,modified):
            row=arguments['body']['data'][0];self.assertEqual(set(row),{'id','Owner'});self.assertEqual(arguments['body']['trigger'],[])
            next(r for r in payload['data'] if r['id']==row['id'])['Owner']=row['Owner']
            return {'data':[{'status':'success','code':'SUCCESS','details':{'id':row['id'],'Modified_Time':NOW.isoformat()}}]}
        zoho.backlog.side_effect=backlog;zoho.update_owner.side_effect=update;engine=Engine(self.db)
        with patch('cloud_engine.datetime',Frozen),patch('fair_play.datetime',Frozen),patch('roster_import.datetime',Frozen),self.rt.workspace(mutate=True) as (root,persist):
            value=parse(workbook(),day,LEGENDS,'supervisor',NOW);write(root/'schedules/2026-10.json',value)
            fair.configure(root,{'mode':'manual','roster_source':'supervisor-export','excluded_agents':['Neha Singh'],'eligibility_revision':fair.settings(root)['eligibility_revision']})
            fair.write(root,'runs/2026-10-20-'+('e'*32)+'.json',{'id':'prior','state':'complete','verified':True,'started_at':(NOW-timedelta(days=1)).isoformat(),'assignments':{r['id']:'Neha Singh' for r in payload['data']},'changes':[]})
            with patch('cloud_engine.Zoho',return_value=zoho),patch.object(engine.sources,'collect',side_effect=AssertionError('No direct roster POST')) as collect,patch.object(engine,'report_crm',return_value=[]):
                result=engine.distribute(root,persist,'a'*32,int(NOW.timestamp()),int((NOW+timedelta(minutes=30)).timestamp()))
            collect.assert_not_called();self.assertEqual(result['state'],'complete',result.get('message'));self.assertEqual(result['availability_changes'],10);self.assertEqual(result['success_count'],10)
        self.assertTrue(all(r['Owner']['id'] not in (owners['Neha Singh'],owners[fair.JAFFAR]) for r in payload['data']))

    def test_supervisor_stop_halts_allocation_after_current_owner_and_reports_progress(self):
        from test_roster_import import workbook,LEGENDS,NOW
        from roster_import import parse
        from crm import rules
        from native_reports import AGENTS
        from datetime import timedelta
        owners=rules()['owner_ids'];day=NOW.date().isoformat()
        class Frozen(datetime):
            @classmethod
            def now(cls,tz=None):return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)
        payload={'data':[{'id':str(9000+i),'Owner':{'id':owners['Neha Singh']},'Brand':'Suzuki','Lead_Status':'Not Contacted','Created_Date':'2026-10-01','No_Answer':None,'Modified_Time':NOW.isoformat()} for i in range(10)],'info':{'more_records':False}}
        zoho=MagicMock();zoho.schema_checked=True;stop_after=[]
        def backlog(ids=None,root=None):return {'data':json.loads(json.dumps([r for r in payload['data'] if ids is None or r['id'] in ids])),'info':{'more_records':False}}
        def update(arguments,modified):
            row=arguments['body']['data'][0];self.assertEqual(set(row),{'id','Owner'});self.assertEqual(arguments['body']['trigger'],[])
            next(r for r in payload['data'] if r['id']==row['id'])['Owner']=row['Owner']
            if not stop_after:self.db.put('op-cancel:'+'a'*32,{'at':1});stop_after.append(row['id'])
            return {'data':[{'status':'success','code':'SUCCESS','details':{'id':row['id'],'Modified_Time':NOW.isoformat()}}]}
        zoho.backlog.side_effect=backlog;zoho.update_owner.side_effect=update;engine=Engine(self.db)
        with patch('cloud_engine.datetime',Frozen),patch('fair_play.datetime',Frozen),patch('roster_import.datetime',Frozen),self.rt.workspace(mutate=True) as (root,persist):
            value=parse(workbook(),day,LEGENDS,'supervisor',NOW);write(root/'schedules/2026-10.json',value)
            fair.configure(root,{'mode':'manual','roster_source':'supervisor-export','excluded_agents':['Neha Singh'],'eligibility_revision':fair.settings(root)['eligibility_revision']})
            fair.write(root,'runs/2026-10-20-'+('e'*32)+'.json',{'id':'prior','state':'complete','verified':True,'started_at':(NOW-timedelta(days=1)).isoformat(),'assignments':{r['id']:'Neha Singh' for r in payload['data']},'changes':[]})
            with patch('cloud_engine.Zoho',return_value=zoho),patch.object(engine.sources,'collect',side_effect=AssertionError('No direct roster POST')) as collect,patch.object(engine,'report_crm',return_value=[]):
                result=engine.distribute(root,persist,'a'*32,int(NOW.timestamp()),int((NOW+timedelta(minutes=30)).timestamp()))
            collect.assert_not_called();self.assertNotEqual(result['state'],'complete');self.assertIn('Stopped by a supervisor',result.get('message',''))
            self.assertEqual(zoho.update_owner.call_count,1)  # stopped before the second owner change
        progress=self.db.cache('op-progress:'+'a'*32)['data'];self.assertEqual((progress['phase'],progress['done'],progress['total']),('Moving lead owners',1,10))
        return
        self.assertTrue(all(r['Owner']['id'] not in (owners['Neha Singh'],owners[fair.JAFFAR]) for r in payload['data']))

    def test_inactive_zoho_recipient_is_skipped_and_never_receives_leads(self):
        from test_roster_import import workbook,LEGENDS,NOW
        from roster_import import parse
        from crm import rules
        from native_reports import AGENTS
        from datetime import timedelta
        owners=rules()['owner_ids'];day=NOW.date().isoformat()
        class Frozen(datetime):
            @classmethod
            def now(cls,tz=None):return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)
        payload={'data':[{'id':str(9000+i),'Owner':{'id':owners['Neha Singh']},'Brand':'Suzuki','Lead_Status':'Not Contacted','Created_Date':'2026-10-01','No_Answer':None,'Modified_Time':NOW.isoformat()} for i in range(10)],'info':{'more_records':False}}
        zoho=MagicMock();zoho.schema_checked=True;zoho.skipped=['Taufeeq Ahmed']
        def backlog(ids=None,root=None):return {'data':json.loads(json.dumps([r for r in payload['data'] if ids is None or r['id'] in ids])),'info':{'more_records':False}}
        def update(arguments,modified):
            row=arguments['body']['data'][0];self.assertEqual(set(row),{'id','Owner'});self.assertEqual(arguments['body']['trigger'],[])
            next(r for r in payload['data'] if r['id']==row['id'])['Owner']=row['Owner']
            return {'data':[{'status':'success','code':'SUCCESS','details':{'id':row['id'],'Modified_Time':NOW.isoformat()}}]}
        zoho.backlog.side_effect=backlog;zoho.update_owner.side_effect=update;engine=Engine(self.db)
        with patch('cloud_engine.datetime',Frozen),patch('fair_play.datetime',Frozen),patch('roster_import.datetime',Frozen),self.rt.workspace(mutate=True) as (root,persist):
            value=parse(workbook(),day,LEGENDS,'supervisor',NOW);write(root/'schedules/2026-10.json',value)
            fair.configure(root,{'mode':'manual','roster_source':'supervisor-export','excluded_agents':['Neha Singh'],'eligibility_revision':fair.settings(root)['eligibility_revision']})
            fair.write(root,'runs/2026-10-20-'+('e'*32)+'.json',{'id':'prior','state':'complete','verified':True,'started_at':(NOW-timedelta(days=1)).isoformat(),'assignments':{r['id']:'Neha Singh' for r in payload['data']},'changes':[]})
            with patch('cloud_engine.Zoho',return_value=zoho),patch.object(engine.sources,'collect',side_effect=AssertionError('No direct roster POST')) as collect,patch.object(engine,'report_crm',return_value=[]):
                result=engine.distribute(root,persist,'a'*32,int(NOW.timestamp()),int((NOW+timedelta(minutes=30)).timestamp()))
            collect.assert_not_called();self.assertEqual(result['state'],'complete',result.get('message'));self.assertEqual(result['success_count'],10)
            self.assertEqual(zoho.schema.call_args.kwargs['skip_inactive'],True);self.assertIn(owners['Taufeeq Ahmed'],zoho.schema.call_args.kwargs['recipient_ids'])  # candidate, skipped by live Zoho status
        self.assertTrue(all(r['Owner']['id'] not in (owners['Neha Singh'],owners[fair.JAFFAR],owners['Taufeeq Ahmed']) for r in payload['data']))

    def test_verified_native_export_uses_only_legends_and_never_queues_workbook(self):
        from cloud_sources import Sources
        from test_roster_import import workbook,LEGENDS,NOW
        source=Sources(self.rt);client=MagicMock();client.api.return_value=LEGENDS
        self.rt.secret('greythr',{'session':{'access_token':'synthetic-only'},'state':'unavailable'})
        payload={'provider':'greythr','action':'import_roster','date':'2026-10-21','verified_today':True,'file_base64':base64.b64encode(workbook()).decode()}
        with patch('cloud_sources.CLIENTS',{'greythr':MagicMock(return_value=client)}),patch('cloud_sources.datetime') as clock,patch('roster_import.datetime') as parser_clock:
            clock.now.return_value=NOW;clock.fromisoformat=datetime.fromisoformat;parser_clock.now.return_value=NOW;parser_clock.strptime=datetime.strptime
            result=Engine(self.db).action('/api/connections',payload,'supervisor','f'*32)
        self.assertTrue(result['saved']);client.api.assert_called_once_with('/v3/api/attendance/shift-roster/legends');client.login.assert_not_called();client.check.assert_not_called()
        with self.rt.workspace() as (root,_):
            value=json.loads((root/'schedules/2026-10.json').read_text());self.assertNotIn('PRIVATE',json.dumps(value))
            self.assertEqual(fair.settings(root)['roster_source'],'supervisor-export');self.assertTrue(fair.export_ready(root,'2026-10-21',NOW))
        with self.db.transaction() as query:stored=query.execute('SELECT body FROM pulse_jobs').fetchone()['body']
        self.assertNotIn('file_base64',stored);self.assertNotIn(payload['file_base64'],stored)

    def test_roster_download_failure_updates_connection_and_keeps_previous_snapshot(self):
        from cloud_sources import Sources
        from source_clients import Challenge
        sources=Sources(self.rt);client=MagicMock();client.state.return_value={'access_token':'synthetic-only'}
        client.collect_month.side_effect=Challenge('login','GreytHR roster access returned HTTP 403. Reconnect and verify shift-roster permission.')
        self.rt.secret('greythr',{'state':'connected','session':{}})
        self.rt.put('schedules/2026-10.json',b'{"previous":"verified"}')
        with self.rt.workspace(mutate=True) as (root,persist),patch.object(sources,'client',return_value=client):
            with self.assertRaises(Challenge):sources.collect(root,persist,'greythr','2026-10-13')
            self.assertEqual((root/'schedules/2026-10.json').read_bytes(),b'{"previous":"verified"}')
        saved=self.rt.secret('greythr');self.assertEqual(saved['state'],'needs_sign_in')
        self.assertIn('HTTP 403',saved['message']);self.assertEqual(saved['verification']['challenge'],'login')

    def test_saved_but_rejected_greythr_session_does_not_enable_distribution(self):
        engine=Engine(self.db);self.rt.secret('zoho',{'refresh_token':'synthetic-only'})
        self.rt.secret('greythr',{'state':'unavailable','password':'synthetic-only'})
        self.assertFalse(engine.view('/api/fair-play?date=2026-10-13')['connection_ready'])
        self.rt.secret('greythr',{'state':'connected','session':{'access_token':'synthetic-only'}})
        self.assertTrue(engine.view('/api/fair-play?date=2026-10-13')['connection_ready'])

    def test_postgres_literal_percent_sql_does_not_bind_an_empty_tuple(self):
        import types
        connection=MagicMock();driver=types.ModuleType('psycopg');driver.connect=MagicMock(return_value=connection)
        rows=types.ModuleType('psycopg.rows');rows.dict_row=object()
        db=Database.__new__(Database);db.url='postgresql://synthetic-only';db.path=None
        with patch.dict(sys.modules,{'psycopg':driver,'psycopg.rows':rows}):
            with db.transaction() as q:
                q.execute("DELETE FROM pulse_cache WHERE key LIKE '/api/%'")
                q.execute('SELECT value FROM pulse_cache WHERE key=?',('/api/analytics',))
        self.assertEqual(connection.execute.call_args_list[0].args,("DELETE FROM pulse_cache WHERE key LIKE '/api/%'",))
        self.assertEqual(connection.execute.call_args_list[1].args,('SELECT value FROM pulse_cache WHERE key=%s',('/api/analytics',)))
        connection.commit.assert_called_once();connection.rollback.assert_not_called()

    def test_single_brightpattern_report_resumes_the_same_saved_job(self):
        from cloud_sources import Sources
        from source_clients import SourceError
        import rosters
        sources=Sources(self.rt);client=MagicMock();client.state.return_value={}
        ident='11111111-2222-3333-4444-555555555555'
        raw=b'Agent,Duration Sec,Activity Label,Entry Date,End Date,Session ID,detail\nArya Mohite,60,Ready,13-10-26 08:00,13-10-26 08:01,synthetic-session,\n'
        def run(payload,**options):
            if options.get('job') is None:
                options['on_job'](ident)
                raise SourceError('BrightPattern report is still pending. Its job is saved and will be resumed on retry.')
            self.assertEqual(options['job'],ident);return raw
        client.run.side_effect=run
        with self.rt.workspace(mutate=True) as (root,persist),rosters.scope(root,'all','2026-10-13'):
            with patch.object(sources,'client',return_value=client),patch('bp_reports.payload',return_value=b'synthetic-job'):
                body={'report':'aux'}
                first=sources.collect(root,persist,'brightpattern','2026-10-13',body)
                self.assertEqual(first['state'],'pending');self.assertEqual(first['pending_report'],'aux')
                second=sources.collect(root,persist,'brightpattern','2026-10-13',body)
                self.assertEqual(second['completed_reports'],['aux']);self.assertEqual(second['state'],'done')
                self.assertIn('Arya Mohite',(root/'source-reports/2026-10-13/brightpattern-aux.csv').read_text())
                self.assertFalse((root/'source-reports/2026-10-13/brightpattern-surveys.csv').exists())
        self.assertEqual(client.run.call_count,2)

    def test_invalid_report_is_rejected_before_vendor_access(self):
        e=Engine(self.db)
        with patch.object(e.sources,'client') as vendor:
            with self.rt.workspace(mutate=True) as (root,persist):
                with self.assertRaisesRegex(ValueError,'Choose AUX'):
                    e.sources.collect(root,persist,'twixor','2026-10-13',{'report':'aux'})
            vendor.assert_not_called()

    def test_terminal_vendor_failure_keeps_snapshot_but_discards_failed_job_pointer(self):
        from cloud_sources import Sources
        from source_clients import ReportExecutionError
        self.rt.secret('bp-report:2026-10-13:login_logout',{'id':'11111111-2222-3333-4444-555555555555','created':int(__import__('time').time())})
        sources=Sources(self.rt);client=MagicMock();client.run.side_effect=ReportExecutionError('BrightPattern report failed')
        with patch('bp_reports.payload',return_value=b'synthetic'):
            with self.assertRaises(ReportExecutionError):sources.bp(client,'2026-10-13','login_logout')
        self.assertEqual(self.rt.secret('bp-report:2026-10-13:login_logout'),{})

    def test_provider_status_reads_only_metadata_and_distinguishes_complete_days(self):
        for name in ('aux','surveys','login_logout'):
            self.rt.put('source-reports/2026-10-13/brightpattern-'+name+'.csv',b'synthetic')
        self.rt.put('source-reports/2026-10-14/brightpattern-aux.csv',b'synthetic')
        with patch('cloud_runtime.Runtime.workspace',side_effect=AssertionError('No report hydration')):
            view=Engine(self.db).view('/api/connections')
        reports=view['sources']['brightpattern']['reports']
        self.assertEqual(reports['latest_complete'],'2026-10-13');self.assertEqual(reports['complete_periods'],1)

    def test_supabase_marketplace_url_preserves_credentials_tls_and_pooler(self):
        from cloud_store import postgres_url
        value='postgresql://postgres.example:secret%40value@aws-0-us-east-1.pooler.supabase.com:6543/postgres?sslmode=require&supa=base-pooler.vercel&pgbouncer=true'
        normalized=postgres_url(value)
        self.assertIn('secret%40value@',normalized);self.assertIn(':6543/postgres',normalized)
        self.assertTrue(normalized.endswith('?sslmode=require'));self.assertNotIn('supa=',normalized);self.assertNotIn('pgbouncer=',normalized)
    def setUp(self):
        self.tmp=TestDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Database(sqlite_path=Path(self.tmp.name)/'cloud.sqlite')
        self.env=patch.dict(os.environ,{'PULSE_DATA_KEY':'synthetic-cloud-encryption-key-123456789','PULSE_TEMP_ROOT':self.tmp.name});self.env.start();self.addCleanup(self.env.stop)
        self.rt=Runtime(self.db)

    def test_compressed_artifacts_and_old_uncompressed_data_both_restore(self):
        from cloud_runtime import seal,artifact_bytes
        raw=b'Agent,Duration\n'+b'Neha Singh,60\n'*1000
        self.rt.put('source-reports/2026-10-13/brightpattern-aux.csv',raw)
        with self.db.transaction() as q:stored=q.execute('SELECT value FROM pulse_artifacts').fetchone()['value']
        self.assertLess(len(stored),len(raw));self.assertEqual(artifact_bytes(stored),raw)
        self.assertEqual(artifact_bytes(seal({'bytes':base64.b64encode(raw).decode()})),raw)

    def test_read_workspace_fetches_only_requested_files_or_report_dates(self):
        self.rt.put('rosters/agents.json',b'{"version":1,"agents":[]}')
        for day in ('2026-10-12','2026-10-13'):
            self.rt.put('source-reports/'+day+'/brightpattern-aux.csv',b'header\n')
        with self.rt.workspace(files={'rosters/agents.json'}) as (root,_):
            self.assertTrue((root/'rosters/agents.json').exists());self.assertFalse((root/'source-reports').exists())
        with self.rt.workspace(report_range=('2026-10-13','2026-10-13')) as (root,_):
            self.assertFalse((root/'source-reports/2026-10-12').exists());self.assertTrue((root/'source-reports/2026-10-13/brightpattern-aux.csv').exists())
        with self.assertRaises(ValueError):
            with self.rt.workspace(mutate=True,files={'rosters/agents.json'}):pass

    def test_secret_and_checkpoint_are_encrypted_and_survive_new_runtime(self):
        self.rt.secret('zoho',{'refresh_token':'synthetic-secret'})
        with self.rt.workspace(mutate=True) as (root,persist):write(root/'fair-play/settings.json',{'mode':'manual'})
        with self.db.transaction() as q:
            value=q.execute('SELECT value FROM pulse_secrets').fetchone()['value']
        self.assertNotIn('synthetic-secret',value)
        with Runtime(self.db).workspace() as (root,persist):self.assertEqual(json.loads((root/'fair-play/settings.json').read_text()),{'mode':'manual'})

    def test_parallel_mutation_and_expired_fence_are_rejected(self):
        with self.rt.workspace(mutate=True) as (root,persist):
            with self.assertRaisesRegex(ValueError,'running'):
                with Runtime(self.db).workspace(mutate=True):pass
            with self.db.transaction() as q:q.execute('UPDATE pulse_leases SET expires=0')
            with self.assertRaisesRegex(ValueError,'expired'):write(root/'fair-play/settings.json',{})

    def test_claim_survives_cold_start_and_cannot_repeat(self):
        with self.rt.workspace(mutate=True) as (root,persist):write(root/'fair-play/2026-10-13.json',{'state':'running'},True)
        with self.rt.workspace(mutate=True) as (root,persist):
            with self.assertRaisesRegex(ValueError,'claimed'):write(root/'fair-play/2026-10-13.json',{'state':'running'},True)

    def test_untrusted_paths_and_private_files_are_excluded(self):
        for path in ('../secrets','credentials.dpapi','source-reports/2026-10-13/raw.json','fair-play/../credentials.json'):
            self.assertFalse(allowed(path))
            with self.assertRaises(ValueError):self.rt.put(path,b'private')

    def test_manual_actions_execute_once_and_never_queue_credentials(self):
        e=Engine(self.db);ident='a'*32
        body={'provider':'twixor','action':'login','username':'synthetic-user','password':'synthetic-private'}
        with patch.object(e,'execute',return_value={'saved':True}) as run:
            e.action('/api/connections',body,'supervisor',ident);e.action('/api/connections',body,'supervisor',ident)
            self.assertEqual(run.call_count,1)
        with self.db.transaction() as q:stored=q.execute('SELECT body FROM pulse_jobs').fetchone()['body']
        self.assertNotIn('synthetic',stored)

    def test_failed_claim_is_not_replayed(self):
        e=Engine(self.db)
        with patch.object(e,'execute',side_effect=TimeoutError()) as run:
            with self.assertRaises(ValueError):e.action('/api/fair-play/request',{},'supervisor','b'*32)
            with self.assertRaisesRegex(ValueError,'claimed'):e.action('/api/fair-play/request',{},'supervisor','b'*32)
            self.assertEqual(run.call_count,1)

    def test_recovery_blocks_distribution_and_reenabling_before_reconciliation(self):
        e=Engine(self.db);self.db.put('cloud-recovery',{'incomplete':True})
        with self.assertRaisesRegex(ValueError,'reconciled'):
            e.action('/api/fair-play/settings',{'enabled':True},'supervisor','c'*32)
        with self.assertRaisesRegex(ValueError,'recovery'):
            e.action('/api/fair-play/request',{},'supervisor','d'*32)

    def test_connection_check_does_not_materialize_historical_reports(self):
        e=Engine(self.db);self.rt.put('source-reports/2026-10-13/brightpattern-aux.csv',b'Agent,Duration Sec\n')
        def check(root,persist,body):
            self.assertFalse((root/'source-reports').exists());return {'saved':True}
        with patch.object(e.sources,'action',side_effect=check):
            e.action('/api/connections',{'provider':'brightpattern','action':'check'},'supervisor','e'*32)

    def test_native_cloud_views_do_not_invoke_bridge(self):
        e=Engine(self.db);self.db.put('execution-mode',{'mode':'cloud-manual'})
        value=e.view('/api/supervisor?date=2026-10-13')
        self.assertEqual(len(value['agents']),10);self.assertTrue(e.active())

    def test_pause_is_effective_during_an_active_operation(self):
        e=Engine(self.db)
        with self.rt.workspace(mutate=True):
            result=e.execute('/api/fair-play/settings',{'enabled':False},'a'*32,0,100)
            self.assertTrue(result['saved']);self.assertTrue(self.db.cache('cloud-allocation-paused')['data']['paused'])
        self.assertFalse(e.view('/api/fair-play?date=2026-10-13')['settings']['enabled'])

    def test_owner_adapter_rejects_other_fields_or_workflows(self):
        z=Zoho(self.rt);z.schema_checked=True;z.write_owner_ids={fair.rules()['owner_ids']['Neha Singh']}
        row={'id':'1000','Owner':{'id':fair.rules()['owner_ids']['Neha Singh']}}
        valid={'path_variables':{'module':'Leads'},'body':{'data':[row],'trigger':[],'skip_feature_execution':[{'name':'cadences'}]}}
        with patch.object(z,'api',return_value={'data':[]}) as api:
            z.update_owner(valid,'2026-10-12T10:00:00+04:00');self.assertEqual(api.call_args.args[2],'PUT');self.assertIn('If-Unmodified-Since',api.call_args.args[3])
        for value in ({**valid,'body':{**valid['body'],'trigger':['workflow']}},{**valid,'body':{**valid['body'],'data':[{**row,'Lead_Status':'Assigned'}]}}):
            with self.assertRaises(ValueError):z.update_owner(value,'date')

    def test_oauth_is_browser_bound_and_consumed_once(self):
        z=Zoho(self.rt);z.configure({'region':'US','client_id':'synthetic-client-id','client_secret':'synthetic-private-client'})
        from urllib.parse import urlsplit,parse_qs
        url,cookie=z.authorize('https://artc-pulse.vercel.app','supervisor');state=parse_qs(urlsplit(url).query)['state']
        with self.assertRaisesRegex(ValueError,'another browser'):z.callback({'state':state},'pulse_zoho=wrong')
        with self.assertRaisesRegex(ValueError,'already used'):z.callback({'state':state},cookie)

    def test_voice_projection_hashes_contacts_and_drops_names(self):
        secret=b's'*32;raw=b'callId,start_time,caller_phone_type,callee_phone_type,talk_time,queue_time,survey_csat,survey_fcr,from_phone,original_destination_phone,Last_Name,email\n100,2026-10-13T10:00:00+04:00,INTERNAL,EXTERNAL,10,1,,,+971501234567,+971501234567,private customer,private@example.com\n'
        value=project_csv(raw,'surveys',secret)
        self.assertNotIn(b'971501234567',value);self.assertNotIn(b'private',value)
        self.assertIn(('hmac:'+phone_token('+971501234567',secret)).encode(),value)

    def test_chat_projection_preserves_dedup_and_response_evidence(self):
        raw=json.dumps({'pulse_projection':1,'status':'CLOSED','rows':[{'Status':'CLOSED','Started Date':'2026-10-13T10:00:00+04:00','Customer Phone Number':'+971501234567','Customer Name':'private','Agent':'Ahmed','Agent PickUp FR Duration':'10','Agent PickUp FR Duration(Formatted)':'00:10','First Response Time (FR)':'2026-10-13T10:00:10+04:00'}]}).encode()
        value=project_chat(raw,'CLOSED',b's'*32)
        self.assertNotIn(b'971501234567',value);self.assertNotIn(b'private',value)
        row=json.loads(value)['rows'][0];self.assertEqual(row['Agent PickUp FR Duration'],'10');self.assertTrue(row['Customer Phone Number'].startswith('hmac:'))


class PerOwnerCheckpointTests(unittest.TestCase):
    setUp=FairPlayTests.setUp
    roster=FairPlayTests.roster
    payload=FairPlayTests.payload

    def test_successful_partial_owner_is_protected_and_future_work_blocks(self):
        p=fair.prepare(self.root,self.payload(),self.day,self.now);fair.begin(self.root,p['id'],self.now)
        run=fair.read(self.root,self.day+'.json',{});change=run['changes'][0]
        response={'data':[{'status':'success','code':'SUCCESS','details':{'id':change['id'],'Modified_Time':self.now.isoformat()}}]}
        fair.record_one(self.root,self.day,0,response)
        with self.assertRaises(ValueError):fair.record_one(self.root,self.day,0,response)
        fair.finish(self.root,self.day,error='interrupted')
        self.assertIn(change['id'],fair.allocation_locks(self.root));self.assertTrue(fair.unresolved_audit(self.root))

    def test_recheck_preserves_acknowledged_rows_but_stops_on_pending_human_edit(self):
        value=self.payload();p=fair.prepare(self.root,value,self.day,self.now);fair.begin(self.root,p['id'],self.now)
        run=fair.read(self.root,self.day+'.json',{});change=run['changes'][0]
        fair.record_one(self.root,self.day,0,{'data':[{'status':'success','code':'SUCCESS','details':{'id':change['id']}}]})
        ids={r['id'] for r in run['changes']};fresh={'data':[r for r in value['data'] if r['id'] in ids],'info':{'more_records':False}}
        row=next(r for r in fresh['data'] if r['id']==change['id']);row['Owner']={'id':self.owners[change['to']]};row['Modified_Time']=self.now.isoformat()
        args=fair.batch(self.root,self.day,0,fresh,self.now,allow_acknowledged=True)
        self.assertNotIn(change['id'],[r['id'] for r in args['body']['data']])
        next(r for r in fresh['data'] if r['id']!=change['id'])['Modified_Time']=self.now.isoformat()
        with self.assertRaisesRegex(ValueError,'changed'):fair.batch(self.root,self.day,0,fresh,self.now,allow_acknowledged=True)

    def test_audit_preserves_partial_protection_after_external_human_handoff(self):
        value=self.payload();p=fair.prepare(self.root,value,self.day,self.now);fair.begin(self.root,p['id'],self.now)
        run=fair.read(self.root,self.day+'.json',{});change=run['changes'][0]
        fair.record_one(self.root,self.day,0,{'data':[{'status':'success','code':'SUCCESS','details':{'id':change['id']}}]})
        fair.finish(self.root,self.day,error='interrupted')
        row=next(r for r in value['data'] if r['id']==change['id']);row['Owner']={'id':'999999999999'}
        with self.assertRaises(ValueError):fair.project(value)
        fair.audit(self.root,self.day,value)
        self.assertFalse(fair.unresolved_audit(self.root));self.assertIn(change['id'],fair.allocation_locks(self.root))

    def test_missing_owner_timestamp_does_not_earn_qualification_credit(self):
        import crm_actions
        from datetime import timedelta
        p=self.root/'fair-play'/ (self.day+'.json');p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps({'started_at':self.now.isoformat(),'finished_at':(self.now+timedelta(minutes=2)).isoformat(),'results':[{'id':'1000','success':True}]}))
        def payload(at):return {'data':[{'id':'1000','Modified_By':{'id':self.owners['Neha Singh']},'Modified_Time':at.isoformat(),'Phone':'+971501234567'}],'info':{'more_records':False}}
        crm_actions.save(self.root,payload(self.now+timedelta(minutes=1)),self.day,self.day)
        self.assertEqual(json.loads((self.root/'crm/actions.json').read_text())['rows'],[])
        crm_actions.save(self.root,payload(self.now+timedelta(minutes=5)),self.day,self.day)
        self.assertEqual(len(json.loads((self.root/'crm/actions.json').read_text())['rows']),1)


class CloudManualHttpTests(unittest.TestCase):
    def test_outbound_page_and_reports_are_a_separate_team(self):
        code,page=self.request('/outbound');self.assertEqual(code,200);self.assertIn('/outbound-panel.js',page);self.assertIn('id="outbound-panel"',page)
        code,view=self.request('/api/outbound?from=2026-10-13&to=2026-10-13')
        self.assertEqual(code,200);self.assertEqual(view['podium']['group'],'outbound')
        self.assertEqual({a['name'] for a in view['agents']},{'Arya Mohite','Gadera Soliman','Moustafa Hawaash'})
        self.assertEqual(view['qualification_calls']['state'],'not_applicable');self.assertNotIn('crm',view);self.assertNotIn('live',view);self.assertNotIn('crm',view);self.assertNotIn('live',view)

    def test_supervisor_can_save_dynamic_reporting_rosters(self):
        code,view=self.request('/api/rosters');self.assertEqual(code,200);self.assertEqual(len(view['agents']),10)
        body={'name':'New Reporting Agent','group':'outbound','calls':['new_reporting_agent'],'aux':[],'chat':[],'hr':[],'revision':view['revision']}
        code,result=self.request('/api/rosters',body)
        self.assertEqual(code,200);self.assertTrue(result['saved'])
        self.assertIn('New Reporting Agent',self.request('/api/auth/accounts')[1]['roster'])
        with self.db.transaction() as q:value=q.execute("SELECT value FROM pulse_artifacts WHERE path='rosters/agents.json'").fetchone()['value']
        self.assertNotIn('New Reporting Agent',value)

    def test_outbound_agent_receives_only_their_team_and_own_private_progress(self):
        from rosters import OUTBOUND
        self.auth.save_account({'username':'arya','password':'synthetic-temporary-only','role':'agent','agent':'Arya Mohite'},self.user,roster=OUTBOUND)
        token,user=self.auth.login({'username':'arya','password':'synthetic-temporary-only'},'test-agent')
        self.auth.change_password({'current':'synthetic-temporary-only','password':'synthetic-personal-only'},user)
        self.token,self.user=self.auth.login({'username':'arya','password':'synthetic-personal-only'},'test-agent')
        code,view=self.request('/api/podium?from=2026-10-13&to=2026-10-13')
        self.assertEqual(code,200);self.assertEqual(view['podium']['own_agent'],'Arya Mohite')
        self.assertEqual(view['podium']['group'],'outbound')
        other=next(a for a in view['podium']['agents'] if a['name']=='Gadera Soliman')
        self.assertEqual(other['metrics'],{});self.assertNotIn('verified_days',other['career'])
        for path in ('/api/rosters','/api/outbound','/api/podium?group=qualifiers'):
            self.assertEqual(self.request(path)[0],403,path)
        self.assertEqual(self.request('/api/career/sync',{'from':'2026-10-13','to':'2026-10-13'})[0],403)

    def setUp(self):
        from auth import Auth
        from cloud_server import create_server
        self.tmp=TestDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.db=Database(sqlite_path=self.root/'http.sqlite')
        self.env=patch.dict(os.environ,{'PULSE_DATA_KEY':'synthetic-cloud-encryption-key-123456789','PULSE_TEMP_ROOT':self.tmp.name,'PULSE_SETUP_KEY':'s'*40})
        self.env.start();self.addCleanup(self.env.stop)
        self.auth=Auth(self.db,'s'*40);self.auth.setup({'key':'s'*40,'username':'supervisor','password':'synthetic-password-only'})
        self.token,self.user=self.auth.login({'username':'supervisor','password':'synthetic-password-only'},'test-ip')
        self.db.put('execution-mode',{'mode':'cloud-manual'})
        self.server=create_server(('127.0.0.1',0),self.db)
        self.origin=f'http://127.0.0.1:{self.server.server_port}';self.server.pulse_origin=self.origin
        os.environ['PULSE_PUBLIC_ORIGIN']=self.origin
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)

    def request(self,path,body=None,ident='a'*32):
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        headers={'Cookie':'pulse_session='+self.token,'Origin':self.origin,'X-Pulse-Token':self.user['csrf'],'X-Pulse-Request':ident}
        if body is not None:headers['Content-Type']='application/json'
        request=Request(self.origin+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with urlopen(request) as response:
                raw=response.read();return response.status,json.loads(raw) if response.headers.get('Content-Type','').startswith('application/json') else raw.decode()
        except HTTPError as e:return e.code,json.loads(e.read())

    def test_manual_page_and_api_work_without_local_bridge(self):
        code,page=self.request('/connections');self.assertEqual(code,200);self.assertIn('Online · manual sync',page)
        code,state=self.request('/api/connections');self.assertEqual(code,200);self.assertEqual(state['mode'],'cloud-manual')
        self.assertEqual(set(state['sources']),{'brightpattern','twixor','greythr','frappe'})
        self.assertFalse(state['zoho']['connected'])
        code,health=self.request('/api/health');self.assertEqual(code,200);self.assertEqual(health['mode'],'cloud-manual')

    def test_recovery_import_requires_setup_key_empty_destination_and_closed_activation(self):
        code,_=self.request('/api/recovery/import',{'action':'begin','key':'wrong'});self.assertEqual(code,400)
        code,_=self.request('/api/recovery/import',{'action':'begin','key':'s'*40});self.assertEqual(code,400)
        self.db.put('execution-mode',{'mode':'staged'})
        code,_=self.request('/api/recovery/import',{'action':'begin','key':'s'*40});self.assertEqual(code,400)
        with self.db.transaction() as q:q.execute('DELETE FROM pulse_users');q.execute('DELETE FROM pulse_sessions')
        code,_=self.request('/api/recovery/import',{'action':'begin','key':'s'*40});self.assertEqual(code,200)
        code,_=self.request('/api/recovery/import',{'action':'artifacts','key':'s'*40,'artifacts':[{'path':'../secret','bytes':'YQ=='}]});self.assertEqual(code,400)
        from auth import password_hash
        code,value=self.request('/api/recovery/import',{'action':'accounts','key':'s'*40,'accounts':[{'username':'restored','password':password_hash('synthetic-password-only'),'role':'supervisor','agent':None,'active':1,'must_change':0}]})
        self.assertEqual(code,200);self.assertEqual(value['accounts'],1)
        token,user=self.auth.login({'username':'restored','password':'synthetic-password-only'},'restored-ip')
        self.assertEqual(user['role'],'supervisor')
        self.db.put('execution-mode',{'mode':'cloud-manual'})
        code,_=self.request('/api/recovery/import',{'action':'accounts','key':'s'*40,'accounts':[]});self.assertEqual(code,400)

    def test_http_settings_persist_and_automatic_mode_is_rejected(self):
        code,_=self.request('/api/fair-play/settings',{'citroen_primary':'Neha Singh','mode':'manual'})
        self.assertEqual(code,200)
        code,view=self.request('/api/fair-play?date=2026-10-13');self.assertEqual(code,200);self.assertEqual(view['settings']['citroen_primary'],'Neha Singh')
        code,_=self.request('/api/fair-play/settings',{'mode':'scheduled'},'b'*32);self.assertEqual(code,400)

    def test_oauth_return_page_is_public_and_secrets_are_not_in_general_jobs(self):
        code,page=self.request('/zoho-return?result=connected');self.assertEqual(code,200);self.assertIn('/zoho-return.js',page)
        code,_=self.request('/api/connections',{'provider':'zoho','action':'configure','region':'US','client_id':'synthetic-client-id','client_secret':'synthetic-client-secret'})
        self.assertEqual(code,200)
        with self.db.transaction() as q:body=q.execute('SELECT body FROM pulse_jobs').fetchone()['body']
        self.assertNotIn('synthetic-client-secret',body)
        self.assertEqual(Runtime(self.db).secret('zoho')['client_secret'],'synthetic-client-secret')


if __name__=='__main__':unittest.main()

# Helper bindings above deliberately do not import the baseline tests into discovery.
del FairPlayTests
