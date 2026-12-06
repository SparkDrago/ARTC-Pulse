import copy
import json
import os
import sys
import shutil
import uuid
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from engine import hybrid,components,calculate,status_view,instant
from store import Store,parse_csv,to_csv,validate_all,SCHEMAS
from demo import fixtures,seed,DEMO_DAY,DEMO_AS_OF
from server import CONFIG,Server,Handler,snapshot,report_text
from automate import cycle


class TestDirectory:
    # Python 3.14's restrictive tempfile ACL does not work in some managed
    # Windows environments; inherit the containing workspace's normal ACL.
    def __init__(self):
        self.root=Path(os.environ.get('PULSE_TEST_TMP',str(Path.cwd()/'.test-work'))).resolve()
        self.path=self.root/('case-'+uuid.uuid4().hex)
        self.path.mkdir(parents=True)
        self.name=str(self.path)
    def cleanup(self):
        resolved=self.path.resolve()
        if not resolved.is_relative_to(self.root) or resolved==self.root:
            raise RuntimeError('Unsafe test cleanup path')
        shutil.rmtree(resolved)


class Calculations(unittest.TestCase):
    def setUp(self): self.data=fixtures()
    def test_hybrid_example(self): self.assertAlmostEqual(hybrid(45,50,800),46.6)
    def test_sparse_baseline(self): self.assertEqual(hybrid(45,80,199),45)
    def test_few_peers(self): self.assertEqual(hybrid(45,80,5000,4,20),45)
    def test_target_clamp(self): self.assertEqual(hybrid(45,1000,10000),54)
    def test_productivity_example(self):
        self.assertAlmostEqual(components(135,132,[],[],[],0,0)['P'],102.27272727)
    def test_missing_is_not_zero(self):
        c=components(0,0,[],[],[],0,0)
        self.assertTrue(all(c[k] is None for k in ('P','Q','O','S','A')))
    def test_score_cap(self): self.assertEqual(components(1000,10,[],[],[],100,100)['P'],120)
    def test_outcome_example(self):
        outcomes=[{'success':i<8,'target_probability':.3} for i in range(20)]
        self.assertAlmostEqual(components(0,0,[],outcomes,[],0,0)['O'],116.6666666666)
    def test_qa_prior(self):
        c=components(0,0,[{'earned':90,'possible':100}]*5,[],[],0,0)
        self.assertEqual(c['Q'],100)
    def test_maturity_and_daily_incomplete(self):
        rows=calculate(self.data,CONFIG,DEMO_DAY,DEMO_DAY,DEMO_AS_OF)
        self.assertTrue(all(r['score'] is None and r['outcomes_pending']==20 for r in rows))
    def test_approved_nonwork_excluded(self):
        r=calculate(self.data,CONFIG,DEMO_DAY,DEMO_DAY,DEMO_AS_OF)[0]
        self.assertEqual(r['hours'],5)
        self.assertEqual(r['components']['A'],100)
    def test_unapproved_not_ready_stays_in_work(self):
        r=calculate(self.data,CONFIG,DEMO_DAY,DEMO_DAY,DEMO_AS_OF)[5]
        self.assertEqual(r['hours'],5)
        self.assertLess(r['components']['A'],100)
    def test_overdue_unanswered_counts(self):
        for r in self.data['sla']: r['responded_at']=None
        r=calculate(self.data,CONFIG,DEMO_DAY,DEMO_DAY,DEMO_AS_OF)[0]
        self.assertEqual(r['sla_count'],20)
        self.assertEqual(r['components']['S'],50)
    def test_stale_is_unknown(self):
        rows=status_view(self.data['status'],self.data['agents'],'2026-10-09T16:01:00+04:00')
        self.assertTrue(all(r['label']=='Unknown' and r['stale'] for r in rows))
    def test_blank_acd_is_not_logged_out(self):
        self.assertEqual(status_view(self.data['status'],self.data['agents'],DEMO_AS_OF)[5]['label'],'ACD unavailable')
    def test_midnight_splits_time(self):
        self.data['intervals']=[dict(self.data['intervals'][0],start_at='2026-10-08T23:00:00+04:00',end_at='2026-10-09T01:00:00+04:00')]
        r=calculate(self.data,CONFIG,DEMO_DAY,DEMO_DAY,DEMO_AS_OF)[0]
        self.assertEqual(r['hours'],1)
    def test_naive_time_rejected(self):
        with self.assertRaises(ValueError): instant('2026-10-09T10:00:00')
    def test_unobserved_mature_outcome_blocks_score(self):
        for r in self.data['outcomes']:
            r['matures_at']='2026-10-09T11:00:00+04:00'
            r['success']=True
        self.data['outcomes'][0]['success']=None
        r=calculate(self.data,CONFIG,DEMO_DAY,DEMO_DAY,DEMO_AS_OF)[0]
        self.assertIsNone(r['components']['O'])
    def test_no_certification_from_numbers_alone(self):
        for r in self.data['outcomes']:
            r['matures_at']='2026-10-09T11:00:00+04:00'
            r['success']=True
        r=calculate(self.data,dict(CONFIG,calibrated=True),DEMO_DAY,DEMO_DAY,DEMO_AS_OF)[0]
        self.assertIsNotNone(r['score'])
        self.assertFalse(r['award_eligible'])


