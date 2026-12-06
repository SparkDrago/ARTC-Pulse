import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import supervisor as sup
import fair_play as fair
from shift_activity import day_view, review
from crm import rules
from cohort import full_cohort, COHORT as AGENTS
from source_clients import DUBAI
from test_pilot import TestDirectory
from test_shift_activity import ShiftActivityTests


class PlanningTests(ShiftActivityTests):
    # Inherit the source fixture, not the tests, through helper bindings below.
    def command(self,**kw):
        return sup.save(self.root,{'date':self.day,'name':'Neha Singh','revision':sup.revision(sup.load(self.root)),**kw})

    def test_matching_window_auto_authorized_outside_invalid(self):
        self.fixture([('Neha Singh',540,555,'Break',900),('Neha Singh',600,615,'Break',900)])
        self.command(action='breaks',breaks=[{'reason':'Break','start':540,'end':555}])
        r=day_view(self.root,self.day);events=[e for e in r['events'] if e['reason']=='Break']
        self.assertEqual(events[0]['status'],'Scheduled · automatically authorized')
        self.assertFalse(events[1]['schedule_match']);self.assertEqual(events[1]['flagged_minutes'],15)
        self.assertEqual(self.score(r)['unapproved_minutes'],15)

    def test_partial_window_or_wrong_type_is_invalid(self):
        self.fixture([('Neha Singh',535,550,'Break',900),('Neha Singh',540,555,'Lunch',900)])
        self.command(action='breaks',breaks=[{'reason':'Break','start':540,'end':555}])
        self.assertTrue(all(e['schedule_match'] is False for e in day_view(self.root,self.day)['events'] if e['activity']=='Not Ready'))

    def test_manual_exception_can_authorize_outside_window(self):
        self.fixture([('Neha Singh',600,615,'Break',900)])
        self.command(action='breaks',breaks=[{'reason':'Break','start':540,'end':555}])
        e=self.event(day_view(self.root,self.day),'Break')
        r=review(self.root,{'date':self.day,'id':e['id'],'decision':'approved'})['day']
        self.assertEqual(self.score(r)['unapproved_minutes'],0)

    def test_break_conflict_prevented_and_touching_allowed(self):
        self.fixture([],self.names)
        self.command(action='breaks',breaks=[{'reason':'Break','start':540,'end':555}])
        with self.assertRaisesRegex(ValueError,'conflict'):
            self.command(name='Taufeeq Ahmed',action='breaks',breaks=[{'reason':'Break','start':550,'end':565}])
        self.command(name='Taufeeq Ahmed',action='breaks',breaks=[{'reason':'Break','start':555,'end':570}])

    def test_break_limits_friday_and_shift_validation(self):
        self.fixture([])
        for slot in [{'reason':'Break','start':540,'end':556},{'reason':'Lunch','start':540,'end':571},{'reason':'Break','start':400,'end':415}]:
            with self.assertRaises(ValueError):self.command(action='breaks',breaks=[slot])
        with self.assertRaises(ValueError):self.command(date='2026-10-08',action='breaks',breaks=[{'reason':'Friday Prayer','start':540,'end':570}])

    def test_recurrence_date_exception_and_clear(self):
        self.fixture([])
        self.command(action='breaks',scope='weekday',breaks=[{'reason':'Break','start':540,'end':555}])
        saved=sup.load(self.root);self.assertEqual(sup.break_plan(saved,'2026-10-16','Neha Singh')[1],'weekday')
        self.command(action='breaks',breaks=[{'reason':'Break','start':600,'end':615}])
        self.assertEqual(sup.view(self.root,self.day)['agents'][1]['breaks'][0]['start'],600)
        self.command(action='clear_breaks',scope='date')
        self.assertEqual(sup.view(self.root,self.day)['agents'][1]['breaks'][0]['start'],540)

    def test_leave_override_replaces_denominator_then_restores_source(self):
        self.fixture([('Neha Singh',540,555,'Break',900)])
        original=(self.root/'schedules/2026-10.json').read_bytes()
        self.command(action='override',kind='annual',to='2026-10-11')
        r=day_view(self.root,self.day);self.assertEqual(self.score(r)['planned_minutes'],0)
        self.assertIsNone(self.score(r)['adjusted_adherence_pct'])
        self.assertFalse(sup.view(self.root,self.day)['agents'][1]['eligible'])
        self.assertEqual((self.root/'schedules/2026-10.json').read_bytes(),original)
        self.command(action='clear_override',to='2026-10-11')
        self.assertEqual(self.score(day_view(self.root,self.day))['planned_minutes'],600)

    def test_work_override_can_supply_missing_roster_and_overnight(self):
        self.command(action='override',kind='working',start='22:00',end='06:00')
        row=sup.effective_rows(self.root,self.day)[0]
        self.assertEqual(row['intervals'],[[1320,1800]]);self.assertEqual(row['planned_minutes'],480)

    def test_stale_revision_rejected(self):
        old=sup.revision(sup.load(self.root));self.command(action='override',kind='sick')
        with self.assertRaisesRegex(ValueError,'changed'):
            sup.save(self.root,{'date':self.day,'name':'Neha Singh','revision':old,'action':'clear_override'})

    def test_simultaneous_start_is_review_without_automatic_blame(self):
        self.fixture([('Neha Singh',540,555,'Break',900),('Taufeeq Ahmed',540,555,'Break',900)],self.names)
        r=day_view(self.root,self.day);self.assertEqual(r['overlaps'][0]['flagged_names'],[])
        for n in self.names:self.assertEqual(self.score(r,n)['unapproved_minutes'],0)

    def test_scheduled_break_is_protected_when_an_unplanned_agent_went_first(self):
        self.fixture([('Neha Singh',540,555,'Break',900),('Taufeeq Ahmed',550,565,'Break',900)],self.names)
        self.command(name='Taufeeq Ahmed',action='breaks',breaks=[{'reason':'Break','start':550,'end':565}])
        r=day_view(self.root,self.day)
        self.assertEqual(self.score(r,'Taufeeq Ahmed')['unapproved_minutes'],0)
        self.assertEqual(r['overlaps'][0]['flagged_names'],[])


