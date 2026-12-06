"""BrightPattern queue sign-in remains separate, finite and read-only.

All requests, sessions and socket frames below are synthetic. No vendor calls.
"""
import copy
import http.cookiejar
import json
from datetime import datetime
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from urllib.parse import parse_qs
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from source_clients import BrightPattern,HTTP,Challenge,SourceError,DUBAI
from cloud_sources import Sources
import cloud_live
class WebSocketConnectionClosedException(Exception):
    """Synthetic counterpart; tests do not require a socket dependency."""
    pass

TOKEN='12345678-1234-1234-1234-123456789abc'
NEW_TOKEN='87654321-4321-4321-4321-cba987654321'


def cookie(name,value):
    return http.cookiejar.Cookie(0,name,value,None,False,'artc.voxvantage.com',False,False,'/',True,True,None,True,None,None,{},False)


class MemoryRuntime:
    def __init__(self,values=None):self.values=copy.deepcopy(values or {});self.writes=[]
    def secret(self,name,value=...):
        if value is ...:return copy.deepcopy(self.values.get(name,{}))
        self.writes.append(name)
        if value is None:self.values.pop(name,None)
        else:self.values[name]=copy.deepcopy(value)


def queue_failure(stage='authenticate'):
    error=WebSocketConnectionClosedException('synthetic-private-vendor-payload')
    error.pulse_stage=stage
    return error


class BrightPatternQueueLoginTests(unittest.TestCase):
    def test_observed_proxy_form_has_no_takeover_and_uses_isolated_cookie_jar(self):
        reporting=BrightPattern();reporting.cookies.set_cookie(cookie('X-BP-SESSION-ID','synthetic-admin-xsrf'))
        before=reporting.state();calls=[]
        def request(transport,path,data=None,headers=None):
            calls.append((transport,path,parse_qs(data.decode()),headers))
            self.assertIsNot(transport,reporting);self.assertFalse(list(transport.cookies))
            transport.cookies.set_cookie(cookie('queue-only','synthetic-queue-cookie'))
            return json.dumps({'session_id':TOKEN}).encode(),{}
        with patch.object(HTTP,'request',autospec=True,side_effect=request):
            result=reporting.queue_login('synthetic-supervisor','synthetic-password-only')
        self.assertEqual(result,TOKEN);self.assertEqual(reporting.state(),before);self.assertEqual(reporting.token(),'synthetic-admin-xsrf')
        self.assertEqual(len(calls),1);transport,path,form,headers=calls[0]
        self.assertEqual(transport.origin,'https://artc.voxvantage.com')
        self.assertEqual(path,'/agentdesktop/auth/proxy/login')
        self.assertEqual(form,{'domain':['artc.voxvantage.com'],'username':['synthetic-supervisor'],'password':['synthetic-password-only'],'appType':['Agent Desktop'],'appVersion':['5.36.4.12']})
        self.assertEqual(headers['Content-Type'],'application/x-www-form-urlencoded')
        self.assertFalse(any(key.lower() in ('force','replace','replace_session','removeexistingsession') for key in form))

    def test_login_rejections_never_reflect_vendor_payload_or_credentials(self):
        client=BrightPattern()
        for raw in [b'<html>synthetic-password-only</html>',json.dumps({'error':'synthetic-password-only','username':'synthetic-supervisor','session_id':False}).encode(),json.dumps({'session_id':'https://evil.invalid/secret'}).encode()]:
            with self.subTest(response_type=type(raw).__name__),patch.object(HTTP,'request',return_value=(raw,{})):
                with self.assertRaises(SourceError) as failure:client.queue_login('synthetic-supervisor','synthetic-password-only')
                self.assertNotIn('synthetic-password-only',str(failure.exception));self.assertNotIn('synthetic-supervisor',str(failure.exception));self.assertNotIn('evil.invalid',str(failure.exception))

    def test_websocket_uses_queue_token_without_force_or_agent_state_changes(self):
        socket=Mock();socket.recv.side_effect=[json.dumps(frame) for frame in [{'action':'auth_accept'},{'action':'agent_teams_stats','stats':{'synthetic-team':{'name':'ARTC','team_id':'synthetic-team'}}},{'action':'agent_team_stats','name':'ARTC','user_stats':{},'service_stats':{},'service_total_stats':{'in_calls_waiting':2},'customer':'synthetic-private-customer'}]]
        client=SimpleNamespace(live_token=TOKEN,agent_server='wss://dmz2.voxvantage.com:8445/',token=Mock(return_value='synthetic-report-token'))
        connect=Mock(return_value=socket);result=cloud_live.brightpattern(client,connect)
        sent=[json.loads(call.args[0]) for call in socket.send.call_args_list]
        self.assertEqual(sent[0]['session_id'],TOKEN);self.assertEqual(sent[0]['force'],'0');client.token.assert_not_called()
        self.assertEqual({row['action'] for row in sent},{'auth_session','agent_subscribe_teams_stats','agent_subscribe_team_stats'})
        self.assertNotIn(TOKEN,json.dumps(result));self.assertNotIn('synthetic-private-customer',json.dumps(result))
        self.assertEqual(connect.call_args.kwargs['sslopt']['cert_reqs'],__import__('ssl').CERT_REQUIRED)
        socket.close.assert_called_once()


