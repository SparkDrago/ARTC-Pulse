"""Observed closure reconciliation removes false live waits, never invents SLA success."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from whatsapp_center import Center,event,history_sample


class ClosureTests(unittest.TestCase):
    def test_matched_closed_reference_suppresses_wait_without_creating_closed_chat(self):
        now=time.time()
        state={'events':[event('one','known','customer',now-400,body='Synthetic message')],
               'details':{'known':{'owner':'Demo','provider_state':2,'observed_at':now}},
               'closed_refs':{'known':{'observed_at':now-5},'unrelated':{'observed_at':now}},
               'health':{'captured_at':now}}
        center=Center.__new__(Center)
        result=center.result(state,1,'live',{'role':'supervisor','username':'test'},['Demo'])
        self.assertEqual(result['conversations'],[])
        self.assertEqual(result['alerts'],[])
        self.assertFalse(any(i['kind'] in ('sla','availability') for i in result['incidents']))
        self.assertEqual(result['history']['reconciled_closed_references'],1)
        self.assertNotIn('closed',str(state['events']))

    def test_new_message_after_closure_observation_is_visible_again(self):
        now=time.time()
        state={'events':[event('new','known','customer',now-2,body='Synthetic reopened message')],
               'details':{},'closed_refs':{'known':{'observed_at':now-10}},'health':{'captured_at':now}}
        result=Center.__new__(Center).result(state,1,'live',{'role':'supervisor','username':'test'},['Demo'])
        self.assertEqual([c['id'] for c in result['conversations']],['known'])
        self.assertEqual(result['history']['reconciled_closed_references'],0)

    def test_bounded_closed_history_keeps_references_only_and_failure_is_explicit(self):
        from urllib.parse import urlparse,parse_qs
        client=Mock(token='synthetic')
        calls=[]
        def response(url,**kwargs):
            query=parse_qs(urlparse(url).query);calls.append(query)
            chats=[{'chatId':'closed-ref','state':3,'phone':'never-retain','messages':[{'message':'never-retain'}]}] if query['state']==['3'] else []
            return {'status':True,'response':{'chats':chats,'more':False,'users':[]}}
        client.json.side_effect=response
        sample=history_sample(client,{})
        self.assertEqual([q['state'][0] for q in calls],['2','4','3'])
        self.assertEqual(set(sample['closed'][0]),{'chat','observed_at'})
        self.assertNotIn('never-retain',str(sample))
        self.assertTrue(sample['history']['closed_reconciliation']['pagination_finished'])
        def failed(url,**kwargs):
            if parse_qs(urlparse(url).query)['state']==['3']:raise RuntimeError('synthetic outage')
            return {'status':True,'response':{'chats':[],'more':False}}
        client.json.side_effect=failed
        sample=history_sample(client,{})
        self.assertEqual(sample['closed'],[])
        self.assertEqual(sample['history']['closed_reconciliation']['state'],'incomplete')


if __name__=='__main__':unittest.main()