class Imports(unittest.TestCase):
    def setUp(self):
        self.temp=TestDirectory()
        self.store=Store(Path(self.temp.name)/'test.sqlite3')
        self.data=fixtures()
        self.store.ingest('agents',to_csv('agents',self.data['agents']),True)
    def tearDown(self): self.temp.cleanup()
    def test_dry_run_does_not_write(self):
        self.store.ingest('work',to_csv('work',self.data['work']),False)
        self.assertEqual(len(self.store.load('reports')['work']),0)
    def test_duplicate_file_idempotent(self):
        text=to_csv('work',self.data['work'])
        self.store.ingest('work',text,True)
        result=self.store.ingest('work',text,True)
        self.assertEqual(result['written'],0)
        self.assertTrue(result['duplicate'])
    def test_old_record_ignored(self):
        r=copy.deepcopy(self.data['agents'][0])
        r.update(name='Old name',updated_at='2026-10-08T16:00:00+04:00')
        result=self.store.ingest('agents',to_csv('agents',[r]),True)
        self.assertEqual(result['older_ignored'],1)
        self.assertNotEqual(self.store.load('reports')['agents'][0]['name'],'Old name')
    def test_conflicting_equal_version_rejected(self):
        r=dict(self.data['agents'][0],name='Conflict')
        with self.assertRaises(ValueError): self.store.ingest('agents',to_csv('agents',[r]),True)
    def test_cross_system_double_credit_rejected(self):
        rows=self.data['work'][:1]
        rows.append(dict(rows[0],record_id='duplicate-other-source',source='zoho'))
        with self.assertRaisesRegex(ValueError,'credit exceeds'): self.store.ingest('work',to_csv('work',rows),True)
    def test_failed_import_atomic(self):
        rows=self.data['work'][:2]
        rows[1]['agent_id']='not-a-known-agent'
        with self.assertRaises(ValueError): self.store.ingest('work',to_csv('work',rows),True)
        self.assertEqual(self.store.load('reports')['work'],[])
    def test_overlapping_intervals_rejected(self):
        rows=self.data['intervals'][:1]
        rows.append(dict(rows[0],record_id='duplicate'))
        with self.assertRaises(ValueError): self.store.ingest('intervals',to_csv('intervals',rows),True)
    def test_concurrent_allocation_splits_time(self):
        a=dict(self.data['intervals'][0],share=.6)
        b=dict(a,record_id='split-chat',role='chat',share=.4)
        self.store.ingest('intervals',to_csv('intervals',[a,b]),True)
        result=calculate(self.store.load('reports'),CONFIG,DEMO_DAY,DEMO_DAY,DEMO_AS_OF)
        self.assertAlmostEqual(sum(r['hours'] for r in result),3)
    def test_revisions_preserved(self):
        row=dict(self.data['agents'][0],name='Corrected',updated_at='2026-10-10T16:00:00+04:00')
        self.store.ingest('agents',to_csv('agents',[row]),True)
        with self.store.connect() as c: self.assertEqual(c.execute('SELECT count(*) FROM revisions').fetchone()[0],1)
    def test_unknown_columns_rejected(self):
        with self.assertRaises(ValueError): parse_csv('agents','record_id,name,phone\na,b,c\n')
    def test_nonfinite_rejected(self):
        r=dict(self.data['work'][0],credit_share='nan')
        with self.assertRaises(ValueError): parse_csv('work',to_csv('work',[r]))
    def test_demo_isolation(self):
        seed(self.store)
        self.assertTrue(self.store.load('demo')['work'])
        self.assertEqual(self.store.load('reports')['work'],[])
    def test_scheduler_end_to_end(self):
        root=Path(self.temp.name)/'runner'
        for table,rows in self.data.items():
            folder=root/'inbox'/table
            folder.mkdir(parents=True,exist_ok=True)
            (folder/'sample.csv').write_text(to_csv(table,rows),encoding='utf-8')
        state=cycle(self.store,root,DEMO_DAY)
        self.assertEqual(state['errors'],[])
        report=(root/'reports'/(DEMO_DAY+'.txt')).read_text()
        self.assertIn('IMPORTED DATA',report)
        self.assertIn('No Slack message has been sent',report)
        second=cycle(self.store,root,DEMO_DAY)
        self.assertEqual(second['records_written'],0)