class BrightPatternLiveSessionTests(unittest.TestCase):
    def sources(self,cache=None,credentials=True):
        saved={'session':{'cookies':[]}}
        if credentials:saved.update(username='synthetic-supervisor',password='synthetic-password-only')
        runtime=MemoryRuntime({'brightpattern':saved,**({'brightpattern-live':cache} if cache else {})})
        sources=Sources(runtime);client=SimpleNamespace(queue_login=Mock(return_value=TOKEN))
        sources.client=Mock(return_value=client)
        return sources,runtime,client

    def test_valid_saved_queue_token_reused_without_resubmitting_credentials(self):
        sources,runtime,client=self.sources({'token':TOKEN,'created':datetime.now(DUBAI).timestamp()-30})
        self.assertIs(sources.brightpattern_live(),client);self.assertEqual(client.live_token,TOKEN)
        sources.brightpattern_live();client.queue_login.assert_not_called()
        self.assertNotIn('brightpattern-live',runtime.writes)

    def test_expired_or_explicitly_fresh_session_is_replaced_separately_from_reporting(self):
        sources,runtime,client=self.sources({'token':NEW_TOKEN,'created':datetime.now(DUBAI).timestamp()-3601})
        reporting=copy.deepcopy(runtime.values['brightpattern'])
        sources.brightpattern_live();client.queue_login.assert_called_once_with('synthetic-supervisor','synthetic-password-only')
        self.assertEqual(runtime.values['brightpattern-live']['token'],TOKEN);self.assertEqual(runtime.values['brightpattern'],reporting)
        client.queue_login.reset_mock();sources.brightpattern_live(fresh=True);client.queue_login.assert_called_once()
        self.assertEqual(runtime.values['brightpattern'],reporting)

    def test_missing_saved_login_explains_reconnection_without_retrying_credentials(self):
        sources,runtime,client=self.sources(credentials=False)
        with self.assertRaises(Challenge) as error:sources.brightpattern_live()
        self.assertEqual(error.exception.kind,'queue_session');self.assertIn('Reconnect',str(error.exception))
        client.queue_login.assert_not_called();self.assertNotIn('brightpattern-live',runtime.values)

    def test_forget_removes_both_tokens_and_keeps_unrelated_provider(self):
        sources,runtime,client=self.sources({'token':TOKEN,'created':datetime.now(DUBAI).timestamp()})
        runtime.values['twixor']={'session':'synthetic-independent-token'}
        result=sources.action(None,None,{'provider':'brightpattern','action':'forget'})
        self.assertTrue(result['saved']);self.assertNotIn('brightpattern',runtime.values);self.assertNotIn('brightpattern-live',runtime.values)
        self.assertEqual(runtime.values['twixor'],{'session':'synthetic-independent-token'});sources.client.assert_not_called()

    def test_explicit_reconnect_invalidates_previous_queue_identity(self):
        sources,runtime,client=self.sources({'token':TOKEN,'created':datetime.now(DUBAI).timestamp()})
        del sources.client
        connected=Mock();connected.state.return_value={'cookies':[]}
        with patch('cloud_sources.CLIENTS',{'brightpattern':Mock(return_value=connected)}):
            sources.client('brightpattern',{'action':'login','username':'synthetic-new-supervisor','password':'synthetic-new-password'})
        connected.login.assert_called_once_with('synthetic-new-supervisor','synthetic-new-password')
        self.assertNotIn('brightpattern-live',runtime.values)
        self.assertEqual(runtime.values['brightpattern']['username'],'synthetic-new-supervisor')

    def live_sources(self):
        return SimpleNamespace(client=Mock(side_effect=SourceError('synthetic-private-vendor-payload')),brightpattern_live=Mock(return_value=SimpleNamespace(live_token=TOKEN)))

    def test_authentication_socket_close_refreshes_once_then_returns_fresh_snapshot(self):
        sources=self.live_sources()
        with patch('cloud_live.brightpattern',side_effect=[queue_failure(),{'state':'snapshot','received_at':datetime.now(DUBAI).isoformat()}]) as capture:
            result=cloud_live.collect(sources)
        self.assertEqual(result['brightpattern']['state'],'snapshot');self.assertEqual(capture.call_count,2)
        self.assertEqual(sources.brightpattern_live.call_args_list,[unittest.mock.call(),unittest.mock.call(fresh=True)])
        self.assertNotIn(TOKEN,json.dumps(result));self.assertNotIn('synthetic-private',json.dumps(result))

    def test_repeated_socket_close_stops_after_one_renewal_and_keeps_snapshot(self):
        sources=self.live_sources();prior={'brightpattern':{'received_at':datetime.now(DUBAI).isoformat(),'totals':{'in_calls_waiting':7}}}
        with patch('cloud_live.brightpattern',side_effect=[queue_failure(),queue_failure()]) as capture:
            result=cloud_live.collect(sources,prior)
        self.assertEqual(capture.call_count,2);self.assertEqual(result['brightpattern']['totals']['in_calls_waiting'],7)
        self.assertEqual(result['brightpattern']['state'],'stale');self.assertEqual(result['brightpattern']['failure_stage'],'authenticate')
        self.assertNotIn('synthetic-private',json.dumps(result))

    def test_non_authentication_transport_failures_do_not_resubmit_credentials(self):
        for stage in ['connect','subscribe','receive']:
            with self.subTest(stage=stage):
                sources=self.live_sources()
                with patch('cloud_live.brightpattern',side_effect=queue_failure(stage)) as capture:
                    result=cloud_live.collect(sources)
                self.assertEqual(capture.call_count,1);sources.brightpattern_live.assert_called_once_with()
                self.assertEqual(result['brightpattern']['failure_stage'],stage)

    def test_proxy_login_challenge_does_not_retry_bad_credentials(self):
        sources=self.live_sources();sources.brightpattern_live.side_effect=Challenge('queue_session','synthetic-private-vendor-payload')
        with patch('cloud_live.brightpattern') as capture:result=cloud_live.collect(sources)
        sources.brightpattern_live.assert_called_once_with();capture.assert_not_called()
        self.assertNotIn('synthetic-private',json.dumps(result));self.assertEqual(result['brightpattern']['error_code'],'queue_session')


if __name__=='__main__':unittest.main()
