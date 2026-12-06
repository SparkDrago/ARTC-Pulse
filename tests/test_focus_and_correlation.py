import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from analytics import call_records,disposition_counts,report
from crm_actions import normalize_phone,attribute_outbound,save,correlate
from schedule_calendar import month_view
from live import project_team,safe_number
from crm import rules
from greythr import project
import test_analytics as helpers
from test_pilot import TestDirectory


class FocusTests(unittest.TestCase):
    def test_dispositions_use_final_customer_outcome_and_inbound_only(self):
        make=helpers.AnalyticsTests().row
        records=call_records([make(agent_disposition_name='Earlier outcome'),make(agent_disposition_name='Service Booking'),make(callId='b',caller_phone_type='INTERNAL',callee_phone_type='EXTERNAL',agent_disposition_name='No answer'),make(callId='c',agent_disposition_name='')])
        self.assertEqual(disposition_counts(records),{'Service Booking':1,'(unrecorded)':1})

    def test_noncontiguous_focus_keeps_period_and_rejects_outside_dates(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        r=report(t.name,'2026-10-01','2026-10-11',['2026-10-03','2026-10-01'])
        self.assertEqual(r['selected_days'],['2026-10-01','2026-10-03'])
        self.assertEqual(len(r['period_days']),11)
        self.assertEqual(r['requested_days'],2)
        self.assertEqual([d['date'] for d in r['days']],r['selected_days'])
        with self.assertRaises(ValueError):report(t.name,'2026-10-01','2026-10-11',['2026-09-30'])

    def test_disposition_countifs_ignores_case_but_preserves_underscores(self):
        make=helpers.AnalyticsTests().row
        records=call_records([make(agent_disposition_name='Other(Add Note)'),make(callId='b',agent_disposition_name='other(add note)'),make(callId='c',agent_disposition_name='Other_(Add Note)')])
        self.assertEqual(disposition_counts(records),{'Other(Add Note)':2,'Other_(Add Note)':1})

    def test_calendar_future_days_have_no_inferred_absence(self):
        t=TestDirectory();self.addCleanup(t.cleanup);p=Path(t.name)/'schedules';p.mkdir()
        data={'collected_at':'2026-10-01T00:00:00+04:00','days':[dict(name='Neha Singh',date='2099-10-01',shift='S9',intervals=[[540,1080]],planned_minutes=540,day_type='Regular',leave_recorded=False)]}
        (p/'2099-10.json').write_text(json.dumps(data))
        r=month_view(t.name,'2099-10')['days'][0]
        self.assertEqual(r['attendance_state'],'Upcoming')
        self.assertNotIn('adherence_pct',r)

    def test_annual_leave_is_labelled_without_reasons_or_false_denominator(self):
        data=project({1:'Neha Singh'},[dict(employee=1,date='2026-10-01',shift={'id':1},dayType={'description':'Regular'},leave=[{'code':'AL','reason':'private leave reason'}])],[dict(id=1,type='SHIFT',code='S9',session1InTime=540,session1OutTime=1080)],'2026-10')
        row=data['days'][0]
        self.assertEqual(row['leave_code'],'AL');self.assertIsNone(row['planned_minutes']);self.assertTrue(row['leave_recorded']);self.assertNotIn('private leave reason',json.dumps(data))


class CorrelationTests(unittest.TestCase):
    def record(self):
        return call_records([helpers.AnalyticsTests().row(caller_phone_type='INTERNAL',callee_phone_type='EXTERNAL',original_destination_phone='0500000000')])[0]
    def test_phone_normalization_does_not_match_extensions_or_text(self):
        self.assertEqual(normalize_phone('+971 50 000 0000'),normalize_phone('0500000000'))
        self.assertIsNone(normalize_phone('1001'))
        self.assertIsNone(normalize_phone('Called 0500000000'))
    def test_outbound_requires_unique_agent_and_near_start_time(self):
        r=self.record();base={'Activity Label':'Outbound Call','Entry Date':'10-10-26 08:00','detail':'+971500000000','Agent':'Neha Singh'}
        attribute_outbound([r],[base]);self.assertEqual(r['agents'],['Neha Singh'])
        r=self.record();attribute_outbound([r],[base,dict(base,Agent='Sonu Shah')]);self.assertEqual(r['agents'],[])
        r=self.record();attribute_outbound([r],[dict(base,**{'Entry Date':'10-10-26 08:02'})]);self.assertEqual(r['agents'],[])
    def test_hashed_snapshot_match_requires_same_editor_and_later_nearby_edit(self):
        t=TestDirectory();self.addCleanup(t.cleanup)
        owner=rules()['owner_ids']['Neha Singh'];row={'id':'test-lead','Owner':{'id':owner},'Modified_By':{'id':owner},'Modified_Time':'2026-10-10T08:05:00+04:00','Mobile':'+971500000000'}
        save(t.name,{'data':[row],'info':{'more_records':False}},'2026-10-01','2026-10-11')
        stored=(Path(t.name)/'crm/actions.json').read_text();self.assertNotIn('500000000',stored);self.assertNotIn('test-lead',stored)
        r=self.record();r['agents']=['Neha Singh'];result=correlate(t.name,[r],['2026-10-10']);self.assertEqual(result['matched_calls'],1)
        r['agents']=['Sonu Shah'];self.assertEqual(correlate(t.name,[r],['2026-10-10'])['matched_calls'],0)
        row['Modified_Time']='2026-10-10T08:16:00+04:00';save(t.name,{'data':[row],'info':{'more_records':False}},'2026-10-01','2026-10-11');r['agents']=['Neha Singh'];self.assertEqual(correlate(t.name,[r],['2026-10-10'])['matched_calls'],0)
    def test_partial_snapshot_rejected_and_ambiguous_leads_excluded(self):
        t=TestDirectory();self.addCleanup(t.cleanup);owner=rules()['owner_ids']['Neha Singh']
        row={'id':'a','Owner':{'id':owner},'Modified_By':{'id':owner},'Modified_Time':'2026-10-10T08:05:00+04:00','Mobile':'0500000000'}
        with self.assertRaises(ValueError):save(t.name,{'data':[row],'info':{'more_records':True}},'2026-10-01','2026-10-11')
        save(t.name,{'data':[row,dict(row,id='b')],'info':{'more_records':False}},'2026-10-01','2026-10-11');r=self.record();r['agents']=['Neha Singh'];self.assertEqual(correlate(t.name,[r],['2026-10-10'])['matched_calls'],0)

    def test_qualifier_edit_is_retained_after_lead_owner_handoff(self):
        t=TestDirectory();self.addCleanup(t.cleanup);owner=rules()['owner_ids']['Neha Singh']
        row={'id':'handoff','Owner':{'id':'another-department'},'Modified_By':{'id':owner},'Modified_Time':'2026-10-10T08:05:00+04:00','Mobile':'0500000000'}
        save(t.name,{'data':[row],'info':{'more_records':False}},'2026-10-01','2026-10-11');r=self.record();r['agents']=['Neha Singh'];self.assertEqual(correlate(t.name,[r],['2026-10-10'])['matched_calls'],1)
        missing=correlate(t.name,[r],['2026-09-30']);self.assertEqual(missing['state'],'unavailable');self.assertIsNone(missing['matched_calls'])


class LiveProjectionTests(unittest.TestCase):
    def test_only_qualifiers_and_allowed_metrics_are_exposed(self):
        e={'password':'secret','user_stats':{'0':{'login_id':'neha','acd_state':'NOT_READY','in_voice_handled_per_day':'8','customer_phone':'private'},'1':{'login_id':'sales','acd_state':'READY'}},'service_stats':{'0':{'name':'Suzuki','in_calls_waiting':'3','private':'secret'}}}
        r=project_team(e);self.assertEqual(len(r['agents']),1);self.assertEqual(r['agents'][0]['name'],'Neha Singh');self.assertEqual(r['services'][0]['in_calls_waiting'],3);self.assertNotIn('secret',json.dumps(r));self.assertNotIn('customer_phone',json.dumps(r))
        self.assertIsNone(safe_number('NaN'));self.assertIsNone(safe_number('-1'))
