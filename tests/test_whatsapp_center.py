import json
import os
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from test_pilot import TestDirectory
from cloud_store import Database
from cloud_runtime import Runtime
from whatsapp_center import Center,event,project,normalize_twixor,normalize_karix,TwixorObservedProvider

FIXTURES=Path(__file__).parent/'fixtures/whatsapp'

class WhatsAppTests(unittest.TestCase):
    def setUp(self):
        temp=TestDirectory();self.addCleanup(temp.cleanup)
        self.env=patch.dict(os.environ,{'PULSE_DATA_KEY':'synthetic-whatsapp-test-key-only-1234567890'});self.env.start();self.addCleanup(self.env.stop)
        self.db=Database(sqlite_path=Path(temp.name)/'wa.sqlite');Runtime(self.db);self.center=Center(self.db)
        self.user={'username':'supervisor','role':'supervisor','agent':None};self.roster=['Demo A','Demo B']

    def test_fixture_retains_first_of_three_customer_messages(self):
        frames=[json.loads(s) for s in (FIXTURES/'twixor_ws_redacted.jsonl').read_text().splitlines()]
        events=[e for f in frames for e in normalize_twixor(f)]
        self.assertEqual(len(events),4)
        chat=project(events,1791441313)[0]
        clock=chat['obligations'][0]
        self.assertEqual(clock['kind'],'reply');self.assertEqual(clock['started'],1791441013)
        self.assertEqual(clock['deadline'],1791441193);self.assertEqual(clock['escalation'],1791441313)
        self.assertTrue(clock['escalated'])
        self.assertEqual(chat['state'],'waiting_reply')

    def test_typing_and_aggregate_frames_do_not_create_conversations(self):
        for f in [{'action':'chatTyping','content':[{'chatId':'x'}]},{'action':'monitorChat','noOfActiveChats':0},{'action':'onOpen'}]:self.assertEqual(normalize_twixor(f),[])

    def test_unverified_enterprise_actor_cannot_clear_human_reply(self):
        frame={'action':'agentReplyChat','content':[{'response':{'chat':{'chatId':'x','messages':[{'actionType':3,'actionId':'x','actedOn':'2026-10-08T06:00:00Z','actionBy':1,'message':'bot'}]},'users':[{'id':1,'type':'MOC_CUSTOMER'}]}}]}
        self.assertEqual(normalize_twixor(frame),[])

    def test_reorder_duplicates_bot_notes_and_transfer_preserve_deadline(self):
        es=[event('1','c','queued',100),event('2','c','accepted',115,actor='A'),event('3','c','agent',125),event('4','c','customer',140),event('5','c','customer',150),event('6','c','note',160),event('7','c','bot',170),event('8','c','transfer',180,actor='B')]
        a=project(es,325);b=project(list(reversed(es))+es,325)
        self.assertEqual(a,b);clock=a[0]['obligations'][-1]
        self.assertEqual(clock['started'],140);self.assertEqual(clock['deadline'],320)
        self.assertTrue(clock['breached']);self.assertFalse(clock['escalated']);self.assertEqual(a[0]['owner'],'B')

    def test_first_response_starts_at_queue_not_pickup_and_does_not_duplicate_wait(self):
        es=[event('1','c','queued',100),event('2','c','accepted',120),event('3','c','customer',140)]
        c=project(es,230)[0];self.assertEqual(len(c['obligations']),2)
        self.assertEqual(c['obligations'][1]['deadline'],220);self.assertEqual(c['state'],'waiting_reply')

    def test_unknown_initial_message_has_no_pickup_or_first_response_clock(self):
        c=project([event('1','c','customer',100)],1000,True)[0]
        self.assertEqual(c['state'],'evidence_incomplete');self.assertEqual(c['obligations'],[])

    def test_closure_stops_alerting_without_passing_unanswered_obligation(self):
        c=project([event('1','c','queued',100),event('2','c','closed',500)],800)[0]
        self.assertTrue(c['closed']);self.assertTrue(all(o['resolution']=='closed_unanswered' and not o['escalated'] for o in c['obligations']))

    def test_conflicting_duplicate_requires_reconciliation(self):
        with self.assertRaises(ValueError):project([event('same','c','customer',100),event('same','c','agent',100)],200)

    def test_karix_seconds_milliseconds_and_queue_semantics(self):
        p={'channel':'WABA','events':{'eventType':'User initiated','timestamp':'1573480550'},'eventContent':{'message':{'id':'x','from':'redacted','to':'redacted'}}}
        e=normalize_karix(p);self.assertEqual(e['at'],1573480550);self.assertFalse(e['queue_confirmed']);self.assertNotIn('from',e)
        p['events']={'eventType':'DELIVERY EVENTS','timestamp':'1573480550000','mid':'x'};p['notificationAttributes']={'status':'Delivered'}
        e=normalize_karix(p);self.assertEqual(e['at'],1573480550);self.assertEqual(e['status'],'delivered')

    def command(self,action,revision,ident='a'*32,**v):return self.center.command(self.user,self.roster,{'mode':'simulator','action':action,'revision':revision,**v},ident)

    def test_command_dedupe_survives_restart_and_does_not_replay(self):
        result=self.command('send',0,chat='demo-002',text='Synthetic reply')
        replay=self.command('send',0,chat='demo-002',text='Synthetic reply')
        self.assertEqual(result['revision'],replay['revision']);self.assertEqual(len(replay['commands']),1)
        restored=Center(self.db).view(self.user,self.roster,'simulator')
        self.assertTrue(any(m['body']=='Synthetic reply' for c in restored['conversations'] for m in c['messages']))
        with self.db.transaction() as q:raw=q.execute('SELECT value FROM pulse_whatsapp').fetchone()['value']
        self.assertNotIn('Synthetic reply',raw)

    def test_failed_pending_and_unknown_sends_never_satisfy_sla(self):
        for revision,outcome in enumerate(['pending','failed','unknown']):
            d=self.command('send',revision,str(revision)*32,chat='demo-002',text='Not acknowledged',outcome=outcome)
            c=next(c for c in d['conversations'] if c['id']=='demo-002')
            self.assertTrue(any(o['kind']=='reply' and o['resolved'] is None for o in c['obligations']))
            self.assertNotIn('Not acknowledged',json.dumps(c))

    def test_command_id_cannot_change_meaning(self):
        self.command('presence',0,presence='busy')
        with self.assertRaises(ValueError):self.command('presence',0,presence='available')

    def test_concurrent_claims_only_one_revision_wins(self):
        def claim(i):
            try:self.command('claim',0,str(i)*32,chat='demo-001');return True
            except ValueError:return False
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(claim,[1,2]))
        self.assertEqual(sum(results),1)

    def test_agent_cannot_read_live_or_edit_coverage(self):
        agent={'username':'agent','role':'agent','agent':'Demo A'}
        with self.assertRaises(ValueError):self.center.view(agent,self.roster,'live')
        with self.assertRaises(ValueError):self.center.command(agent,self.roster,{'mode':'simulator','action':'coverage','revision':0,'primary':'Demo A','backup':'Demo B'},'b'*32)

    def test_live_mutations_are_rejected(self):
        with self.assertRaises(ValueError):self.center.command(self.user,self.roster,{'mode':'live','action':'send','text':'NO'},'a'*32)

    def test_demo_workspaces_are_isolated(self):
        self.command('send',0,chat='demo-002',text='Only my demo')
        other=self.center.view({**self.user,'username':'another'},self.roster,'simulator')
        self.assertNotIn('Only my demo',json.dumps(other));self.assertEqual(other['revision'],0)

    def test_invalid_coverage_same_primary_backup_is_rejected(self):
        with self.assertRaises(ValueError):self.command('coverage',0,primary='Demo A',backup='Demo A')

    def test_authorized_readonly_content_is_encrypted_and_ids_hidden_with_failure_retention(self):
        source=Mock();sample={'events':[event('private-id','private-chat','customer',time.time(),body='PRIVATE CUSTOMER CONTENT',actor='private-person')],'captured_at':time.time(),'counts':{'noOfActiveChats':2},'unknown_actions':[]}
        with patch.object(TwixorObservedProvider,'collect',return_value=sample):first=self.center.collect(self.user,self.roster,source)
        self.assertIn('PRIVATE CUSTOMER CONTENT',json.dumps(first));
        with self.db.transaction() as q:self.assertNotIn('PRIVATE CUSTOMER CONTENT',q.execute("SELECT value FROM pulse_whatsapp WHERE scope='live'").fetchone()['value'])
        self.assertNotIn('private-chat',json.dumps(first));self.assertEqual(first['health']['state'],'partial')
        with patch.object(TwixorObservedProvider,'collect',side_effect=TimeoutError()):last=self.center.collect(self.user,self.roster,source)
        self.assertEqual(first['conversations'],last['conversations']);self.assertEqual(last['health']['state'],'unavailable')

    def test_socket_uses_observed_read_only_messages_and_closes(self):
        socket=Mock();socket.recv.side_effect=[json.dumps({'action':'onOpen'}),json.dumps({'action':'monitorChat','noOfActiveChats':3}),None]
        with self.assertRaises(Exception):TwixorObservedProvider().collect(Mock(token='synthetic-only'),Mock(return_value=socket))
        sent=[json.loads(x.args[0])['action'] for x in socket.send.call_args_list]
        self.assertEqual(sent,['auth','monitorChat','ping','unsubscribeMonitorChat']);socket.close.assert_called_once()

    def test_fixture_pickup_difference_is_preserved(self):
        value=json.loads((FIXTURES/'twixor_history_redacted.json').read_text());row=value['response']['chats'][0]
        derived=row['pickedUpTime']['$date']-row['startedOn']['$date']
        self.assertEqual(derived,18412);self.assertEqual(row['pickedUpInterval'],18417)

    def test_first_view_and_first_command_keep_original_demo_event_times(self):
        first=self.center.view(self.user,self.roster,'simulator')
        after=self.command('presence',0,presence='busy')
        self.assertEqual([c['messages'] for c in first['conversations']],[c['messages'] for c in after['conversations']])