# Avoid running all inherited baseline tests twice.
for _key in list(vars(ShiftActivityTests)):
    if _key.startswith('test_') and _key not in vars(PlanningTests):setattr(PlanningTests,_key,None)
del ShiftActivityTests


class FairPlayTests(unittest.TestCase):
    def setUp(self):
        full_cohort(self);self.tmp=TestDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.day='2026-10-13';self.now=datetime(2026,10,13,8,1,tzinfo=DUBAI);self.owners=rules()['owner_ids']
        self.roster()

    def roster(self):
        rows=[{'name':n,'date':self.day,'intervals':[[480,1080]],'planned_minutes':600,'day_type':'Regular','leave_recorded':False,'adherence_pct':None} for n in AGENTS]
        p=self.root/'schedules';p.mkdir(exist_ok=True)
        (p/'2026-10.json').write_text(json.dumps({'collected_at':self.now.isoformat(),'days':rows}))

    def payload(self,total=21,brand='Suzuki'):
        return {'data':[{'id':str(1000+i),'Owner':{'id':self.owners['Neha Singh']},'Brand':brand,'Lead_Status':'Not Contacted','Created_Date':'2026-10-01','No_Answer':None,'Modified_Time':'2026-10-12T10:00:00+04:00','Phone':'PRIVATE','Last_Name':'PRIVATE'} for i in range(total)],'info':{'more_records':False}}

    def test_equal_distribution_and_minimal_changes(self):
        rows=fair.project(self.payload());r=fair.allocate(rows,AGENTS,self.day)
        self.assertEqual({a['after'] for a in r['agents'] if a['name']!=fair.JAFFAR},{3,4});self.assertEqual(len(r['changes']),17)
        self.assertEqual(next(a['after'] for a in r['agents'] if a['name']==fair.JAFFAR),0)
        self.assertEqual(r,fair.allocate(rows,AGENTS,self.day))

    def test_fair_remainder_at_most_one(self):
        r=fair.allocate(fair.project(self.payload(22)),AGENTS,self.day)
        counts=[a['after'] for a in r['agents'] if a['name']!=fair.JAFFAR];self.assertEqual(max(counts)-min(counts),1)

    def test_citroen_reserved_without_suzuki_top_up(self):
        p=self.payload();p['data'][0]['Brand']='Citroen';p['data'][1]['Brand']='Citroen'
        r=fair.allocate(fair.project(p),AGENTS,self.day)
        j=next(a for a in r['agents'] if a['name']==fair.JAFFAR)
        self.assertEqual(j['citroen'],2);self.assertEqual(j['after'],2)
        self.assertTrue(all(c['to']==fair.JAFFAR for c in r['changes'] if c['id'] in ('1000','1001')))

    def test_specialization_moves_protected_suzuki_only_from_reserved_roles(self):
        rows=fair.project(self.payload(6));rows[0]['owner']=fair.JAFFAR;rows[1]['owner']='Hend Georgy'
        rows[2]['owner']=fair.JAFFAR;rows[2]['brand']='Unknown';rows[3]['owner']=fair.JAFFAR;rows[3]['brand']='Citroen'
        locked={r['id']:{'owner':'Neha Singh','run':'prior'} for r in rows}
        result=fair.allocate(rows,AGENTS,self.day,locked)
        self.assertNotEqual(result['assignments']['1000'],fair.JAFFAR)
        self.assertEqual(result['assignments']['1001'],'Hend Georgy')
        self.assertEqual(result['assignments']['1002'],fair.JAFFAR)
        self.assertEqual(result['assignments']['1003'],fair.JAFFAR)
        self.assertEqual(result['specialization_changes'],1)
        self.assertEqual({c['id'] for c in result['changes']},{'1000'})

    def test_active_cover_is_citroen_only_and_inactive_backup_keeps_suzuki(self):
        rows=fair.project(self.payload(6));rows[0].update(owner=fair.JAFFAR,brand='Citroen');rows[1]['owner']='Hend Georgy'
        locked={r['id']:{'owner':r['owner'],'run':'prior'} for r in rows}
        available=[n for n in AGENTS if n!=fair.JAFFAR];config={'citroen_primary':'Neha Singh','citroen_backup':'Hend Georgy'}
        result=fair.allocate(rows,available,self.day,locked,config)
        self.assertEqual(result['citroen_handler'],'Neha Singh');self.assertEqual(result['assignments']['1001'],'Hend Georgy')
        self.assertTrue(all(result['assignments'][r['id']]!='Neha Singh' for r in rows if r['brand']=='Suzuki'))
        available.remove('Neha Singh');backup=fair.allocate(rows,available,self.day,locked,config)
        self.assertEqual(backup['citroen_handler'],'Hend Georgy');self.assertNotEqual(backup['assignments']['1001'],'Hend Georgy')

    def test_no_suzuki_recipient_stops_the_plan_instead_of_using_citroen_role(self):
        with self.assertRaisesRegex(ValueError,'No available Suzuki qualifier'):
            fair.allocate(fair.project(self.payload(1)),[fair.JAFFAR],self.day)
        only_citroen=fair.allocate(fair.project(self.payload(1,'Citroen')),[fair.JAFFAR],self.day)
        self.assertEqual(only_citroen['assignments']['1000'],fair.JAFFAR)

    def test_citroen_overload_is_not_assigned_elsewhere(self):
        p=self.payload(21,'Citroen');p['data'].extend(self.payload(3)['data'])
        for i,r in enumerate(p['data']):r['id']=str(1000+i)
        result=fair.allocate(fair.project(p),AGENTS,self.day)
        j=next(a for a in result['agents'] if a['name']==fair.JAFFAR)
        self.assertEqual(j['after'],21);self.assertEqual(j['citroen'],21)

    def test_absent_jaffar_routes_citroen_to_available_roster(self):
        p=self.payload();p['data'][0]['Brand']='Citroen'
        r=fair.allocate(fair.project(p),[n for n in AGENTS if n!=fair.JAFFAR],self.day)
        j=next(a for a in r['agents'] if a['name']==fair.JAFFAR)
        self.assertEqual(j['after'],0);self.assertEqual(r['held_citroen'],0)
        self.assertNotEqual(r['citroen_handler'],fair.JAFFAR)

    def test_cover_primary_backup_and_roster_fallback(self):
        rows=fair.project(self.payload(3,'Citroen'));available=[n for n in AGENTS if n!=fair.JAFFAR]
        config={'citroen_primary':'Neha Singh','citroen_backup':'Hend Georgy'}
        self.assertEqual(fair.allocate(rows,available,self.day,config=config)['citroen_handler'],'Neha Singh')
        available.remove('Neha Singh')
        self.assertEqual(fair.allocate(rows,available,self.day,config=config)['citroen_handler'],'Hend Georgy')
        available.remove('Hend Georgy')
        self.assertIn(fair.allocate(rows,available,self.day,config=config)['citroen_handler'],available)
        self.assertEqual(fair.allocate(rows,AGENTS,self.day,config=config)['citroen_handler'],fair.JAFFAR)

    def test_protected_workload_only_new_leads_fill_gaps(self):
        rows=fair.project(self.payload(35));locked={r['id']:{'owner':r['owner'],'run':'previous'} for r in rows[:21]}
        # An uneven historical allocation must not be churned to make equality.
        result=fair.allocate(rows,AGENTS,self.day,locked)
        self.assertFalse({c['id'] for c in result['changes']}&set(locked))
        self.assertEqual(result['protected_count'],21);self.assertEqual(result['new_count'],14)
        self.assertEqual(next(a['after'] for a in result['agents'] if a['name']=='Neha Singh'),21)
        self.assertEqual(max(a['after'] for a in result['agents'] if a['name']!='Neha Singh'),3)

    def exclude(self,names):
        return fair.configure(self.root,{'excluded_agents':names,'eligibility_revision':fair.settings(self.root)['eligibility_revision']})

    def test_unavailable_locked_backlog_moves_without_churning_available_owners(self):
        rows=fair.project(self.payload(8));rows[0]['brand']='Unknown';rows[1]['owner']='Hend Georgy'
        locked={r['id']:{'owner':r['owner'],'run':'previous'} for r in rows}
        available=[n for n in AGENTS if n!='Neha Singh']
        result=fair.allocate(rows,available,self.day,locked)
        self.assertEqual(result['availability_changes'],6)
        self.assertEqual(result['assignments']['1000'],'Neha Singh')
        self.assertEqual(result['assignments']['1001'],'Hend Georgy')
        self.assertTrue(all(c['to'] in available and c['to']!=fair.JAFFAR for c in result['changes']))
        # Successful moves become protected; restoring eligibility never pulls back.
        for row in rows:row['owner']=result['assignments'][row['id']]
        moved_locks={r['id']:{'owner':r['owner'],'run':'next'} for r in rows}
        self.assertEqual(fair.allocate(rows,AGENTS,self.day,moved_locks)['changes'],[])

    def test_sick_off_and_opt_out_release_prior_unmoved_and_partial_allocations(self):
        rows=fair.project(self.payload(2))
        fair.write(self.root,'runs/'+self.day+'-'+('b'*32)+'.json',{'id':'old','state':'complete','verified':True,'started_at':self.now.isoformat(),'rows':rows[:1],'changes':[]})
        fair.write(self.root,'runs/'+self.day+'-'+('c'*32)+'.json',{'id':'partial','state':'partial','started_at':(self.now+timedelta(seconds=1)).isoformat(),'results':[{'id':'1001','to':'Neha Singh','success':True}]})
        for kind in ('sick','off'):
            sup.save(self.root,{'action':'override','kind':kind,'name':'Neha Singh','date':self.day,'revision':sup.revision(sup.load(self.root))})
            ctx=fair.context(self.root,self.day,self.now)
            self.assertEqual(fair.allocate(rows,ctx['eligible'],self.day,fair.allocation_locks(self.root))['availability_changes'],2)
        sup.save(self.root,{'action':'clear_override','name':'Neha Singh','date':self.day,'revision':sup.revision(sup.load(self.root))})
        before=sup.load(self.root);self.exclude(['Neha Singh'])
        ctx=fair.context(self.root,self.day,self.now);self.assertTrue(ctx['ready']);self.assertNotIn('Neha Singh',ctx['eligible'])
        self.assertEqual(fair.allocate(rows,ctx['eligible'],self.day,fair.allocation_locks(self.root))['availability_changes'],2)
        self.assertEqual(before,sup.load(self.root))

    def test_human_handoff_remains_protected_when_unavailable_even_after_another_run(self):
        rows=fair.project(self.payload(2));rows[0]['owner']='Hend Georgy'
        fair.write(self.root,'runs/'+self.day+'-'+('b'*32)+'.json',{'id':'old','state':'complete','verified':True,'started_at':self.now.isoformat(),'assignments':{'1000':'Neha Singh','1001':'Neha Singh'},'changes':[]})
        fair.write(self.root,'runs/'+self.day+'-'+('c'*32)+'.json',{'id':'new','state':'complete','verified':True,'started_at':(self.now+timedelta(seconds=1)).isoformat(),'assignments':{'1000':'Hend Georgy','1001':'Neha Singh'},'changes':[]})
        result=fair.allocate(rows,[n for n in AGENTS if n!='Hend Georgy'],self.day,fair.allocation_locks(self.root))
        self.assertEqual(result['assignments']['1000'],'Hend Georgy');self.assertEqual(result['availability_changes'],0)

    def test_opt_out_validation_and_stale_plan_or_batch_rejected(self):
        original=fair.settings(self.root)['eligibility_revision']
        for names in (None,['Outside roster'],['Neha Singh','Neha Singh'],[{}]):
            with self.assertRaises(ValueError):self.exclude(names)
        p=fair.prepare(self.root,self.payload(),self.day,self.now);self.exclude(['Neha Singh'])
        with self.assertRaisesRegex(ValueError,'settings changed'):fair.begin(self.root,p['id'],self.now)
        with self.assertRaisesRegex(ValueError,'eligibility changed'):fair.configure(self.root,{'excluded_agents':[],'eligibility_revision':original})
        self.exclude([]);p,changes,latest=self.start();self.exclude(['Neha Singh'])
        with self.assertRaisesRegex(ValueError,'roster changed'):fair.batch(self.root,self.day,0,latest,self.now)

    def test_all_opted_out_and_no_suzuki_recipients_block_before_writes(self):
        self.exclude(list(AGENTS));ctx=fair.context(self.root,self.day,self.now)
        self.assertFalse(ctx['ready'])
        with self.assertRaises(ValueError):fair.prepare(self.root,self.payload(),self.day,self.now)
        rows=fair.project(self.payload(1));locked={'1000':{'owner':'Neha Singh','run':'old'}}
        with self.assertRaisesRegex(ValueError,'No available Suzuki'):fair.allocate(rows,[fair.JAFFAR],self.day,locked)

    def test_human_handoff_is_preserved_and_cover_is_visible_exception(self):
        rows=fair.project(self.payload(2));rows[0]['owner']='Hend Georgy';rows[1]['brand']='Citroen';rows[1]['owner']=fair.JAFFAR
        locked={r['id']:{'owner':'Neha Singh','run':'previous'} for r in rows}
        result=fair.allocate(rows,[n for n in AGENTS if n!=fair.JAFFAR],self.day,locked,{'citroen_primary':'Taufeeq Ahmed'})
        self.assertEqual(result['assignments']['1000'],'Hend Georgy')
        self.assertEqual(result['coverage_changes'],1)
        self.assertEqual(result['changes'][0]['reason'],'Citroen coverage')

    def test_historical_complete_run_protects_unmoved_leads(self):
        rows=fair.project(self.payload(7));fair.write(self.root,'runs/'+self.day+'-'+('a'*32)+'.json',{
            'id':'legacy','state':'complete','verified':True,'started_at':self.now.isoformat(),'rows':rows,
            'changes':[{'id':'1000','to':'Hend Georgy'}],'results':[]})
        locked=fair.allocation_locks(self.root)
        self.assertEqual(len(locked),7);self.assertEqual(locked['1000']['owner'],'Hend Georgy')

    def test_intraday_slots_claim_once_and_manual_pause_modes(self):
        self.assertEqual(fair.schedule_slots(fair.settings(self.root)),['08:00','12:00','16:00'])
        self.assertEqual(fair.due(self.root,self.now)['slot'],'08:00')
        fair.fail_collection(self.root,self.day,'Test collection failure',slot='08:00')
        fair.reported(self.root,self.day)
        self.assertEqual(fair.due(self.root,self.now)['kind'],'none')
        noon=self.now.replace(hour=12);self.assertEqual(fair.due(self.root,noon)['slot'],'12:00')
        self.now=noon;self.roster();p=fair.prepare(self.root,self.payload(0),self.day,self.now,slot='12:00')
        fair.begin(self.root,p['id'],self.now,slot='12:00')
        fair.finish(self.root,self.day,self.payload(0),slot='12:00')
        self.assertEqual(fair.due(self.root,noon)['kind'],'none')
        self.assertEqual(fair.due(self.root,noon.replace(hour=16))['slot'],'16:00')
        fair.configure(self.root,{'interval_hours':3});self.assertEqual(fair.schedule_slots(fair.settings(self.root)),['08:00','11:00','14:00','17:00'])
        fair.configure(self.root,{'enabled':False});self.assertEqual(fair.due(self.root,noon.replace(hour=14))['kind'],'none')
        fair.configure(self.root,{'enabled':True,'mode':'manual'});self.assertEqual(fair.due(self.root,noon.replace(hour=14))['kind'],'none')

    def test_finish_allows_new_arrivals_without_protecting_them(self):
        p,changes,latest=self.start();fair.record(self.root,self.day,0,{'data':[{'status':'success','code':'SUCCESS','details':{'id':c['id']}} for c in changes]})
        for row in p['data']:
            c=next((c for c in changes if c['id']==row['id']),None)
            if c:row['Owner']={'id':self.owners[c['to']]}
        extra=self.payload(1)['data'][0];extra['id']='9999';p['data'].append(extra)
        self.assertEqual(fair.finish(self.root,self.day,p)['state'],'complete')
        locked=fair.allocation_locks(self.root);self.assertEqual(len(locked),21);self.assertNotIn('9999',locked)
        self.assertEqual(fair.snapshot(self.root,self.day)['preview']['changes_count'],0)

    def test_cover_validation_and_changed_cover_rejects_batch(self):
        for body in [{'citroen_primary':fair.JAFFAR},{'citroen_backup':'Outside roster'},{'citroen_primary':'Neha Singh','citroen_backup':'Neha Singh'},{'interval_hours':2},{'day_end':'07:00'}]:
            with self.assertRaises(ValueError):fair.configure(self.root,body)
        p,changes,latest=self.start();fair.configure(self.root,{'citroen_primary':'Hend Georgy'})
        with self.assertRaises(ValueError):fair.batch(self.root,self.day,0,latest,self.now)

    def test_scheduled_owner_edits_excluded_from_correlation(self):
        from crm_actions import save
        fair.write(self.root,'scheduled/'+self.day+'-1200.json',{'results':[{'id':'1000','success':True,'modified':self.now.isoformat()}]})
        result=save(self.root,{'data':[{'id':'1000','Modified_By':{'id':self.owners['Neha Singh']},'Modified_Time':self.now.isoformat(),'Phone':'+971500000000'}],'info':{'more_records':False}},self.day,self.day)
        self.assertEqual(result['count'],0)

    def test_stopped_writes_block_later_slots_until_explicit_owner_audit(self):
        p,changes,latest=self.start();fair.finish(self.root,self.day,error='Unknown connector response')
        self.assertEqual(fair.due(self.root,self.now.replace(hour=12))['kind'],'attention')
        self.assertEqual(fair.due(self.root,self.now.replace(hour=12))['kind'],'none')
        with self.assertRaises(ValueError):fair.request_now(self.root,now=self.now)
        with self.assertRaises(ValueError):fair.audit(self.root,self.day,self.payload(0))
        fair.audit(self.root,self.day,p)
        self.assertFalse(fair.unresolved_audit(self.root))
        self.assertEqual(fair.due(self.root,self.now.replace(hour=12))['kind'],'scheduled')
        with self.assertRaises(ValueError):fair.begin(self.root,fair.read(self.root,'preview.json',{})['id'],self.now)

    def test_audit_after_precheck_stop_reads_leads_that_left_the_backlog(self):
        p,changes,latest=self.start()
        fair.finish(self.root,self.day,error='Owner allocation stopped. Backlog changed since planning; stop and record the partial run')
        # One planned lead was converted/deleted and another no longer matches the lead filters.
        gone=changes[0]['id'];moved=changes[1]['id']
        rows=[dict(r) for r in p['data'] if r['id'] in {c['id'] for c in changes} and r['id']!=gone]
        for r in rows:
            if r['id']==moved:r['Lead_Status']='Closed Won'
        result=fair.audit(self.root,self.day,{'data':rows,'info':{'more_records':False}})
        self.assertEqual(result['state'],'audited');self.assertFalse(fair.unresolved_audit(self.root))
        self.assertIn('no longer in Zoho Leads',result['message'])

    def test_audit_after_unknown_write_still_needs_every_lead(self):
        p,changes,latest=self.start();fair.finish(self.root,self.day,error='Unknown connector response')
        rows=[r for r in p['data'] if r['id'] in {c['id'] for c in changes}][1:]
        with self.assertRaises(ValueError):fair.audit(self.root,self.day,{'data':rows,'info':{'more_records':False}})

    def test_old_backlog_plan_is_rejected_even_with_fresh_roster(self):
        p=fair.prepare(self.root,self.payload(),self.day,self.now)
        with self.assertRaisesRegex(ValueError,'15 minutes'):fair.begin(self.root,p['id'],self.now+timedelta(minutes=16))

    def test_unknown_brand_not_protected_as_a_fair_play_assignment(self):
        p=self.payload(1,'Unknown');plan=fair.prepare(self.root,p,self.day,self.now);fair.begin(self.root,plan['id'],self.now)
        self.assertEqual(fair.finish(self.root,self.day,p)['state'],'complete')
        self.assertEqual(fair.allocation_locks(self.root),{})

    def test_empty_brand_is_suzuki_unrecognized_is_untouched(self):
        p=self.payload(21,None);p['data'][0]['Brand']='Other'
        r=fair.allocate(fair.project(p),AGENTS,self.day)
        self.assertEqual(r['suzuki'],20);self.assertEqual(r['unknown_brand'],1)
        self.assertNotIn('1000',{c['id'] for c in r['changes']});self.assertEqual(r['empty_brand_as_suzuki'],20)

    def test_complete_unique_scoped_projection_and_privacy(self):
        p=self.payload(2);self.assertNotIn('PRIVATE',json.dumps(fair.project(p)))
        for broken in [{**p,'info':{'more_records':True}}, {'data':p['data']*2,'info':p['info']}]:
            with self.assertRaises(ValueError):fair.project(broken)
        p['data'][0]['Owner']['id']='999'
        with self.assertRaises(ValueError):fair.project(p)

    def test_closed_and_date_cutoff_not_allocated(self):
        for key,value in [('Lead_Status','Assigned'),('Created_Date','2026-07-18')]:
            p=self.payload(2);p['data'][0][key]=value
            with self.assertRaises(ValueError):fair.allocate(fair.project(p),AGENTS,self.day)

    def test_override_excludes_agent_and_known_leave_does_not_block(self):
        sup.save(self.root,{'action':'override','kind':'annual','name':'Neha Singh','date':self.day,'revision':sup.revision(sup.load(self.root))})
        c=fair.context(self.root,self.day,self.now);self.assertTrue(c['ready']);self.assertNotIn('Neha Singh',c['eligible'])

    def test_fresh_complete_roster_required(self):
        p=self.root/'schedules/2026-10.json';r=json.loads(p.read_text());r['days'].pop();p.write_text(json.dumps(r))
        self.assertFalse(fair.context(self.root,self.day,self.now)['ready'])
        self.roster();self.assertFalse(fair.context(self.root,self.day,self.now+timedelta(hours=3))['ready'])

    def test_pause_and_execution_window_and_once_per_day(self):
        r=fair.prepare(self.root,self.payload(),self.day,self.now)
        self.assertNotIn('rows',r);self.assertNotIn('changes',r)
        with self.assertRaises(ValueError):fair.begin(self.root,r['id'],self.now.replace(hour=9))
        fair.configure(self.root,{'enabled':False})
        with self.assertRaises(ValueError):fair.begin(self.root,r['id'],self.now)
        fair.configure(self.root,{'enabled':True});fair.begin(self.root,r['id'],self.now)
        with self.assertRaises(ValueError):fair.begin(self.root,r['id'],self.now)

    def start(self):
        p=self.payload();r=fair.prepare(self.root,p,self.day,self.now);fair.begin(self.root,r['id'],self.now)
        changes=fair.read(self.root,self.day+'.json',{})['changes']
        latest={'data':[r for r in p['data'] if r['id'] in {c['id'] for c in changes}],'info':p['info']}
        return p,changes,latest

    def test_fresh_recheck_and_owner_only_update_body(self):
        p,changes,latest=self.start();body=fair.batch(self.root,self.day,0,latest,self.now)['body']
        self.assertTrue(all(set(r)=={'id','Owner'} for r in body['data']));self.assertEqual(body['trigger'],[])
        latest['data'][0]['Modified_Time']='2026-10-13T08:01:00+04:00'
        with self.assertRaisesRegex(ValueError,'changed'):fair.batch(self.root,self.day,0,latest,self.now)

    def test_settings_change_stops_running_batch(self):
        p,changes,latest=self.start();sup.save(self.root,{'action':'override','kind':'off','name':'Neha Singh','date':self.day,'revision':sup.revision(sup.load(self.root))})
        with self.assertRaises(ValueError):fair.batch(self.root,self.day,0,latest,self.now)

    def test_success_record_verify_and_private_dashboard(self):
        p,changes,latest=self.start();response={'data':[{'status':'success','code':'SUCCESS','details':{'id':c['id'],'Modified_Time':self.now.isoformat()}} for c in changes]}
        fair.record(self.root,self.day,0,response)
        with self.assertRaises(ValueError):fair.batch(self.root,self.day,0,latest,self.now)
        for r in p['data']:
            c=next((c for c in changes if c['id']==r['id']),None)
            if c:r['Owner']={'id':self.owners[c['to']]}
        result=fair.finish(self.root,self.day,p);self.assertEqual(result['state'],'complete');self.assertTrue(result['verified'])
        self.assertNotIn('1000',json.dumps(fair.snapshot(self.root,self.day)))

    def test_partial_failure_stops_retry(self):
        p,changes,latest=self.start();response={'data':[{'status':'error' if i==0 else 'success','code':'FAILURE' if i==0 else 'SUCCESS','details':{'id':c['id']}} for i,c in enumerate(changes)]}
        fair.record(self.root,self.day,0,response);r=fair.finish(self.root,self.day,error='One owner update failed')
        self.assertEqual(r['state'],'partial')
        with self.assertRaises(ValueError):fair.begin(self.root,fair.read(self.root,'preview.json',{})['id'],self.now)

    def test_keyset_query_and_batch_read(self):
        self.assertIn('id > 999',fair.query('999'));self.assertIn('order by id asc limit 2000',fair.query())
        self.assertIn('id in (1000,1001)',fair.query(ids=['1000','1001']))
        for ids in [[],['injection'],['1']*101]:
            with self.assertRaises(ValueError):fair.query(ids=ids)

    def test_preview_recalculates_after_saved_leave(self):
        fair.prepare(self.root,self.payload(),self.day,self.now)
        sup.save(self.root,{'action':'override','kind':'sick','name':'Neha Singh','date':self.day,'revision':sup.revision(sup.load(self.root))})
        result=fair.snapshot(self.root,self.day)['preview']
        self.assertEqual(result['state'],'recalculated preview')
        self.assertEqual(next(r['after'] for r in result['agents'] if r['name']=='Neha Singh'),0)

    def test_automatic_owner_edit_excluded_from_correlation(self):
        from crm_actions import save
        fair.write(self.root,self.day+'.json',{'results':[{'id':'1000','success':True,'modified':self.now.isoformat()}]})
        result=save(self.root,{'data':[{'id':'1000','Modified_By':{'id':self.owners['Neha Singh']},'Modified_Time':self.now.isoformat(),'Phone':'+971500000000'}],
                               'info':{'more_records':False}},self.day,self.day)
        self.assertEqual(result['count'],0)
        self.assertNotIn('+971500000000',(self.root/'crm/actions.json').read_text())

    def test_manual_only_mode_and_custom_schedule(self):
        fair.configure(self.root,{'mode':'manual'})
        p=fair.prepare(self.root,self.payload(),self.day,self.now)
        with self.assertRaises(ValueError):fair.begin(self.root,p['id'],self.now)
        fair.configure(self.root,{'mode':'scheduled','time':'09:30'})
        self.assertFalse(fair.scheduled_window(fair.settings(self.root),self.now))
        self.assertTrue(fair.scheduled_window(fair.settings(self.root),self.now.replace(hour=9,minute=30)))
        for body in [{'time':'25:30'},{'mode':'invalid'},{'enabled':'yes'}]:
            with self.assertRaises(ValueError):fair.configure(self.root,body)

    def test_manual_request_is_deduplicated_and_can_cancel(self):
        a=fair.request_now(self.root,now=self.now);b=fair.request_now(self.root,now=self.now)
        self.assertEqual(a['id'],b['id'])
        self.assertEqual(fair.due(self.root,self.now)['request_id'],a['id'])
        fair.cancel_request(self.root,{'id':a['id']})
        c=fair.request_now(self.root,now=self.now);self.assertNotEqual(c['id'],a['id'])

    def test_manual_request_expires_and_pause_prevents_collection(self):
        r=fair.request_now(self.root,now=self.now);fair.configure(self.root,{'enabled':False})
        self.assertNotEqual(fair.due(self.root,self.now)['kind'],'manual')
        with self.assertRaises(ValueError):fair.request_now(self.root,now=self.now)
        self.assertEqual(fair.due(self.root,self.now+timedelta(minutes=31))['kind'],'attention')
        self.assertEqual(fair.requests(self.root)[0]['state'],'expired')

    def test_manual_owner_batches_at_any_hour_with_request_audit(self):
        self.now=self.now.replace(hour=14);self.roster();fair.configure(self.root,{'mode':'manual'})
        job=fair.request_now(self.root,now=self.now)
        p=self.payload();preview=fair.prepare(self.root,p,self.day,self.now)
        run=fair.begin(self.root,preview['id'],self.now,request_id=job['id'])
        self.assertEqual(run['execution'],'manual')
        with self.assertRaises(ValueError):fair.cancel_request(self.root,{'id':job['id']})
        raw=fair.read(self.root,fair.run_file(self.day,job['id']),{});changes=raw['changes']
        ids={c['id'] for c in changes};fresh={'data':[r for r in p['data'] if r['id'] in ids],'info':p['info']}
        args=fair.batch(self.root,self.day,0,fresh,self.now,request_id=job['id'])
        self.assertTrue(all(set(r)=={'id','Owner'} for r in args['body']['data']))
        fair.record(self.root,self.day,0,{'data':[{'status':'success','code':'SUCCESS','details':{'id':c['id'],'Modified_Time':self.now.isoformat()}} for c in changes]},request_id=job['id'])
        for r in p['data']:
            c=next((c for c in changes if c['id']==r['id']),None)
            if c:r['Owner']={'id':self.owners[c['to']]}
        result=fair.finish(self.root,self.day,p,request_id=job['id'])
        self.assertEqual(result['state'],'complete');self.assertEqual(fair.requests(self.root)[0]['state'],'complete')
        self.assertFalse((self.root/'fair-play'/f'{self.day}.json').exists())
        nextjob=fair.request_now(self.root,now=self.now+timedelta(minutes=1));self.assertNotEqual(nextjob['id'],job['id'])

    def test_manual_expiration_blocks_late_batch(self):
        self.now=self.now.replace(hour=14);self.roster();job=fair.request_now(self.root,now=self.now)
        preview=fair.prepare(self.root,self.payload(),self.day,self.now);fair.begin(self.root,preview['id'],self.now,request_id=job['id'])
        with self.assertRaises(ValueError):fair.batch(self.root,self.day,0,self.payload(),self.now+timedelta(minutes=31),request_id=job['id'])

    def test_worker_idle_tick_skips_and_daily_refresh_once(self):
        self.assertEqual(fair.due(self.root,self.now.replace(hour=7))['kind'],'none')
        fair.configure(self.root,{'mode':'manual'})
        self.assertEqual(fair.due(self.root,self.now)['kind'],'refresh')
        fair.reported(self.root,self.day);self.assertEqual(fair.due(self.root,self.now)['kind'],'none')

    def test_manual_run_edits_also_excluded_from_correlation(self):
        from crm_actions import save
        fair.write(self.root,'runs/'+self.day+'-'+('a'*32)+'.json',{'results':[{'id':'1000','success':True,'modified':self.now.isoformat()}]})
        result=save(self.root,{'data':[{'id':'1000','Modified_By':{'id':self.owners['Neha Singh']},'Modified_Time':self.now.isoformat(),'Phone':'+971500000000'}],
                               'info':{'more_records':False}},self.day,self.day)
        self.assertEqual(result['count'],0)

    def test_collection_failure_does_not_retry_every_worker_tick(self):
        fair.fail_collection(self.root,self.day,'GreytHR reconnect required')
        self.assertEqual(fair.due(self.root,self.now)['kind'],'refresh')
        fair.reported(self.root,self.day);self.assertEqual(fair.due(self.root,self.now)['kind'],'none')
        with self.assertRaises(ValueError):fair.fail_collection(self.root,self.day,'Again')
        job=fair.request_now(self.root,now=self.now)
        fair.fail_collection(self.root,self.day,'Zoho reconnect required',job['id'])
        self.assertEqual(fair.requests(self.root)[0]['state'],'failed')
