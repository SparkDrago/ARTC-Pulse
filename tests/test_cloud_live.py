import json
import sys
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import cloud_live
from source_clients import DUBAI


class CloudLiveTests(unittest.TestCase):
    def test_twixor_subscription_is_finite_and_never_returns_event_payloads(self):
        socket=Mock();socket.recv.side_effect=[json.dumps({'action':'private_customer_event','customer':'PRIVATE'}),json.dumps({'action':'onOpen','phone':'PRIVATE'})]
        client=Mock();client.token='synthetic-token'
        result=cloud_live.twixor_feed(client,Mock(return_value=socket))
        self.assertNotIn('PRIVATE',result);self.assertNotIn('synthetic-token',result)
        socket.close.assert_called_once()
        self.assertEqual(json.loads(socket.send.call_args.args[0]),{'action':'auth','token':'synthetic-token'})

    def test_twixor_http_counts_survive_event_transport_failure(self):
        sources=Mock();client=Mock();sources.client.return_value=client
        client.json.return_value={'response':{'enterprise':dict(unPickedCount=0,transferredCount=2,invitedCount=0,missedCount=1,assignedCount=3)}}
        with patch('cloud_live.twixor_feed',side_effect=TimeoutError()),patch('cloud_live.brightpattern',return_value={'state':'snapshot'}):
            result=cloud_live.collect(sources)
        self.assertEqual(result['state'],'snapshot');self.assertEqual(result['twixor']['waiting'],0)
        self.assertEqual(result['feed_state'],'unavailable');self.assertTrue(result['warnings'])

    def test_live_projection_respects_current_outbound_identities(self):
        import rosters
        from test_pilot import TestDirectory
        from live_metrics import project_team
        folder=TestDirectory();self.addCleanup(folder.cleanup)
        with rosters.scope(folder.name,'all','2026-10-17'):
            result=project_team({'user_stats':{'1':{'login_id':'arya','acd_state':'READY'},'2':{'login_id':'sales','acd_state':'READY'}},'service_stats':{}})
        self.assertEqual([a['name'] for a in result['agents']],['Arya Mohite'])
    def test_snapshot_uses_existing_session_and_discards_customer_payload(self):
        socket=Mock()
        socket.recv.side_effect=[json.dumps(x) for x in [
            {'action':'auth_accept'},
            {'action':'agent_teams_stats','stats':{'1':{'name':'ARTC','team_id':'1','agents_logged':2}}},
            {'action':'agent_team_stats','name':'ARTC','user_stats':{},'service_stats':{},'service_total_stats':{'in_calls_waiting':2},'customer':'PRIVATE','password':'PRIVATE'}]]
        client=Mock();client.token.return_value='synthetic-token'
        result=cloud_live.brightpattern(client,Mock(return_value=socket))
        socket.close.assert_called_once();self.assertNotIn('PRIVATE',json.dumps(result));self.assertNotIn('synthetic-token',json.dumps(result))
        sent=[json.loads(call.args[0]) for call in socket.send.call_args_list]
        self.assertEqual(sent[0]['force'],'0');self.assertEqual(sent[0]['action'],'auth_session')
        self.assertFalse(any('state' in x for x in sent));self.assertEqual(result['totals']['in_calls_waiting'],2)

    def test_failed_refresh_keeps_previous_snapshot_and_marks_stale(self):
        sources=Mock();sources.client.side_effect=ValueError('PRIVATE')
        before={'twixor':{'waiting':4},'brightpattern':{'team':{'agents_logged':3},'received_at':datetime.now(DUBAI).isoformat()}}
        result=cloud_live.collect(sources,before)
        self.assertEqual(result['twixor']['waiting'],4);self.assertEqual(result['brightpattern']['team']['agents_logged'],3)
        self.assertEqual(result['state'],'stale');self.assertNotIn('PRIVATE',json.dumps(result))
        self.assertEqual(result['feed_state'],'unavailable')

    def test_saved_snapshots_age_without_background_vendor_calls(self):
        stamp=(datetime.now(DUBAI)-timedelta(minutes=2)).isoformat()
        result=cloud_live.view({'state':'snapshot','counts_at':stamp,'brightpattern':{'state':'snapshot','received_at':stamp}})
        self.assertEqual(result['state'],'stale');self.assertEqual(result['brightpattern']['state'],'stale')
        self.assertGreater(result['counts_age_seconds'],75)

    def test_queue_auth_rejection_keeps_reporting_login_distinct(self):
        socket=Mock();socket.recv.return_value=json.dumps({'action':'auth_reject','secret':'PRIVATE'})
        client=Mock();client.token.return_value='synthetic-token'
        with self.assertRaises(cloud_live.Challenge) as rejected:
            cloud_live.brightpattern(client,Mock(return_value=socket))
        code,message=cloud_live.failure(rejected.exception)
        self.assertEqual(code,'queue_session');self.assertIn('report sign-in is separate',message);self.assertNotIn('PRIVATE',message)
        socket.close.assert_called_once()


if __name__=='__main__':unittest.main()
