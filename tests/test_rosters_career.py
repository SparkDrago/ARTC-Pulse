import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import rosters,career,podium,fair_play
from cloud_sources import project_csv
from test_pilot import TestDirectory
from cohort import full_cohort

DAY='2026-10-13'

class RosterCareerTests(unittest.TestCase):
    def setUp(self):
        full_cohort(self);self.tmp=TestDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)

    def test_outbound_defaults_use_confirmed_logins_and_never_zoho_owners(self):
        with rosters.scope(self.root,'outbound',DAY,DAY):
            self.assertEqual(rosters.names(),rosters.OUTBOUND)
            self.assertEqual(dict(rosters.logins()),{'arya':'Arya Mohite','gadira':'Gadera Soliman','moustafa':'Moustafa Hawaash'})
            self.assertTrue(set(rosters.names()).isdisjoint(fair_play.rules()['owner_ids']))

    def test_simultaneous_requests_cannot_mix_identity_maps(self):
        barrier=threading.Barrier(2)
        def read(group):
            with rosters.scope(self.root,group,DAY,DAY):
                barrier.wait(timeout=5)
                return rosters.names(),dict(rosters.logins())
        with ThreadPoolExecutor(2) as pool:
            a=pool.submit(read,'qualifiers');b=pool.submit(read,'outbound')
            qualifiers,ql=a.result();outbound,ol=b.result()
        self.assertEqual(qualifiers,rosters.QUALIFIERS);self.assertEqual(outbound,rosters.OUTBOUND)
        self.assertNotIn('arya',ql);self.assertNotIn('taufeeq',ol);self.assertEqual(rosters.names(),rosters.QUALIFIERS)

    def test_source_aliases_are_case_insensitive(self):
        with rosters.scope(self.root,'all',DAY,DAY):self.assertEqual(rosters.aliases().get('ARYA MOHITE'),'Arya Mohite')

    def test_archive_keeps_historical_identity_and_can_restore(self):
        r=next(r for r in rosters.load(self.root)['agents'] if r['name']=='Arya Mohite')
        original=r['id'];saved=rosters.save(self.root,{'id':original,'action':'archive','revision':rosters.public(self.root)['revision']},'supervisor')
        self.assertNotIn('Arya Mohite',[r['name'] for r in rosters.members(self.root,'outbound')])
        self.assertIn('Arya Mohite',[r['name'] for r in rosters.members(self.root,'outbound',DAY,DAY)])
        rosters.save(self.root,{'id':original,'action':'restore','revision':saved['revision']},'supervisor')
        self.assertEqual(rosters.find(self.root,'Arya Mohite')['id'],original)

    def test_new_identity_cannot_reuse_another_agents_login_or_stale_revision(self):
        body={'name':'New Agent','group':'outbound','calls':['arya'],'aux':[],'chat':[],'hr':[],'revision':rosters.public(self.root)['revision']}
        with self.assertRaisesRegex(ValueError,'alias'):rosters.save(self.root,body,'supervisor')
        body.update(calls=['new_agent'],revision='old')
        with self.assertRaisesRegex(ValueError,'changed'):rosters.save(self.root,body,'supervisor')

    def test_reporting_addition_does_not_expand_zoho_owner_scope(self):
        owners=fair_play.rules()['owner_ids'].copy()
        result=rosters.save(self.root,{'name':'New Agent','group':'qualifiers','calls':['new_agent'],'aux':[],'chat':[],'hr':[],'revision':rosters.public(self.root)['revision']},'supervisor')
        self.assertTrue(result['saved']);self.assertEqual(fair_play.rules()['owner_ids'],owners)
        self.assertEqual(len(rosters.members(self.root,'qualifiers')),8)

    def test_cloud_projection_retains_only_selected_reporting_identity(self):
        raw=b'Agent,Duration Sec,Activity Label,Entry Date,End Date,Session ID,detail\nArya Mohite,60,Ready,13-10-26 08:00,13-10-26 08:01,test-session,\n'
        self.assertNotIn(b'Arya Mohite',project_csv(raw,'aux',b'synthetic-key'))
        with rosters.scope(self.root,'all',DAY,DAY):self.assertIn(b'Arya Mohite',project_csv(raw,'aux',b'synthetic-key'))

    def test_old_qualifier_only_files_cannot_support_outbound_awards(self):
        self.assertTrue(rosters.source_supported(self.root,DAY,'Taufeeq Ahmed','aux'))
        self.assertFalse(rosters.source_supported(self.root,DAY,'Arya Mohite','aux'))
        with rosters.scope(self.root,'all',DAY,DAY):rosters.record_coverage(self.root,DAY,['aux'])
        self.assertTrue(rosters.source_supported(self.root,DAY,'Arya Mohite','aux'))

    def test_unmatched_provider_spelling_does_not_award_false_absence(self):
        with rosters.scope(self.root,'all',DAY,DAY):rosters.record_coverage(self.root,DAY,['aux'],seen={'Arya Mohite'},unmatched={'Unmapped employee'})
        self.assertTrue(rosters.source_supported(self.root,DAY,'Arya Mohite','aux'))
        self.assertFalse(rosters.source_supported(self.root,DAY,'Gadera Soliman','aux'))
        self.assertEqual(rosters.public(self.root)['unmatched_sources'][0]['names'],['Unmapped employee'])

    def test_daily_customer_badge_still_requires_ten_ratings(self):
        e={(DAY,n):{**self.evidence(),'ratings':[5]} for n in rosters.QUALIFIERS[:2]}
        badges=podium.achievements(e,[DAY],[],'2026-10-15')
        badge=next(b for b in badges[rosters.QUALIFIERS[0]] if b['period']=='day' and b['name']=='Customer delight')
        self.assertIsNone(badge['value']);self.assertNotEqual(badge['state'],'earned')

    def evidence(self,completed=30):
        return {'planned':480,'verified':480,'ref_covered':480,'ref_adjusted':450,'adjusted':450,'calls':completed,'chats':0,'unknown':False}

    def test_career_awards_require_closed_complete_meaningful_evidence(self):
        e=self.evidence();self.assertEqual(career.award(DAY,e,'2026-10-15')['xp'],360)
        for changed in ({'unknown':True},{'verified':0},{'planned':0},{'ref_covered':200},{'calls':4}):
            self.assertEqual(career.award(DAY,{**e,**changed},'2026-10-15')['xp'],0)
        self.assertEqual(career.award('2026-10-15',e,'2026-10-15')['xp'],0)
        self.assertEqual(career.award('2026-10-16',e,'2026-10-15')['xp'],0)

    def seed_report(self,completed=30):
        def report(root,start,end):
            career._capture.get().update({(start,name):self.evidence(completed) for name in rosters.names(start)})
            return {'podium':{}}
        return report

    def test_repeated_history_sync_upserts_once_per_person_and_day(self):
        with patch('analytics.report',side_effect=self.seed_report()):
            first=career.reconcile(self.root,[DAY]);again=career.reconcile(self.root,[DAY,DAY])
        self.assertEqual(first['changed_awards'],10);self.assertEqual(again['changed_awards'],0)
        self.assertEqual(len(career.read(self.root)['days']),10)
        c=career.view(self.root,rosters.stable_id('Arya Mohite'))
        self.assertEqual(c['xp'],360);self.assertEqual(c['verified_days'],1)

    def test_evidence_correction_replaces_award_instead_of_adding(self):
        with patch('analytics.report',side_effect=self.seed_report()):career.reconcile(self.root,[DAY])
        with patch('analytics.report',side_effect=self.seed_report(10)):career.reconcile(self.root,[DAY])
        self.assertEqual(career.view(self.root,rosters.stable_id('Arya Mohite'))['xp'],320)
        with patch('analytics.report',side_effect=self.seed_report(0)):career.reconcile(self.root,[DAY])
        self.assertEqual(career.view(self.root,rosters.stable_id('Arya Mohite'))['xp'],0)

    def test_career_level_boundaries_and_cap(self):
        person='synthetic-person'
        for xp,level in ((0,1),(999,1),(1000,2),(98000,99),(99000,100),(200000,100)):
            ledger={'days':{'one':{'person':person,'xp':xp,'state':'settled','completed':10,'date':DAY}}}
            c=career.view(self.root,person,ledger);self.assertEqual(c['level'],level)
            self.assertEqual(c['next_xp'],None if level==100 else level*1000)

    def test_recurring_break_corrections_reconcile_cached_matching_weekdays(self):
        folder=self.root/'schedules';folder.mkdir()
        (folder/'2026-10.json').write_text(json.dumps({'days':[{'date':d} for d in ('2026-10-06','2026-10-12','2026-10-13')]}))
        self.assertEqual(career.affected_days(self.root,{'date':DAY,'action':'breaks','scope':'weekday'}),['2026-10-06',DAY])

    def test_report_reads_do_not_write_career_state(self):
        league={'agents':[{'name':'Arya Mohite','xp':500,'achievements':[]}],'selected_days':[]}
        career.attach(self.root,league,{},'2026-10-15')
        self.assertFalse((self.root/'podium/career.json').exists())
        self.assertEqual(league['agents'][0]['career']['state'],'awaiting_history')

    def test_daily_profile_can_rank_without_ten_ratings(self):
        e={(DAY,n):{**self.evidence(),'ratings':[]} for n in rosters.QUALIFIERS[:2]}
        scores=podium.score_window(e,[DAY],[],profile='daily')
        self.assertEqual(scores['ranked_count'],2);self.assertEqual(scores['weights'],{'reliability':50,'contribution':50})
        self.assertTrue(all(a['components']['feedback'] is None for a in scores['agents'][:2]))

    def test_daily_badges_do_not_settle_today(self):
        window=next(w for w in podium.achievement_windows([DAY],DAY) if w['kind']=='day')
        self.assertFalse(window['complete']);self.assertTrue(window['history_complete'])

    def test_outbound_period_is_voice_only_and_has_separate_peers(self):
        days=['2026-10-09','2026-10-10','2026-10-11','2026-10-12']
        with rosters.scope(self.root,'outbound',days[0],days[-1]):
            e={(d,n):{**self.evidence(),'ratings':[]} for d in days for n in rosters.OUTBOUND}
            scores=podium.score_window(e,days,[])
        self.assertEqual(scores['ranked_count'],3)
        self.assertEqual({a['name'] for a in scores['agents']},set(rosters.OUTBOUND))
        self.assertEqual(scores['weights'],{'reliability':40,'contribution':60})
        with rosters.scope(self.root,'outbound',days[0],days[-1]):
            for item in e.values():item['chats']=999
            scores=podium.score_window(e,days,[])
            badges=podium.achievements(e,days,[],'2026-10-15')
        self.assertTrue(all(a['chats']==0 for a in scores['agents']))
        self.assertFalse(any(b['name'] in ('Channel duo','Chat charmer','Channel bridge','Inbound cup winner') for b in badges[rosters.OUTBOUND[0]]))

if __name__=='__main__':unittest.main()
