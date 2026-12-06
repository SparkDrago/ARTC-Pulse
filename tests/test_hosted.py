import csv
import json
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from auth import Auth,AGENTS,agent_report,digest
from cloud_store import Database
from cloud_api import Handler,canonical,safe_result
from test_pilot import TestDirectory
from test_shift_activity import ShiftActivityTests
import fair_play
from shift_activity import day_view,review,call_number

class HostedTests(unittest.TestCase):
    def setUp(self):
        tmp=TestDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.db=Database(sqlite_path=self.root/'cloud.sqlite3');self.auth=Auth(self.db,'s'*40)
        self.auth.setup({'key':'s'*40,'username':'supervisor','password':'synthetic-password-only'})

    def agent(self):
        self.auth.save_account({'username':'ahmed','password':'synthetic-agent-only','role':'agent','agent':AGENTS[4]}, {'username':'supervisor'})
        token,user=self.auth.login({'username':'ahmed','password':'synthetic-agent-only'},'test-ip')
        return token,user

    def test_setup_closes_after_first_account(self):
        with self.assertRaises(ValueError):self.auth.setup({'key':'s'*40,'username':'another','password':'synthetic-password-only'})

    def test_password_and_session_storage_is_not_plaintext(self):
        token,_=self.agent()
        with self.db.transaction() as db:
            row=db.execute("SELECT password FROM pulse_users WHERE username='ahmed'").fetchone()
            session=db.execute('SELECT token FROM pulse_sessions').fetchone()
        self.assertNotIn('synthetic',row['password']);self.assertEqual(session['token'],digest(token))
        self.assertEqual(self.auth.session('pulse_session='+token)['agent'],AGENTS[4])

    def test_disabled_or_reset_account_revokes_sessions(self):
        token,_=self.agent()
        self.auth.save_account({'username':'ahmed','role':'agent','agent':AGENTS[4],'active':False},{'username':'supervisor'})
        self.assertIsNone(self.auth.session('pulse_session='+token))

    def test_unknown_roster_binding_is_rejected(self):
        with self.assertRaises(ValueError):self.auth.save_account({'username':'sales','password':'synthetic-password-only','role':'agent','agent':'Sales user'},{'username':'supervisor'})

    def test_change_password_revokes_all_sessions(self):
        token,user=self.agent();self.auth.change_password({'current':'synthetic-agent-only','password':'new-synthetic-password'},user)
        self.assertIsNone(self.auth.session('pulse_session='+token))
        _,new=self.auth.login({'username':'ahmed','password':'new-synthetic-password'},'test-ip');self.assertFalse(new['must_change'])

    def test_login_throttles_repeated_failure(self):
        for _ in range(10):
            with self.assertRaises(ValueError):self.auth.login({'username':'unknown','password':'wrong-password'},'test-ip')
        with self.assertRaisesRegex(ValueError,'Too many'):self.auth.login({'username':'supervisor','password':'synthetic-password-only'},'test-ip')

    def test_agent_projection_does_not_expose_other_details(self):
        agents=[{'name':n,'metrics':{'chats_handled':{'value':500+i}},'calls':800+i,'score':90,'rank':i+1,'components':{},'achievements':[],'reasons':['private'],'level':'Star','xp':900,'state':'Ranked'} for i,n in enumerate(AGENTS)]
        result=agent_report({'podium':{'agents':agents,'from':'2026-10-01','to':'2026-10-12'},'crm':{'secret':'no'}},AGENTS[4])
        self.assertEqual(result['own']['calls'],804)
        other=result['podium']['agents'][0];self.assertNotIn('calls',other);self.assertFalse(other['metrics']);self.assertNotIn('crm',result)

    def test_job_idempotency_and_claim_once_under_concurrency(self):
        body={'date':'2026-10-13','ids':['x'],'decision':'approved'};ident='a'*32
        self.db.enqueue('/api/schedules/review',body,'supervisor',ident)
        self.db.enqueue('/api/schedules/review',body,'supervisor',ident)
        with ThreadPoolExecutor(4) as pool:results=list(pool.map(lambda _:self.db.claim(),range(4)))
        self.assertEqual(sum(r is not None for r in results),1);self.assertIsNone(self.db.claim())
        with self.assertRaises(ValueError):self.db.enqueue('/api/schedules/review',{'different':True},'supervisor',ident)

    def test_expired_manual_job_is_never_claimed(self):
        self.db.enqueue('/api/fair-play/request',{},'supervisor','a'*32,duration=-1)
        self.assertIsNone(self.db.claim());self.assertEqual(self.db.job('a'*32)['state'],'expired')

    def test_number_results_are_purged_and_not_in_snapshot(self):
        self.db.enqueue('call-number',{},'supervisor','a'*32,duration=0);self.db.claim()
        self.db.finish('a'*32,{'number':'0000000000'})
        with patch('cloud_store.time.time',return_value=time.time()+2):
            self.db.purge();self.assertIsNone(self.db.job('a'*32)['result']['number'])
            with self.db.transaction() as db:self.assertIsNone(db.execute('SELECT result FROM pulse_jobs WHERE id=?',('a'*32,)).fetchone()['result'])
        projection=safe_result('read',{'notes':['Metric explanations'],'agents':[{'name':AGENTS[4],'phone':'0000000000','email':'fixture','token':'fixture','source_ids':['fixture']} ]})
        self.assertEqual(projection['agents'],[{'name':AGENTS[4]}]);self.assertIn('notes',projection)

    def test_hosted_manual_request_preserves_id_date_expiry(self):
        now=datetime(2026,10,27,12,0,tzinfo=fair_play.DUBAI);created=now-timedelta(minutes=20);ident='a'*32
        external={'id':ident,'created':int(created.timestamp()),'expires':int((created+timedelta(minutes=30)).timestamp())}
        result=fair_play.request_now(self.root,now=now,external=external)
        self.assertEqual(result['id'],ident);self.assertLessEqual(datetime.fromisoformat(result['expires_at']),created+timedelta(minutes=30))
        self.assertEqual(fair_play.request_now(self.root,now=now,external=external)['id'],ident)
        with self.assertRaises(ValueError):fair_play.request_now(self.root,now=now+timedelta(minutes=15),external=external)

