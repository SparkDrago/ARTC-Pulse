import json
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from cohort import full_cohort, COHORT as AGENTS
from source_clients import DUBAI
from test_pilot import TestDirectory
import podium


class PodiumTests(unittest.TestCase):
    def test_quest_target_reached_does_not_imply_an_earned_open_reward(self):
        b=next(b for b in podium.achievements(self.evidence(),self.days,[],'2026-10-09')[AGENTS[0]] if b['name']=='Steady star' and b['period']=='week')
        self.assertTrue(b['target_met']);self.assertTrue(b['eligible'])
        self.assertFalse(b['period_closed']);self.assertEqual(b['state'],'in_progress')

    def test_quest_explains_incomplete_evidence_even_when_target_is_met(self):
        e=self.evidence()
        for d in self.days:e[d,AGENTS[0]]['verified']=594
        b=next(b for b in podium.achievements(e,self.days,[],'2026-10-09')[AGENTS[0]] if b['name']=='Steady star' and b['period']=='week')
        self.assertTrue(b['target_met']);self.assertFalse(b['eligible'])
        self.assertIn('All your reports must be in · ask your supervisor to sync them',b['evidence_reasons'])
        self.assertNotEqual(b['state'],'earned')

    def test_quest_progress_is_private_for_other_agents(self):
        from auth import agent_report
        league=podium.score_window(self.evidence(),self.days,[])
        badges=podium.achievements(self.evidence(),self.days,[],'2026-10-09')
        for a in league['agents']:a['achievements']=badges[a['name']]
        view=agent_report({'podium':league},AGENTS[0])['podium']
        own=next(a for a in view['agents'] if a['name']==AGENTS[0])
        other=next(a for a in view['agents'] if a['name']==AGENTS[1])
        self.assertIn('target_met',own['achievements'][0])
        for key in ('value','progress','eligible','target_met','evidence_reasons','awaiting_competition'):
            self.assertNotIn(key,other['achievements'][0])

    def test_quality_cup_waits_for_evidence_instead_of_suggesting_a_loss(self):
        days=['2026-10-'+str(i).zfill(2) for i in range(5,12)]
        b=next(b for b in podium.achievements(self.evidence(days),days,[],'2026-10-13')[AGENTS[0]] if b['name']=='Quality crown winner' and b['period']=='week')
        self.assertTrue(b['awaiting_competition']);self.assertFalse(b['target_met'])
        self.assertNotEqual(b['state'],'earned')

    def setUp(self):
        full_cohort(self);tmp=TestDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.days=['2026-10-05','2026-10-06','2026-10-07','2026-10-08']

    def evidence(self,days=None):
        return {(d,n):{'planned':600,'verified':600,'adjusted':594,'unknown':False,'calls':20,'chats':10,'ratings':[4.8,4.8,4.8]} for d in days or self.days for n in AGENTS[:2]}

    def test_rates_equal_for_equal_work_per_hour_despite_different_hours(self):
        e=self.evidence()
        for d in self.days:
            r=e[d,AGENTS[1]]
            for k in ('planned','verified','adjusted','calls','chats'):r[k]/=2
        rows=podium.score_window(e,self.days,[])['agents'];a,b=rows[:2]
        self.assertEqual(a['credit_rate'],b['credit_rate']);self.assertEqual(a['score'],b['score']);self.assertEqual(a['rank'],b['rank'])
        self.assertEqual(a['components']['contribution'],80)

    def test_leave_does_not_reduce_score_missing_sources_block_entry(self):
        e=self.evidence();e[self.days[0],AGENTS[0]]={'planned':0,'verified':0,'adjusted':0,'unknown':False,'calls':0,'chats':0,'ratings':[]}
        # Three remaining shifts still qualify after supplying ten ratings.
        e[self.days[1],AGENTS[0]]['ratings']+=[4.8]
        r=podium.score_window(e,self.days,[]);a=next(a for a in r['agents'] if a['name']==AGENTS[0]);self.assertEqual(a['coverage_pct'],100);self.assertEqual(a['reliability'],99)
        e[self.days[0],AGENTS[1]].update(verified=0,adjusted=0,calls=0,chats=0,ratings=[])
        a=next(a for a in podium.score_window(e,self.days,[])['agents'] if a['name']==AGENTS[1]);self.assertIsNone(a['rank']);self.assertLess(a['coverage_pct'],80)

    def test_small_samples_have_no_rank_and_no_fake_scores(self):
        e=self.evidence()
        for d in self.days:e[d,AGENTS[0]]['ratings']=[]
        r=podium.score_window(e,self.days,[]);self.assertEqual(r['ranked_count'],0)
        self.assertTrue(all(a['score'] is None for a in r['agents']))
        self.assertTrue(any('second qualified' in reason for a in r['agents'] for reason in a['reasons']))

    def test_feedback_prior_shrinks_small_perfect_sample(self):
        e=self.evidence()
        for d in self.days:e[d,AGENTS[0]]['ratings']=[5,5,5];e[d,AGENTS[1]]['ratings']=[4,4,4]
        r=podium.score_window(e,self.days,[]);a=r['agents'][0]
        self.assertLess(a['adjusted_csat'],5);self.assertGreater(a['adjusted_csat'],4.5)
        self.assertEqual(sum(r['weights'].values()),100)

    def test_quality_is_enabled_for_whole_league_only_with_common_samples(self):
        e=self.evidence();qa=[{'name':AGENTS[0],'date':self.days[0],'score':100} for _ in range(5)]
        r=podium.score_window(e,self.days,qa);self.assertFalse(r['qa_active']);self.assertNotIn('quality',r['weights'])
        qa.extend({'name':AGENTS[1],'date':self.days[0],'score':90} for _ in range(5))
        r=podium.score_window(e,self.days,qa);self.assertTrue(r['qa_active']);self.assertEqual(r['weights']['quality'],25)

    def test_quality_contract_rejects_unverified_duplicate_invalid_and_projects(self):
        p=self.root/'quality';p.mkdir();file=p/'call-audits.json'
        audit={'id':'qa1','name':AGENTS[0],'date':self.days[0],'earned':90,'possible':100,'critical_failure':True,'Customer':'PRIVATE'}
        body={'source':'frappe','verified':True,'audits':[audit]};file.write_text(json.dumps(body),encoding='utf-8')
        rows,msg=podium.quality(self.root);self.assertEqual(rows[0]['score'],0);self.assertNotIn('PRIVATE',json.dumps(rows))
        for bad in [{**body,'verified':False},{**body,'audits':[{**audit,'possible':0}]},[],{**body,'audits':[None]},{**body,'audits':[{**audit,'name':'Someone Else'}]}]:
            file.write_text(json.dumps(bad),encoding='utf-8');self.assertEqual(podium.quality(self.root)[0],[])
        # A duplicate or a bad row is skipped on its own; the rest still count.
        file.write_text(json.dumps({**body,'audits':[audit,audit,{**audit,'id':'qa2','possible':0},{**audit,'id':'qa3','critical_failure':False,'missed':['Answer within 10 seconds']}]}),encoding='utf-8')
        rows=podium.quality(self.root)[0];self.assertEqual([r['score'] for r in rows],[0,90]);self.assertEqual(rows[1]['missed'],['Answer within 10 seconds'])

    def test_weekly_badges_settle_only_closed_full_period_and_complete_sources(self):
        days=['2026-10-'+str(i).zfill(2) for i in range(5,12)];e=self.evidence(days)
        badges=podium.achievements(e,days,[],'2026-10-13')[AGENTS[0]]
        earned=[b for b in badges if b['state']=='earned' and b['period']=='week'];self.assertGreater(len(earned),4)
        self.assertTrue({'Steady star','Customer delight','Channel duo','League champion','Channel bridge'} <= {b['name'] for b in earned})
        partial=podium.achievements(e,days[:-1],[],'2026-10-13')[AGENTS[0]];self.assertFalse(any(b['state']=='earned' for b in partial if b['period']=='week'))
        e[days[0],AGENTS[0]]['verified']=0
        self.assertFalse(any(b['state']=='earned' for b in podium.achievements(e,days,[],'2026-10-13')[AGENTS[0]] if b['period']=='week'))

    def test_month_badges_are_progress_until_month_closes(self):
        windows=podium.achievement_windows(['2026-10-01','2026-10-12'],'2026-10-13')
        self.assertFalse(next(w for w in windows if w['kind']=='month')['complete'])

    def test_cups_share_ties_and_require_complete_history_to_settle(self):
        days=['2026-10-'+str(i).zfill(2) for i in range(5,12)];e=self.evidence(days)
        cups=podium.competitions(e,days,[],'2026-10-13')
        steady=next(c for c in cups if c['period']=='week' and c['key']=='reliability')
        self.assertEqual(steady['state'],'settled');self.assertEqual(steady['leaders'],AGENTS[:2])
        self.assertEqual(next(c for c in cups if c['key']=='quality' and c['period']=='month')['state'],'incomplete')
        week=next(c for c in cups if c['period']=='week' and c['key']=='quality')
        self.assertEqual(week['state'],'placement');self.assertIsNone(week['points']);self.assertEqual(week['leaders'],[])
        partial=podium.competitions(e,days[:-1],[],'2026-10-13')
        self.assertFalse(any(c['state']=='settled' for c in partial if c['period']=='week'))

    def test_cups_exclude_incomplete_coverage_and_do_not_inflate_league_score(self):
        e=self.evidence();before=podium.score_window(e,self.days,[])['agents'][0]['score']
        podium.achievements(e,self.days,[],'2026-10-13');podium.competitions(e,self.days,[],'2026-10-13')
        self.assertEqual(before,podium.score_window(e,self.days,[])['agents'][0]['score'])
        e[self.days[0],AGENTS[0]]['verified']=540
        cups=podium.competitions(e,self.days,[],'2026-10-13')
        self.assertTrue(all(c['points'] is None and not c['leaders'] for c in cups if c['period']!='day'))

    def test_week_selection_does_not_imply_complete_month_progress(self):
        rows=podium.achievements(self.evidence(),self.days,[],'2026-10-13')[AGENTS[0]]
        self.assertTrue(all(b['state']=='incomplete' for b in rows if b['period']=='month'))

    def test_known_hr_leave_is_excluded_without_unresolved_roster_penalty(self):
        schedule=[{'date':d,'name':n,'planned_minutes':None,'intervals':[],'day_type':'Regular','leave_recorded':True} for d in self.days for n in AGENTS]
        result=podium.build(self.root,self.days,[],[],schedule,{},[],datetime(2026,10,13,tzinfo=DUBAI))
        self.assertTrue(all(a['state']=='On leave' and a['score'] is None for a in result['agents']))
        self.assertFalse(any('unresolved' in reason for a in result['agents'] for reason in a['reasons']))

    def test_unique_answered_attribution_login_window_chat_dedupe_and_privacy(self):
        schedule=[{'date':d,'name':n,'planned_minutes':600,'intervals':[[480,1080]],'day_type':'Regular','leave_recorded':False} for d in self.days for n in AGENTS]
        attendance={d:{n:[[480,1080]] for n in AGENTS} for d in self.days}
        coverage=[{'date':d,**dict.fromkeys(['voice','chat','aux','login_logout'],True)} for d in self.days]
        at=datetime(2026,10,5,9,tzinfo=DUBAI)
        c={'id':'private-id','date':self.days[0],'dt':at,'first_dt':at,'kind':'Inbound','answered':1,'agents':[AGENTS[0]],'csat':5,'phone':'PRIVATE'}
        calls=[c,c,{**c,'id':'unanswered','answered':0},{**c,'id':'transfer','agents':AGENTS[:2]},{**c,'id':'internal','kind':'Internal'},{**c,'id':'outside','first_dt':at.replace(hour=20)}]
        chat={'Customer Phone Number':'PRIVATE','Started Date':'2026-10-05T08:55:00+04:00','Closed Date':'2026-10-05T09:00:00+04:00','Agent':AGENTS[0],'Rating':'5 stars','Customer Name':'PRIVATE','Notes':'PRIVATE'}
        with patch('podium.day_view',return_value={'agents':[{'name':n,'adjusted_adherence_pct':100} for n in AGENTS]}):
            result=podium.build(self.root,self.days,calls,[chat,chat],schedule,attendance,coverage,datetime(2026,10,13,tzinfo=DUBAI))
            a=next(a for a in result['agents'] if a['name']==AGENTS[0]);self.assertEqual(a['calls'],1);self.assertEqual(a['chats'],1)
            ambiguous=podium.build(self.root,self.days,[],[chat,{**chat,'Agent':AGENTS[1]}],schedule,attendance,coverage,datetime(2026,10,13,tzinfo=DUBAI))
            self.assertEqual(ambiguous['ambiguous_chats_excluded'],1)
            ahmed=podium.build(self.root,self.days,[],[{**chat,'Agent':'Ahmed'}],schedule,attendance,coverage,datetime(2026,10,13,tzinfo=DUBAI))
            self.assertEqual(next(a['chats'] for a in ahmed['agents'] if a['name']=='Ahmed Siddig'),1)
            self.assertEqual(next(a['chats'] for a in ahmed['agents'] if a['name']=='Taufeeq Ahmed'),0)
        text=json.dumps(result);self.assertNotIn('PRIVATE',text);self.assertNotIn('private-id',text);self.assertNotIn('Customer Phone',text)

    def build_fixture(self,calls=None,chats=None,coverage=None,attendance=None):
        schedule=[{'date':d,'name':n,'planned_minutes':600,'intervals':[[480,1080]],'day_type':'Regular','leave_recorded':False} for d in self.days for n in AGENTS]
        attendance=attendance if attendance is not None else {d:{n:[[480,1080]] for n in AGENTS} for d in self.days}
        coverage=coverage if coverage is not None else [{'date':d,**dict.fromkeys(['voice','chat','aux','login_logout'],True)} for d in self.days]
        scored=[{'name':n,'adjusted_adherence_pct':95,'adherence_pct':100,'adherence_minutes':600,'late_minutes':0,'excess_break_minutes':20,'concurrent_break_minutes':25} for n in AGENTS]
        with patch('podium.day_view',return_value={'agents':scored}):
            return podium.build(self.root,self.days,calls or [],chats or [],schedule,attendance,coverage,datetime(2026,10,13,tzinfo=DUBAI))

    def call(self,ident='a',direction='Inbound',rating=4,handle=300):
        at=datetime(2026,10,5,9,tzinfo=DUBAI)
        return {'id':ident,'date':self.days[0],'dt':at,'first_dt':at,'kind':direction,'answered':1,'agents':[AGENTS[0]],'csat':rating,'handle':handle}

    def test_all_twelve_reference_metrics_split_direction_aht_and_surveys(self):
        calls=[self.call(),self.call(),self.call('b','Outbound',2,900)]
        chat={'Customer Phone Number':'PRIVATE','Started Date':'2026-10-05T08:55:00+04:00','Closed Date':'2026-10-05T09:00:00+04:00','Agent':AGENTS[0],'Rating':'5 stars'}
        result=self.build_fixture(calls,[chat]);a=next(a for a in result['agents'] if a['name']==AGENTS[0]);m=a['metrics']
        self.assertEqual(len(result['metric_definitions']),12);self.assertEqual(set(m),{d['key'] for d in result['metric_definitions']})
        self.assertEqual(m['inbound_score']['samples'],1);self.assertEqual(m['outbound_score']['samples'],1)
        self.assertEqual(m['aht']['value'],10);self.assertEqual(m['aht']['samples'],2);self.assertIsNone(m['aht']['points'])
        self.assertEqual(m['call_csat']['value'],3);self.assertEqual(m['chat_csat']['value'],5)
        self.assertEqual(m['login_adherence']['value'],100);self.assertEqual(m['adherence']['value'],95)
        self.assertEqual(m['excess_breaks']['value'],80);self.assertEqual(m['concurrent_breaks']['value'],100)
        # Components overlap; combined compliance stays the source union result.
        self.assertEqual(a['reliability'],95);self.assertEqual(m['chats_handled']['value'],1)
        self.assertNotIn('PRIVATE',json.dumps(result))

    def test_reference_rates_normalize_hours_independently_of_chat_evidence(self):
        e=self.evidence()
        for d in self.days:
            for i,n in enumerate(AGENTS[:2]):
                minutes=600/(i+1);count=20/(i+1)
                e[d,n].update(verified=0,adjusted=0,calls=0,chats=0,ratings=[],
                    ref_planned=minutes,ref_covered=minutes,ref_adjusted=minutes,ref_voice_minutes=minutes,
                    ref_inbound=count,ref_outbound=count,ref_call_ratings=[4,4,4])
        result=podium.score_window(e,self.days,[])
        self.assertEqual(result['ranked_count'],0)
        for a in [a for a in result['agents'] if a['name'] in AGENTS[:2]]:
            self.assertEqual(a['metrics']['inbound_score']['value'],80);self.assertEqual(a['metrics']['outbound_score']['value'],80)
            self.assertEqual(a['metrics']['call_csat']['value'],4)

    def test_missing_chat_does_not_hide_verified_login_voice_or_call_csat(self):
        coverage=[{'date':d,'voice':True,'chat':False,'aux':True,'login_logout':True} for d in self.days]
        result=self.build_fixture([self.call()],coverage=coverage);a=next(a for a in result['agents'] if a['name']==AGENTS[0])
        self.assertIsNone(a['score']);self.assertEqual(a['calls'],0)
        self.assertEqual(a['metrics']['login_adherence']['value'],100);self.assertEqual(a['metrics']['aht']['value'],5)
        self.assertEqual(a['metrics']['call_csat']['value'],4);self.assertIsNone(a['metrics']['chats_handled']['value'])

    def test_closed_only_chat_evidence_is_available_without_missed_export(self):
        coverage=[{'date':d,'voice':True,'chat':False,'chat_closed':True,'aux':True,'login_logout':True} for d in self.days]
        chat={'Customer Phone Number':'PRIVATE','Started Date':'2026-10-05T08:55:00+04:00','Closed Date':'2026-10-05T09:00:00+04:00','Agent':AGENTS[0],'Rating':'5 stars'}
        result=self.build_fixture(chats=[chat],coverage=coverage);a=next(a for a in result['agents'] if a['name']==AGENTS[0])
        self.assertEqual(a['metrics']['chats_handled']['value'],1);self.assertEqual(a['metrics']['chat_csat']['value'],5)
        self.assertEqual(a['chats'],0);self.assertIsNone(a['score'])

    def test_qa_mtd_includes_unselected_month_dates_excludes_today_and_other_month(self):
        p=self.root/'quality';p.mkdir();audits=[{'id':str(i),'name':AGENTS[0],'date':d,'earned':100,'possible':100,'critical_failure':critical} for i,(d,critical) in enumerate([
            ('2026-10-01',False),('2026-10-04',True),('2026-10-13',False),('2026-09-30',False)])]
        (p/'call-audits.json').write_text(json.dumps({'source':'frappe','verified':True,'audits':audits}),encoding='utf-8')
        result=self.build_fixture();a=next(a for a in result['agents'] if a['name']==AGENTS[0]);m=a['metrics']['qa_mtd']
        self.assertEqual(m['from'],'2026-10-01');self.assertEqual(m['to'],'2026-10-12');self.assertEqual(m['samples'],2);self.assertEqual(m['value'],50)
        self.assertEqual(a['qa_audits'],0);self.assertIsNone(a['quality']);self.assertFalse(result['qa_active'])

    def test_qa_month_historical_and_future_boundaries(self):
        self.assertEqual(podium.qa_month('2026-09-07','2026-10-13')['to'],'2026-09-30')
        self.assertIsNone(podium.qa_month('2026-11-07','2026-10-13')['to'])

    def test_verified_absence_is_zero_coverage_but_not_zero_lateness(self):
        schedule=[{'date':d,'name':n,'planned_minutes':600,'intervals':[[480,1080]],'day_type':'Regular','leave_recorded':False} for d in self.days for n in AGENTS]
        coverage=[{'date':d,**dict.fromkeys(['voice','chat','aux','login_logout'],True)} for d in self.days]
        scored=[{'name':n,'adjusted_adherence_pct':0,'adherence_pct':0,'adherence_minutes':0,'late_minutes':None,'excess_break_minutes':0,'concurrent_break_minutes':0} for n in AGENTS]
        with patch('podium.day_view',return_value={'agents':scored}):
            result=podium.build(self.root,self.days,[],[],schedule,{d:{n:[] for n in AGENTS} for d in self.days},coverage,datetime(2026,10,13,tzinfo=DUBAI))
        m=result['agents'][0]['metrics'];self.assertEqual(m['login_adherence']['value'],0);self.assertEqual(m['adherence']['value'],0)
        self.assertIsNone(m['late_login']['value']);self.assertIn('4 verified shifts without login',m['late_login']['note'])

    def test_analytics_passes_closed_chats_to_reference_even_without_missed_file(self):
        import test_shift_activity
        from analytics import report
        helper=test_shift_activity.ShiftActivityTests();helper.setUp();self.addCleanup(helper.doCleanups)
        folder=helper.fixture([]);(folder/'twixor-closed.xlsx').write_bytes(b'fixture-reader-is-mocked')
        chat={'Customer Phone Number':'PRIVATE','Started Date':helper.day+'T08:55:00+04:00','Closed Date':helper.day+'T09:00:00+04:00','Agent':'Neha Singh','Rating':'5 stars'}
        with patch('analytics.read_export',return_value=[chat]):result=report(helper.root,helper.day,helper.day)
        a=next(a for a in result['podium']['agents'] if a['name']=='Neha Singh')
        self.assertFalse(result['coverage'][0]['chat']);self.assertTrue(result['coverage'][0]['chat_closed'])
        self.assertEqual(a['metrics']['chats_handled']['value'],1);self.assertEqual(a['metrics']['chat_csat']['value'],5)
        self.assertIsNone(result['chat']);self.assertNotIn('PRIVATE',json.dumps(result))
