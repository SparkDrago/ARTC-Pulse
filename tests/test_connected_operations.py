"""Roster changes and read-only operational monitoring share one source of truth."""
import json,os,sys,time,unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from test_pilot import TestDirectory
from cloud_store import Database
from cloud_runtime import Runtime,seal
from cloud_engine import Engine
from source_clients import DUBAI,SourceError,BrightPattern
from whatsapp_center import Center,event,history_sample
import rosters,fair_play,crm,cloud_live

class ConnectedOperationsTests(unittest.TestCase):
    def setUp(self):
        folder=TestDirectory();self.addCleanup(folder.cleanup);self.root=Path(folder.name)
        env=patch.dict(os.environ,{'PULSE_DATA_KEY':'synthetic-connected-tests-only-key-1234567890'});env.start();self.addCleanup(env.stop)
        self.db=Database(sqlite_path=self.root/'test.sqlite');self.rt=Runtime(self.db);self.engine=Engine(self.db)
        self.day=datetime.now(DUBAI).date().isoformat()

    def archive(self,name):
        row=rosters.find(self.root,name)
        rosters.save(self.root,{'id':row['id'],'action':'archive','revision':rosters.public(self.root)['revision']},'test supervisor')
        self.rt.put('rosters/agents.json',(self.root/'rosters/agents.json').read_bytes())

    def test_archive_removes_current_scopes_and_fair_play_but_keeps_history(self):
        self.archive('Hend Georgy')
        with rosters.scope(self.root,'qualifiers','2026-10-01',self.day,active_only=True):self.assertNotIn('Hend Georgy',rosters.names())
        with rosters.scope(self.root,'qualifiers','2026-10-01','2026-10-02'):self.assertIn('Hend Georgy',rosters.names())
        context=fair_play.context(self.root,self.day)
        self.assertNotIn('Hend Georgy',[r['name'] for r in context['agents']])
        self.assertNotIn('Hend Georgy',fair_play.snapshot(self.root,self.day)['roster'])
        self.assertIsNone(self.engine.agent_group('Hend Georgy'))
        # Still collect this owner's remaining backlog and retain its immutable ID.
        self.assertIn(crm.rules(self.root)['owner_ids']['Hend Georgy'],crm.queries(crm.rules(self.root))['pending'])

    def test_current_report_and_podium_exclude_archived_even_for_past_period(self):
        self.archive('Hend Georgy')
        result=self.engine.view('/api/analytics?from=2026-10-01&to=2026-10-02')
        self.assertNotIn('Hend Georgy',[r['name'] for r in result['agents']])
        self.assertNotIn('Hend Georgy',[r['name'] for r in result['podium']['agents']])

    def test_availability_uses_archive_and_dated_override_without_inventing_absence(self):
        self.archive('Hend Georgy')
        saved={'overrides':{self.day+':Neha Singh':{'kind':'sick','intervals':[]}},'break_dates':{},'break_weekdays':{},'history':[]}
        self.rt.put('schedules/supervisor.json',json.dumps(saved).encode())
        people={p['name']:p for p in self.engine.chat_context()['people']}
        self.assertEqual(people['Hend Georgy']['label'],'Archived')
        self.assertTrue(people['Neha Singh']['unavailable'])
        self.assertFalse(people['Taufeeq Ahmed']['unavailable'])
        self.assertIn('Unknown',people['Taufeeq Ahmed']['label'])

    def test_crm_refresh_is_aggregate_read_only_and_failure_keeps_snapshot(self):
        zoho=Mock();zoho.coql.return_value={'data':[],'info':{'more_records':False}}
        zoho.fields=[{'api_name':'Created_Date','data_type':'date'},{'api_name':'Lead_Status','data_type':'picklist'},{'api_name':'No_Answer','data_type':'text'}]
        with patch('cloud_engine.Zoho',return_value=zoho):result=self.engine.execute('/api/crm/refresh',{},'a'*32,0,0)
        self.assertEqual(result['crm']['totals'],{'pending':0,'overdue':0})
        self.assertEqual(zoho.coql.call_count,3);zoho.update_owner.assert_not_called()  # pending, overdue, overlap
        with self.rt.workspace(files={'crm/current.json'}) as (root,_):before=(root/'crm/current.json').read_bytes()
        zoho.coql.side_effect=[{'data':[],'info':{'more_records':False}},SourceError('unavailable')]
        with patch('cloud_engine.Zoho',return_value=zoho),self.assertRaises(SourceError):self.engine.execute('/api/crm/refresh',{},'b'*32,0,0)
        with self.rt.workspace(files={'crm/current.json'}) as (root,_):self.assertEqual((root/'crm/current.json').read_bytes(),before)

    def test_archived_backlog_is_separate_from_current_recipient_rows(self):
        self.archive('Hend Georgy');owner=crm.rules()['owner_ids']['Hend Georgy']
        crm.save(self.root,{'pending':{'data':[{'Owner':{'id':owner},'total':3}],'info':{'more_records':False}},'overdue':{'data':[],'info':{'more_records':False}}})
        value=crm.operational_snapshot(self.root)
        self.assertEqual(value['totals']['pending'],3)
        self.assertEqual(value['inactive_owners'][0]['name'],'Hend Georgy')
        self.assertNotIn('Hend Georgy',[r['name'] for r in value['agents']])

    def test_history_paginates_uses_real_handler_and_never_infers_from_responder(self):
        context={'people':[{'name':'Demo A','aliases':['Demo A']}]}
        chat={'chatId':'private-chat','handlingAgent':1,'state':2,'messages':[{'actionId':'m','actionType':3,'actionBy':2,'actedOn':'2026-10-27T10:00:00Z','message':'Synthetic greeting'}]}
        client=Mock(token='synthetic-only');users=[{'uId':1,'type':'MOC_ENTERPRISE','name':'Demo A'},{'uId':2,'type':'MOC_ENTERPRISE','name':'Other responder'}]
        client.json.side_effect=[{'status':True,'response':{'chats':[chat],'users':users,'more':True}},{'status':True,'response':{'chats':[],'users':users,'more':False}},{'status':True,'response':{'chats':[],'users':[],'more':False}},{'status':True,'response':{'chats':[],'users':[],'more':False}}]
        value=history_sample(client,context)
        self.assertEqual(client.json.call_count,4);self.assertEqual(value['details'][0]['owner'],'Demo A')
        self.assertIn('state=3',client.json.call_args_list[-1].args[0])
        self.assertIn('from=1',client.json.call_args_list[1].args[0])
        self.assertNotIn('private-chat',json.dumps(value['history']))
        self.assertIsNone(value['events'][0]['actor'])

    def test_incomplete_history_is_not_an_empty_success(self):
        client=Mock(token='synthetic');client.json.return_value={'status':True,'response':{'chats':[],'more':True}}
        with self.assertRaises(SourceError):history_sample(client,{})

    def test_chat_availability_alert_requires_recent_assignment_and_preserves_partial_label(self):
        center=Center(self.db);now=time.time();user={'role':'supervisor','username':'test'}
        state={'events':[],'health':{'captured_at':now,'counts':{'noOfMissedChats':2}},'details':{'reference':{'owner':'Demo A','observed_at':now,'provider_state':2,'assignment_known':True}}}
        context={'people':[{'name':'Demo A','label':'Archived','unavailable':True}]}
        view=center.result(state,1,'live',user,[],context)
        self.assertTrue(view['conversations'][0]['unavailable_owner']);self.assertTrue(view['conversations'][0]['partial'])
        self.assertEqual({i['kind'] for i in view['incidents']},{'availability','missed_count'})
        state['details']['reference']['observed_at']=now-80
        old=center.result(state,1,'live',user,[],context)
        self.assertFalse(old['conversations'][0]['unavailable_owner']);self.assertTrue(old['conversations'][0]['assignment_stale'])

    def test_message_view_expires_without_inventing_queue_clocks(self):
        center=Center(self.db);now=time.time()
        state={'events':[event('old','private','customer',now-90000,body='Expired content')],'health':{'state':'partial'}}
        self.assertEqual(center.result(state,0,'live',{'role':'supervisor'},[],{})['conversations'],[])

    def test_export_readiness_requires_active_qualifiers_and_keeps_strict_freshness(self):
        from roster_import import fresh
        self.archive('Hend Georgy')
        names=[r['name'] for r in rosters.active_members(self.root,'qualifiers')]
        value={'source':'supervisor-export','complete':True,'verified_on':self.day,'collected_at':datetime.now(DUBAI).isoformat(),'days':[{'name':n,'date':self.day} for n in names]}
        folder=self.root/'schedules';folder.mkdir();(folder/(self.day[:7]+'.json')).write_text(json.dumps(value),encoding='utf-8')
        self.assertTrue(fair_play.export_ready(self.root,self.day))
        value['days'].pop();(folder/(self.day[:7]+'.json')).write_text(json.dumps(value),encoding='utf-8')
        self.assertFalse(fair_play.export_ready(self.root,self.day))

    def test_bp_network_close_after_auth_start_has_distinct_safe_diagnostic(self):
        WebSocketConnectionClosedException=type('WebSocketConnectionClosedException',(Exception,),{})
        socket=Mock();socket.recv.side_effect=WebSocketConnectionClosedException('PRIVATE provider detail')
        with self.assertRaises(WebSocketConnectionClosedException) as caught:cloud_live.brightpattern(Mock(token=Mock(return_value='synthetic'),agent_server=None),Mock(return_value=socket))
        code,message=cloud_live.failure(caught.exception)
        self.assertEqual(code,'queue_session');self.assertNotIn('PRIVATE',message);self.assertIn('authenticate',message)

if __name__=='__main__':unittest.main()