class HostedHttpTests(HostedTests):
    def setUp(self):
        super().setUp()
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.server.pulse_db=self.db
        self.origin=f'http://127.0.0.1:{self.server.server_port}';self.server.pulse_origin=self.origin
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.env=patch.dict('os.environ',{'PULSE_PUBLIC_ORIGIN':self.origin,'PULSE_SETUP_KEY':'s'*40});self.env.start();self.addCleanup(self.env.stop)

    def request(self,path,body=None,cookie='',csrf='',headers=None):
        h={'Origin':self.origin,'Cookie':cookie,'X-Pulse-Token':csrf}
        if body is not None:h['Content-Type']='application/json'
        h.update(headers or {})
        req=Request(self.origin+path,data=json.dumps(body).encode() if body is not None else None,headers=h)
        try:
            with urlopen(req) as r:return r.status,json.loads(r.read()),r.headers
        except HTTPError as e:return e.code,json.loads(e.read()),e.headers

    def test_agent_http_cannot_access_operational_routes(self):
        token,user=self.agent();cookie='pulse_session='+token
        # Force password change remains enforced before data access.
        code,_,_=self.request('/api/podium',cookie=cookie);self.assertEqual(code,403)
        self.auth.change_password({'current':'synthetic-agent-only','password':'new-synthetic-password'},user)
        token,user=self.auth.login({'username':'ahmed','password':'new-synthetic-password'},'test-ip');cookie='pulse_session='+token
        for path in ('/api/analytics','/api/schedules/day?date=2026-10-13','/api/fair-play','/api/auth/accounts','/api/jobs/'+('a'*32),'/api/schedules/call-number?date=2026-10-13&id='+('a'*32)):
            self.assertEqual(self.request(path,cookie=cookie)[0],403,path)
        self.assertEqual(self.request('/api/fair-play/request',{},cookie,user['csrf'],{'X-Pulse-Request':'a'*32})[0],403)

    def test_login_cookie_and_csrf_origin_guards(self):
        code,data,headers=self.request('/api/auth/login',{'username':'supervisor','password':'synthetic-password-only'})
        self.assertEqual(code,200);self.assertIn('HttpOnly',headers['Set-Cookie']);self.assertIn('SameSite=Strict',headers['Set-Cookie'])
        cookie=headers['Set-Cookie'].split(';')[0];code,b,_=self.request('/api/bootstrap',cookie=cookie)
        self.assertEqual(code,200)
        self.assertEqual(self.request('/api/fair-play/request',{},cookie,'bad',{'X-Pulse-Request':'a'*32})[0],403)
        self.assertEqual(self.request('/api/fair-play/request',{},cookie,b['csrf'],{'Origin':'https://other.example','X-Pulse-Request':'a'*32})[0],403)
        self.assertEqual(self.request('/api/fair-play/request',{},cookie,b['csrf'],{'X-Pulse-Request':'a'*32})[0],202)

    def test_unpaired_worker_cannot_read_queue(self):
        self.assertEqual(self.request('/api/worker/poll',{'status':{}},headers={'Authorization':'Bearer invalid'})[0],401)

    def test_supervisor_cannot_send_vendor_credentials_to_queue(self):
        token,user=self.auth.login({'username':'supervisor','password':'synthetic-password-only'},'test-ip')
        code,_,_=self.request('/api/connections',{'provider':'twixor','action':'login','password':'fixture'},'pulse_session='+token,user['csrf'],{'X-Pulse-Request':'a'*32})
        self.assertEqual(code,400);self.assertIsNone(self.db.claim())