class Http(unittest.TestCase):
    def setUp(self):
        self.temp=TestDirectory()
        self.store=Store(Path(self.temp.name)/'test.sqlite3'); seed(self.store)
        self.server=Server(('127.0.0.1',0),Handler)
        self.server.store=self.store; self.server.csrf='test-session'
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.url=f'http://127.0.0.1:{self.server.server_port}'
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
    def request(self,path,**kwargs):
        with urlopen(Request(self.url+path,**kwargs)) as r: return r.read()
    def test_health(self): self.assertTrue(json.loads(self.request('/api/health'))['ok'])
    def test_report_preview(self):
        r=json.loads(self.request('/api/report?dataset=demo&start='+DEMO_DAY+'&end='+DEMO_DAY))
        self.assertFalse(r['sent']);self.assertIn('DEMO DATA',r['text'])
    def test_csrf_required(self):
        with self.assertRaises(HTTPError) as e:self.request('/api/import',data=b'{}',headers={'Content-Type':'application/json'})
        self.assertEqual(e.exception.code,403)
    def test_cross_origin_rejected(self):
        with self.assertRaises(HTTPError) as e:self.request('/api/import',data=b'{}',headers={'Content-Type':'application/json','X-Pulse-Token':'test-session','Origin':'https://example.com'})
        self.assertEqual(e.exception.code,403)
    def test_dns_rebinding_host_rejected(self):
        with self.assertRaises(HTTPError) as e:self.request('/api/snapshot',headers={'Host':'evil.example'})
        self.assertEqual(e.exception.code,403)
    def test_html_serves(self): self.assertIn(b'TEAM PERFORMANCE',self.request('/'))
    def test_export_respects_role_filter(self):
        result=self.request('/api/export?dataset=demo&start='+DEMO_DAY+'&end='+DEMO_DAY+'&role=voice')
        self.assertIn(b'Lena Brooks',result)
        self.assertNotIn(b'Ava Reed',result)
    def test_api_import(self):
        body=json.dumps({'table':'agents','csv':to_csv('agents',fixtures()['agents']),'commit':True}).encode()
        r=json.loads(self.request('/api/import',data=body,headers={'Content-Type':'application/json','X-Pulse-Token':'test-session'}))
        self.assertEqual(r['written'],6)


if __name__=='__main__': unittest.main()
