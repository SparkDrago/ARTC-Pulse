"""Twixor bulk ranges preserve metrics, private projections and prior snapshots."""
import io,json,os,sys,unittest,zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock,patch
from contextlib import contextmanager
from urllib.parse import urlsplit,parse_qs
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from test_pilot import TestDirectory
from cloud_store import Database
from cloud_runtime import Runtime
from cloud_sources import Sources,split_chat_report
from source_clients import Twixor,SourceError
from twixor_report import read_export,missed_pickups
import rosters

def workbook(rows,status):
    fields=list(dict.fromkeys(['Status','Started Date']+[key for row in rows for key in row]))
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main';sheet=ET.Element('worksheet',xmlns=ns);data=ET.SubElement(sheet,'sheetData')
    for i,values in enumerate([fields]+[[row.get(key,'') for key in fields] for row in rows],1):
        row=ET.SubElement(data,'row',r=str(i))
        for j,value in enumerate(values):
            cell=ET.SubElement(row,'c',r=chr(65+j)+str(i),t='inlineStr');text=ET.SubElement(ET.SubElement(cell,'is'),'t');text.text=str(value)
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('xl/worksheets/sheet1.xml',ET.tostring(sheet))
    return out.getvalue()

def closed(day=1):
    return {'Status':'CLOSED','Started Date':'2026-09-30T19:00:00Z' if day==1 else '2026-10-02T05:00:00Z',
        'Closed Date':'2026-10-01T08:00:00Z' if day==1 else '2026-10-02T19:59:59.999Z','Agent':'Neha Singh','Department':'Suzuki',
        'First Response Time (FR)':'2026-10-01T08:00:10Z','Agent PickUp FR Duration':'10','Agent PickUp FR Duration(Formatted)':'00:00:10',
        'Customer Start FR Duration':'120','Customer Start FR Duration(Formatted)':'00:02:00','Missed Chat PickUp Interval':'0' if day==1 else '7','Rating':'5',
        'Customer Phone Number':'+971501234567','Customer Name':'private-synthetic-customer','Email':'private-synthetic-email','Notes':'private-synthetic-note'}

class TwixorRangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TestDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.env=patch.dict(os.environ,{'PULSE_DATA_KEY':'synthetic-twixor-range-key-only-123456789','PULSE_TEMP_ROOT':self.tmp.name});self.env.start();self.addCleanup(self.env.stop)
        self.db=Database(sqlite_path=self.root/'test.sqlite');self.rt=Runtime(self.db)

    def test_bulk_download_uses_range_and_full_final_minute_with_fresh_access_id(self):
        client=Twixor({'token':'synthetic-session'});requests=[]
        def request(path,data=None,headers=None):requests.append((path,headers));return b'PKsynthetic',{}
        with patch.object(client,'check',side_effect=['fresh-closed','fresh-missed']),patch.object(client,'request',side_effect=request):
            client.download('2026-10-01',3,through='2026-10-16');client.download('2026-10-01',4,through='2026-10-16')
        for path,headers in requests:
            url=urlsplit(path);query=parse_qs(url.query)
            self.assertEqual(url.path,'/e/enterprise/chat/history/file')
            self.assertEqual(query['startDate'],['2026-09-30T20:00:00.000']);self.assertEqual(query['endDate'],['2026-10-16T19:59:59.999'])
            self.assertEqual(headers['authentication-token'],'synthetic-session')
        self.assertEqual(parse_qs(urlsplit(requests[1][0]).query)['x-access-id'],['fresh-missed'])

    def test_paginated_json_is_never_accepted_as_complete_bulk_export(self):
        client=Twixor({'token':'synthetic-session'})
        raw=json.dumps({'status':True,'response':{'chats':[{'customerName':'private'}]*10,'more':True}}).encode()
        with patch.object(client,'check',return_value='synthetic-id'),patch.object(client,'request',return_value=(raw,{})):
            with self.assertRaisesRegex(SourceError,'instead of an XLSX'):client.download('2026-10-01',3,through='2026-10-16')

    def test_range_projection_keeps_completion_days_metrics_and_hashed_contacts(self):
        with rosters.scope(self.root,'all','2026-10-01','2026-10-02'):
            parts=split_chat_report(workbook([closed(1),closed(2)],'CLOSED'),'CLOSED','2026-10-01','2026-10-02',b'synthetic-key')
        first=json.loads(parts['2026-10-01'])['rows'];second=json.loads(parts['2026-10-02'])['rows']
        self.assertEqual(len(first),1);self.assertEqual(len(second),1)
        self.assertEqual(first[0]['Started Date'],'2026-09-30T19:00:00Z')
        self.assertEqual(first[0]['Customer Start FR Duration'],'120');self.assertEqual(first[0]['Rating'],'5')
        self.assertTrue(first[0]['Customer Phone Number'].startswith('hmac:'));self.assertEqual(missed_pickups(first+second),{'2026-10-02':1})
        self.assertNotIn(b'private-synthetic',b''.join(parts.values()));self.assertNotIn(b'971501234567',b''.join(parts.values()))

    def test_two_exports_save_complete_daily_evidence_and_empty_missed_day(self):
        sources=Sources(self.rt);client=MagicMock();client.state.return_value={}
        missed={'Status':'MISSED','Started Date':'2026-10-01T08:00:00Z','Missed Date':'2026-10-01T19:59:59.999Z','Department':'Suzuki'}
        client.download.side_effect=[workbook([closed(1),closed(2)],'CLOSED'),workbook([missed],'MISSED')]
        with self.rt.workspace(mutate=True) as (root,persist),rosters.scope(self.root,'all','2026-10-01','2026-10-02'):
            with patch.object(sources,'client',return_value=client):result=sources.collect(root,persist,'twixor','2026-10-01',{'to':'2026-10-02'})
            self.assertEqual(result['days'],2);self.assertEqual(client.download.call_count,2)
            self.assertEqual(client.download.call_args_list[0].kwargs,{'through':'2026-10-02'})
            first=json.loads((root/'source-reports/2026-10-01/twixor-summary.json').read_bytes());second=json.loads((root/'source-reports/2026-10-02/twixor-summary.json').read_bytes())
            self.assertEqual(first['closed_carryover_rows'],1);self.assertEqual(first['agents'][0]['customer_fr_mean_seconds'],120)
            self.assertEqual(second['missed_rows'],0);self.assertEqual(second['collection']['mode'],'bulk-range-export')
            self.assertEqual(read_export(root/'source-reports/2026-10-02/twixor-missed.xlsx','MISSED'),[])
        self.assertFalse(list(self.root.glob('pulse-chat-*')))
        with self.db.transaction() as q:values=[r['value'] for r in q.execute('SELECT value FROM pulse_artifacts').fetchall()]
        self.assertNotIn('Neha Singh',''.join(values))

    def test_second_invalid_export_keeps_both_previous_files(self):
        for name in ('closed','missed'):self.rt.put('source-reports/2026-10-01/twixor-'+name+'.xlsx',b'previous-'+name.encode())
        sources=Sources(self.rt);client=MagicMock();client.state.return_value={}
        missed={'Status':'MISSED','Started Date':'2026-10-01T08:00:00Z','Missed Date':'2026-10-03T08:00:00Z'}
        client.download.side_effect=[workbook([closed(1)],'CLOSED'),workbook([missed],'MISSED')]
        with self.rt.workspace(mutate=True) as (root,persist):
            with patch.object(sources,'client',return_value=client):
                with self.assertRaises(SourceError):sources.collect(root,persist,'twixor','2026-10-01',{'to':'2026-10-02'})
            for name in ('closed','missed'):self.assertEqual((root/'source-reports/2026-10-01'/('twixor-'+name+'.xlsx')).read_bytes(),b'previous-'+name.encode())

    def test_database_failure_rolls_back_the_entire_report_batch(self):
        self.rt.put('source-reports/2026-10-01/twixor-closed.xlsx',b'previous-closed')
        with self.rt.workspace(mutate=True) as (root,persist):
            original=self.db.transaction;inserts=0
            @contextmanager
            def failing_transaction():
                with original() as q:
                    class Fault:
                        def execute(inner,sql,params=()):
                            nonlocal inserts
                            if sql.startswith('INSERT INTO pulse_artifacts'):
                                inserts+=1
                                if inserts==2:raise RuntimeError('Synthetic storage interruption')
                            return q.execute(sql,params)
                    yield Fault()
            with patch.object(self.db,'transaction',failing_transaction):
                with self.assertRaises(RuntimeError):persist.batch([(root/'source-reports/2026-10-01/twixor-closed.xlsx',b'new-closed'),(root/'source-reports/2026-10-01/twixor-missed.xlsx',b'new-missed')])
        with self.rt.workspace() as (root,_):
            self.assertEqual((root/'source-reports/2026-10-01/twixor-closed.xlsx').read_bytes(),b'previous-closed')
            self.assertFalse((root/'source-reports/2026-10-01/twixor-missed.xlsx').exists())

    def test_range_limit_rejects_before_authentication(self):
        sources=Sources(self.rt)
        with patch.object(sources,'client') as client:
            with self.assertRaisesRegex(ValueError,'31 days'):sources.collect(self.root,MagicMock(),'twixor','2026-10-01',{'to':'2026-11-01'})
            client.assert_not_called()

if __name__=='__main__':unittest.main()