class BatchReviewTests(ShiftActivityTests):
    def test_batch_is_atomic_and_deduplicated(self):
        self.fixture([('Neha Singh',540,550,'Personal',600),('Neha Singh',600,610,'Coaching',600)])
        events=day_view(self.root,self.day)['events'];ids=[e['id'] for e in events if e['reason'] in ('Personal','Coaching')]
        with self.assertRaises(ValueError):review(self.root,{'date':self.day,'ids':ids+['changed'],'decision':'approved'})
        self.assertFalse((self.root/'schedules/activity-reviews.json').exists())
        r=review(self.root,{'date':self.day,'ids':ids+ids,'decision':'approved'})
        self.assertEqual(r['count'],2);self.assertEqual(self.score(r['day'])['unapproved_minutes'],0)

    def test_number_is_only_in_on_demand_lookup(self):
        folder=self.fixture([]);path=folder/'brightpattern-aux.csv'
        with path.open(newline='',encoding='utf-8') as f:reader=csv.DictReader(f);fields=reader.fieldnames;rows=list(reader)
        call={**rows[0],'Activity Label':'Outbound Call','detail':'0000000000','Entry Date':'09-10-26 10:00','End Date':'09-10-26 10:02','Duration Sec':'120'};rows.append(call)
        with path.open('w',newline='',encoding='utf-8') as f:writer=csv.DictWriter(f,fields);writer.writeheader();writer.writerows(rows)
        v=day_view(self.root,self.day);event=next(e for e in v['events'] if e['kind']=='call')
        self.assertNotIn('0000000000',json.dumps(v));self.assertEqual(call_number(self.root,self.day,event['id'])['number'],'0000000000')
        rows[-1]['detail']='Private customer text'
        with path.open('w',newline='',encoding='utf-8') as f:writer=csv.DictWriter(f,fields);writer.writeheader();writer.writerows(rows)
        self.assertIsNone(call_number(self.root,self.day,event['id'])['number'])

if __name__=='__main__':unittest.main()