class WhatsAppHTTPTests(unittest.TestCase):
    def setUp(self):
        WhatsAppTests.setUp(self)
        import threading
        from cloud_server import create_server
        from auth import Auth
        auth=Auth(self.db,'s'*40);auth.setup({'key':'s'*40,'username':'supervisor','password':'synthetic-password-only'})
        self.admin_token,self.admin=auth.login({'username':'supervisor','password':'synthetic-password-only'},'test')
        auth.save_account({'username':'testagent','password':'synthetic-agent-only','role':'agent','agent':'Taufeeq Ahmed'},{'username':'supervisor'},roster=['Taufeeq Ahmed'])
        with self.db.transaction() as q:q.execute('UPDATE pulse_users SET must_change=0 WHERE username=?',('testagent',))
        self.agent_token,self.agent=auth.login({'username':'testagent','password':'synthetic-agent-only'},'test')
        self.server=create_server(('127.0.0.1',0),self.db)
        self.origin='http://127.0.0.1:'+str(self.server.server_port);self.server.pulse_origin=self.origin
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def request(self,path,body=None,token=None,csrf=None,origin=None):
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        headers={}
        if token:headers['Cookie']='pulse_session='+token
        if body is not None:headers.update({'Origin':origin or self.origin,'Content-Type':'application/json','X-Pulse-Token':csrf or '','X-Pulse-Request':'a'*32})
        try:
            with urlopen(Request(self.origin+path,data=json.dumps(body).encode() if body is not None else None,headers=headers),timeout=10) as r:return r.status,json.load(r)
        except HTTPError as r:return r.code,json.load(r)

    def test_live_and_simulator_endpoints_require_a_session(self):
        self.assertEqual(self.request('/api/whatsapp')[0],401)

    def test_agent_cannot_access_supervisor_monitor_or_retired_simulator(self):
        self.assertEqual(self.request('/api/whatsapp?mode=live',token=self.agent_token)[0],403)
        code,data=self.request('/api/whatsapp?mode=simulator',token=self.agent_token)
        self.assertEqual(code,403);self.assertIn('supervisor',data['error'].lower())
        self.assertEqual(self.request('/api/whatsapp/refresh',{},self.agent_token,self.agent['csrf'])[0],403)

    def test_commands_enforce_csrf_origin_and_live_write_block(self):
        body={'mode':'simulator','action':'claim','revision':0,'chat':'demo-001'}
        self.assertEqual(self.request('/api/whatsapp/command',body,self.admin_token,'wrong')[0],403)
        self.assertEqual(self.request('/api/whatsapp/command',body,self.admin_token,self.admin['csrf'],'https://wrong.example')[0],403)
        self.assertEqual(self.request('/api/whatsapp/command',{**body,'mode':'live'},self.admin_token,self.admin['csrf'])[0],410)
        code,data=self.request('/api/whatsapp/command',body,self.admin_token,self.admin['csrf'])
        self.assertEqual(code,410);self.assertIn('monitoring only',data['error'])

if __name__=='__main__':unittest.main()
