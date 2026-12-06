"""Server-side ownership guards for performance details and supervisor alerts."""
import json
import sys
from datetime import datetime
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import test_profile_http
from source_clients import DUBAI
from auth import AGENTS


class AgentPerformancePrivacyHttpTests(TestCase):
    # Reuse only fixture helpers, not the base test class or its test cases.
    setUp=test_profile_http.ProfileHttpTests.setUp
    request=test_profile_http.ProfileHttpTests.request

    def test_agent_performance_request_is_server_scoped_to_self(self):
        period={'from':'2026-10-01','to':'2026-10-26','comparison':'day'}
        with patch('cloud_engine.Engine.performance',return_value={'agents':[{'name':AGENTS[0],'inbound_calls':12}]}) as report:
            foreign='/api/performance?'+urlencode({**period,'names':AGENTS[1]})
            self.assertEqual(self.request(foreign)[0],403);report.assert_not_called()
            code,body,_=self.request('/api/performance?'+urlencode(period))
            self.assertEqual(code,200);self.assertEqual(json.loads(body)['agents'][0]['name'],AGENTS[0])
            report.assert_called_once_with('2026-10-01','2026-10-26',[AGENTS[0]],'day')
            report.reset_mock()
            self.assertEqual(self.request(foreign,username='supervisor')[0],200)
            report.assert_called_once_with('2026-10-01','2026-10-26',[AGENTS[1]],'day')
            self.assertEqual(self.request('/api/performance?'+urlencode(period),username='')[0],401)

    def test_agent_notifications_omit_other_people_and_supervisor_whatsapp_incidents(self):
        day=datetime.now(DUBAI).date().isoformat()
        key='/api/notifications:'+day+':synthetic-roster'
        self.db.put(key,{'date':day,'items':[{'name':AGENTS[0],'title':'Your outbound target','href':'/#outbound'},{'name':AGENTS[1],'title':'synthetic-other-private-target','href':'/#outbound'}],'awaiting_evidence':[AGENTS[1]]})
        with patch('cloud_engine.Engine.roster_revision',return_value='synthetic-roster'),patch('whatsapp_center.Center.view',return_value={'incidents':[{'id':'synthetic-incident','message':'synthetic-supervisor-whatsapp'}]}) as live:
            code,body,_=self.request('/api/notifications');self.assertEqual(code,200);data=json.loads(body)
            self.assertEqual([item['name'] for item in data['items']],[AGENTS[0]])
            self.assertEqual(data['items'][0]['href'],'/performance');self.assertIsNone(data['awaiting_evidence'])
            self.assertNotIn('synthetic-other-private-target',body.decode());self.assertNotIn('synthetic-supervisor-whatsapp',body.decode());live.assert_not_called()
            code,body,_=self.request('/api/notifications',username='supervisor');self.assertEqual(code,200)
            self.assertIn('synthetic-other-private-target',body.decode());self.assertIn('synthetic-supervisor-whatsapp',body.decode());live.assert_called_once()
            # Filtering the agent response must not mutate the shared cached result.
            self.assertEqual(len(self.db.cache(key)['data']['items']),2)
