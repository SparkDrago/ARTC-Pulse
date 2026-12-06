import base64,io,json,sys,unittest,zipfile
import xml.etree.ElementTree as ET
from datetime import datetime,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from roster_import import parse,fresh
from cohort import full_cohort, COHORT as AGENTS
from source_clients import DUBAI

NOW=datetime(2026,10,21,10,tzinfo=DUBAI)
LEGENDS=[{'id':1,'code':'G1','type':'SHIFT','session1InTime':540,'session1OutTime':1080}]

def workbook(names=None,code='G1',month='October 2026',days=31,formula=False,overrides=None):
    names=AGENTS if names is None else names;ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    root=ET.Element('worksheet',xmlns=ns);data=ET.SubElement(root,'sheetData')
    def col(n):
        value=''
        while n:n,r=divmod(n-1,26);value=chr(65+r)+value
        return value
    rows=[['Shift Roster Report '+month],['EmployeeNo','Name','REG','O','HD']+[f'{i:02d} Wed' for i in range(1,days+1)]]
    rows += [['PRIVATE-ID-'+str(i),name,'31','0','0']+[(overrides or {}).get(day,code) for day in range(1,days+1)] for i,name in enumerate(names)]
    for number,values in enumerate(rows,1):
        row=ET.SubElement(data,'row',r=str(number))
        for index,value in enumerate(values,1):
            cell=ET.SubElement(row,'c',r=col(index)+str(number),t='inlineStr');ET.SubElement(ET.SubElement(cell,'is'),'t').text=value
            if formula and number==3 and index==6:ET.SubElement(cell,'f').text='1+1'
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:archive.writestr('xl/worksheets/sheet1.xml',ET.tostring(root))
    return stream.getvalue()

class RosterImportTests(unittest.TestCase):
    def setUp(self):full_cohort(self)
    def parse(self,raw):return parse(raw,'2026-10-21',LEGENDS,'synthetic-supervisor',NOW)
    def test_complete_export_is_projected_without_ids_or_raw_retention(self):
        value=self.parse(workbook());self.assertEqual(len(value['days']),217);self.assertTrue(fresh(value,'2026-10-21',NOW))
        self.assertEqual(value['source'],'supervisor-export');self.assertNotIn('PRIVATE',json.dumps(value));self.assertEqual(value['days'][0]['intervals'],[[540,1080]])
    def test_leave_and_off_days_have_no_working_intervals_or_medical_details(self):
        for code in ('SL','AL','O'):
            value=self.parse(workbook(code=code));self.assertTrue(all(r['planned_minutes']==0 and not r['intervals'] for r in value['days']))
            self.assertNotIn('SL',json.dumps(value))
    def test_missing_duplicate_wrong_month_incomplete_or_unknown_exports_rejected(self):
        for raw in (workbook(AGENTS[:-1]),workbook(AGENTS+[AGENTS[0]]),workbook(month='September 2026'),workbook(days=30),workbook(code='UNKNOWN'),workbook(formula=True),b'not a workbook'):
            with self.assertRaises(ValueError):self.parse(raw)
    def test_export_expires_same_day_and_cannot_be_reused_tomorrow(self):
        value=self.parse(workbook());self.assertFalse(fresh(value,'2026-10-21',NOW+timedelta(hours=2,seconds=1)));self.assertFalse(fresh(value,'2026-10-22',NOW+timedelta(days=1)))
        with self.assertRaises(ValueError):parse(workbook(),'2026-10-20',LEGENDS,'supervisor',NOW)
    def test_future_timestamp_and_direct_snapshot_do_not_count_as_verified_export(self):
        value=self.parse(workbook());value['collected_at']=(NOW+timedelta(minutes=1)).isoformat();self.assertFalse(fresh(value,'2026-10-21',NOW))
        value=self.parse(workbook());value['source']='direct';self.assertFalse(fresh(value,'2026-10-21',NOW))

    def test_shift_code_case_and_surrounding_whitespace_match_but_conflicts_stop(self):
        legends=[{**LEGENDS[0],'code':' g1 '}]
        value=parse(workbook(code='g1'),'2026-10-21',legends,'supervisor',NOW)
        self.assertEqual(value['days'][0]['intervals'],[[540,1080]])
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            parse(workbook(),'2026-10-21',legends+[{**LEGENDS[0],'id':2}],'supervisor',NOW)

    def test_retired_historical_code_stays_unknown_without_blocking_verified_today(self):
        value=self.parse(workbook(overrides={19:'RETIRED'}))
        self.assertEqual(value['unresolved_other_days'],7)
        self.assertTrue(fresh(value,'2026-10-21',NOW))
        self.assertTrue(all(r['planned_minutes'] is None and not r['intervals'] for r in value['days'] if r['date']=='2026-10-19'))
        self.assertTrue(all(r['planned_minutes']==540 for r in value['days'] if r['date']=='2026-10-21'))
        with self.assertRaisesRegex(ValueError,'Today'):
            self.parse(workbook(overrides={21:'RETIRED'}))

if __name__=='__main__':unittest.main()
