import unittest,sys,json,threading
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from analytics import call_records,voice_summary,chat_summary,dates
from greythr import project,GreytHR
from native_reports import AGENTS
from source_clients import SourceError,Cancelled,BrightPattern
from connections import Connections
from test_pilot import TestDirectory

class AnalyticsTests(unittest.TestCase):
    def row(self,**kw):
        r=dict(callId='a',start_time='10/10/26 8:00:00 AM GST',caller_phone_type='EXTERNAL',callee_phone_type='INTERNAL',talk_time='0',hold_time='0',acw_time='0',queue_time='29',disposition='ABANDONED_QUEUE',Brand='Suzuki',from_phone='test-a',original_destination_phone='test-b')
        r.update(kw);return r
    def test_dedup_first_direction_last_disposition_any_talk(self):
        r=call_records([self.row(talk_time='10'),self.row(caller_phone_type='INTERNAL',callee_phone_type='INTERNAL',talk_time='0',disposition='SELF_SERVICE')])
        self.assertEqual(len(r),1);self.assertEqual(r[0]['kind'],'Inbound');self.assertEqual(r[0]['answered'],1);self.assertEqual(r[0]['callback'],0)
    def test_sla_strict_threshold_work_hours_and_offered(self):
        rows=[self.row(queue_time='30'),self.row(callId='b',start_time='10/10/26 6:00:00 PM GST'),self.row(callId='c',start_time='10/10/26 6:00:01 PM GST'),self.row(callId='d',disposition='ABANDONED')]
        r=voice_summary(call_records(rows));self.assertEqual(r['offered'],2);self.assertEqual(r['sla_pct'],50);self.assertEqual(r['abandoned'],2)
    def test_recovery_later_attempt_not_necessarily_answered(self):
        r=call_records([self.row(),self.row(callId='b',start_time='10/11/26 8:00:00 AM GST')]);self.assertTrue(r[0]['recovered']);self.assertFalse(r[1]['recovered'])
        r=call_records([self.row(),self.row(callId='b',start_time='10/11/26 8:00:01 AM GST')]);self.assertFalse(r[0]['recovered'])
    def test_midnight_noon_and_cross_day(self):
        r=call_records([self.row(start_time='10/10/26 12:00:00 AM GST'),self.row(callId='b',start_time='10/10/26 12:00:00 PM GST')]);self.assertEqual([x['hour'] for x in r],[0,12])
    def test_surveys_missing_and_false_denominators(self):
        r=voice_summary(call_records([self.row(survey_csat='5',survey_fcr='true'),self.row(callId='b',survey_fcr='false'),self.row(callId='c')]))
        self.assertEqual(r['csat'],5);self.assertEqual(r['csat_responses'],1);self.assertEqual(r['fcr'],50)
    def test_chat_rating_and_three_minute_customer_wait(self):
        base={'Rating':'5 stars','Department':'Suzuki','First Response Time (FR)':'yes','Customer Start FR Duration(Formatted)':'3m','Customer Start FR Duration':'180'}
        r=chat_summary([base,dict(base,Rating='',**{'Customer Start FR Duration':'181'})],[])
        self.assertEqual(r['sla_pct'],50);self.assertEqual(r['csat'],5);self.assertIsNone(r['total'])
    def test_range_guard(self):
        with self.assertRaises(ValueError):dates('2026-10-11','2026-10-01')
    def test_schedule_overnight_and_off_day(self):
        l=[dict(id=1,type='SHIFT',code='N',session1InTime=1200,session1OutTime=0,session2InTime=1,session2OutTime=300)]
        r=project({1:'Neha Singh'},[dict(employee=1,date='2026-10-10',shift={'id':1},dayType={'description':'Regular'},leave=None),dict(employee=1,date='2026-10-11',shift={'id':1},dayType={'description':'OffDay'},leave=None)],l,'2026-10')
        self.assertEqual(r['days'][0]['intervals'],[[1200,1440],[1441,1740]]);self.assertEqual(r['days'][1]['planned_minutes'],0);self.assertIsNone(r['days'][0]['adherence_pct'])
    def test_pagination_repeated_page_rejected(self):
        c=GreytHR({'access_token':'test'})
        page={'employees':[{'id':i,'name':'Neha Singh' if i==1 else 'Not a qualifier'} for i in range(10)],'data':[]}
        with patch.object(c,'check',return_value=[]),patch.object(c,'api',return_value=page):
            with self.assertRaises(SourceError):c.collect_month('2026-10-10')
    def test_worker_start_failure_clears_busy(self):
        t=TestDirectory();self.addCleanup(t.cleanup);c=Connections(t.name);self.addCleanup(c.stop.set)
        c.clients['brightpattern']=Mock(side_effect=RuntimeError('test'));c.busy.add('brightpattern');c.cancellations['brightpattern']=threading.Event();c.jobs['test']={'state':'running'}
        c.work('test','brightpattern','check',{});self.assertFalse(c.busy);self.assertEqual(c.jobs['test']['state'],'error')
    def test_brightpattern_cancel_during_poll(self):
        c=BrightPattern();c.cancel_event=threading.Event();c.cancel_event.set()
        with patch.object(c,'call',return_value=b'//OK[1,["3776c9a0-7bb3-467a-bb3e-046e6b5fbb78"],2,7]'):
            with self.assertRaises(Cancelled):c.run(b'test')

    def test_resumed_job_does_not_generate_another_report(self):
        c=BrightPattern();job='3776c9a0-7bb3-467a-bb3e-046e6b5fbb78'
        with patch.object(c,'call',return_value=b'//OK[1,["DONE"],2,7]') as call,patch.object(c,'request',return_value=(b'Agent,Calls\nA,1',{})),patch.object(c,'token',return_value='current'):
            self.assertEqual(c.run(b'unused',job=job),b'Agent,Calls\nA,1')
        self.assertEqual(call.call_args.args[0],'getReportStatus2')

    def test_queued_job_does_not_fetch_result_before_ready(self):
        c=BrightPattern();job='3776c9a0-7bb3-467a-bb3e-046e6b5fbb78'
        with patch.object(c,'call',return_value=b'//OK[1,["QUEUED"],2,7]') as call,patch('source_clients.time.monotonic',side_effect=[0,0,2]),patch('source_clients.time.sleep'):
            with self.assertRaisesRegex(SourceError,'job is saved'):c.run(b'test',job=job,timeout=1)
        self.assertEqual(call.call_count,1)

    def test_optional_login_report_failure_keeps_range_collecting(self):
        t=TestDirectory();self.addCleanup(t.cleanup);c=Connections(t.name);self.addCleanup(c.stop.set)
        client=Mock();client.state.return_value={};c.clients['brightpattern']=Mock(return_value=client)
        c.busy.add('brightpattern');c.cancellations['brightpattern']=threading.Event();c.jobs['test']={'state':'running'}
        with patch.object(c,'collect',return_value={'state':'partial','message':'Login/Logout unavailable'}) as collect:
            c.work('test','brightpattern','collect',{'from':'2026-10-01','to':'2026-10-03'})
        self.assertEqual(collect.call_count,3);self.assertEqual(c.jobs['test']['state'],'partial')
        self.assertEqual(c.vault.read()['brightpattern']['state'],'connected')

    def test_greythr_oauth_redirect_containing_mfa_text_is_not_mfa(self):
        import urllib.parse,http.cookiejar,io
        client=GreytHR();seen=[]
        class Response:
            def __init__(self,url,body):self.url=url;self.body=json.dumps(body).encode()
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def geturl(self):return self.url
            def read(self,*a):return self.body
        def open(req,timeout):
            url=req.full_url;seen.append(url)
            if url.endswith('session-config'):return Response(url,{'hydraFrontendServer':'https://auth.me.greythr.com','hydraClient':'test','oAuthRedirectUrl':'https://uas.me.greythr.com/uas/portal/auth/callback','accessId':'test'})
            if url.endswith('openid-configuration'):return Response(url,{'authorization_endpoint':'https://auth.me.greythr.com/oauth2/auth'})
            if 'code_challenge=' in url:
                state=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['state'][0]
                client.test_state=state
                return Response('https://ibtevolve.me.greythr.com/uas/portal/auth/login?login_challenge=test',{})
            if url.endswith('/uas/v1/login'):return Response(url,{'loginType':'REDIRECT','redirectUrl':'https://auth.me.greythr.com/oauth2/auth?login_verifier=abc2famfax'})
            if 'login_verifier=' in url:return Response('https://uas.me.greythr.com/uas/portal/auth/callback?code=test&state='+client.test_state,{})
            if url.endswith('token-request'):
                client.cookies.set_cookie(http.cookiejar.Cookie(0,'access_token','test-token',None,False,'ibtevolve.me.greythr.com',False,False,'/',True,True,None,True,None,None,{},False))
            return Response(url,{})
        with patch('greythr.urllib.request.build_opener',return_value=Mock(open=open)),patch.object(client,'check',return_value=[]):
            client.login('test','test-password')
        self.assertEqual(client.access_token,'test-token');self.assertTrue(any(url.endswith('token-request') for url in seen));self.assertEqual(seen[-1],client.origin+'/')
