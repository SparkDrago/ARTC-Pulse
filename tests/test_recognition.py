"""Role milestones use verified evidence and leave the career ledger untouched."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import career
import podium
import rosters
from auth import agent_report
from test_pilot import TestDirectory

DAYS=['2026-10-'+str(n).zfill(2) for n in range(5,12)]


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        tmp=TestDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)

    def evidence(self,group):
        names=(rosters.OUTBOUND if group=='outbound' else rosters.QUALIFIERS)[:2]
        return {(d,n):{'planned':480,'verified':480,'adjusted':475.2,'unknown':False,
            'calls':80,'chats':25,'ratings':[4.8]*10,
            'ref_planned':480,'ref_covered':480,'ref_adjusted':475.2,
            'ref_voice_minutes':480,'ref_chat_minutes':480,'ref_outbound':60,'ref_inbound':20,
            'ref_chats':25,'ref_call_ratings':[4.8]*10,'ref_chat_ratings':[4.8]*10}
            for d in DAYS for n in names}

    def badges(self,group,evidence=None,today='2026-10-13'):
        with rosters.scope(self.root,group,DAYS[0],DAYS[-1]):
            result=podium.achievements(evidence or self.evidence(group),DAYS,[],today)
        name=(rosters.OUTBOUND if group=='outbound' else rosters.QUALIFIERS)[0]
        return [b for b in result[name] if b['period']=='week']

    def test_outbound_and_qualifier_collections_have_distinct_crafts(self):
        q=self.badges('qualifiers');o=self.badges('outbound')
        self.assertTrue({'inbound','chat','balance'}<={b['family'] for b in q})
        self.assertTrue({'inbound','chat','balance'}.isdisjoint({b['family'] for b in o}))
        self.assertTrue(all(b['role']=='outbound' for b in o))
        self.assertIn('Conversation builder',{b['name'] for b in o})
        self.assertIn('Channel bridge',{b['name'] for b in q})
        self.assertNotEqual({b['name'] for b in q},{b['name'] for b in o})

    def test_answered_outbound_milestones_exclude_inbound_and_attempt_counts(self):
        e=self.evidence('outbound')
        for row in e.values():row.update(calls=999,ref_outbound=0,ref_inbound=999)
        badges=self.badges('outbound',e)
        connections=[b for b in badges if b['id'].endswith((':voice_10',':voice_25',':voice_50'))]
        self.assertEqual([b['value'] for b in connections],[0,0,0])
        self.assertFalse(any(b['state']=='earned' for b in connections))
        self.assertIsNone(next(b for b in badges if b['id'].endswith(':outbound_pace_80'))['value'])

    def test_legacy_voice_thresholds_and_ids_are_preserved_with_new_landmarks(self):
        badges=self.badges('outbound')
        self.assertEqual({b['id'].split(':')[-1]:b['target'] for b in badges if b['id'].endswith((':voice_10',':voice_25',':voice_50'))},{'voice_10':10,'voice_25':25,'voice_50':50})
        self.assertEqual(next(b for b in badges if b['id'].endswith(':outbound_landmark_week'))['target'],250)

    def test_score_badges_measure_actual_cohort_score_without_extra_points(self):
        e=self.evidence('outbound')
        with rosters.scope(self.root,'outbound',DAYS[0],DAYS[-1]):
            before=podium.score_window(e,DAYS,[])['agents'][0]['score']
            badges=podium.achievements(e,DAYS,[],'2026-10-13')[rosters.OUTBOUND[0]]
            self.assertTrue(all(b['value']==before for b in badges if b['period']=='week' and b['family']=='score'))
            self.assertEqual(before,podium.score_window(e,DAYS,[])['agents'][0]['score'])

    def test_trust_and_quality_landmarks_wait_for_their_own_samples(self):
        e=self.evidence('outbound')
        for row in e.values():row['ref_call_ratings']=[5]
        badges=self.badges('outbound',e)
        pending=[b for b in badges if b['family'] in ('quality','feedback')]
        self.assertTrue(all(b['value'] is None for b in pending))
        self.assertTrue(all(b['state']!='earned' for b in pending))

    def test_new_period_goals_cannot_settle_before_close_or_without_full_coverage(self):
        self.assertFalse(any(b['state']=='earned' for b in self.badges('outbound',today=DAYS[-1])))
        e=self.evidence('qualifiers');e[DAYS[0],rosters.QUALIFIERS[0]]['verified']=400
        self.assertFalse(any(b['state']=='earned' for b in self.badges('qualifiers',e)))

    def test_chapter_map_covers_all_100_levels_once_per_role(self):
        maps=[]
        for group in rosters.GROUPS:
            chapters=career.journey(group);maps.append([r['name'] for r in chapters])
            self.assertEqual([n for r in chapters for n in range(r['level'],r['through']+1)],list(range(1,101)))
            self.assertGreaterEqual(len({r['icon_key'] for r in chapters}),10)
            self.assertEqual(chapters[-1]['xp'],99000)
        self.assertNotEqual(*maps)

    def test_role_titles_preserve_xp_levels_and_old_career_badge_thresholds(self):
        ledger={'days':{'one':{'person':'test-person','xp':24000,'completed':500,'state':'settled','date':DAYS[0]}}}
        for group in rosters.GROUPS:
            c=career.view(self.root,'test-person',ledger,group);badges=career.career_badges(c,group)
            self.assertEqual((c['xp'],c['level'],c['next_xp']),(24000,25,25000))
            self.assertEqual(next(b for b in badges if b['id']=='career:five_hundred')['target'],500)
            self.assertTrue(any(b['id']=='career:level_20' and b['state']=='earned' for b in badges))
            self.assertGreaterEqual(len({b['icon_key'] for b in badges}),15)
        self.assertFalse((self.root/'podium/career.json').exists())

    def test_shared_badges_keep_design_metadata_but_not_private_evidence(self):
        badges=self.badges('qualifiers');data={'podium':{'agents':[{'name':'owner','achievements':[]},{'name':'peer','achievements':badges}]}}
        peer=agent_report(data,'owner')['podium']['agents'][1]
        self.assertIn('icon_key',peer['achievements'][0]);self.assertIn('family',peer['achievements'][0])
        for b in peer['achievements']:
            self.assertTrue({'value','progress','eligible','target_met','evidence_reasons'}.isdisjoint(b))


NODE=shutil.which('node') or str(Path(os.environ.get('USERPROFILE',''))/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe')
HARNESS=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
class Element{
 constructor(tag,text,cls){this.tag=tag;this.textContent=text;this.className=cls||'';this.children=[];this.attributes={};}
 append(...items){this.children.push(...items);}setAttribute(k,v){this.attributes[k]=v;}addEventListener(){}
 get lastChild(){return this.children.at(-1);}get all(){return this.children.flatMap(e=>[e,...e.all]);}
}
const context={localStorage:{getItem(){return 'off'}},el:(...args)=>new Element(...args),svg:(tag,attrs)=>Object.assign(new Element(tag),{attributes:attrs}),f:n=>String(n)};
context.window=context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),context); // Shared production duration helper.
vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),context); // Real Podium controller.
context.player=JSON.parse(process.argv[3]);
vm.runInContext(`
 const journey=podiumJourney(player),levels=journey.all.filter(e=>e.tag==='span'&&/^\\d+$/.test(e.textContent));
 if(levels.length!==100)throw Error('Expected all 100 levels');
 if(levels.filter(e=>e.attributes['aria-current']==='step').length!==1)throw Error('Current level must be identified');
 const badge=podiumBadgeCard(player.achievements[0]);
 if(!badge.className.includes('badge-family-'))throw Error('Craft silhouette missing');
 if(!badge.all.some(e=>e.tag==='progress'))throw Error('Measured badge progress missing');
 const timed=podiumBadgeCard({name:'Measured shift',state:'near',family:'reliability',tier:'foundation',icon_key:'clock',value:90,target:120,unit:'minutes',from:'day',to:'day'});
 if(!timed.all.some(e=>e.tag==='small'&&e.textContent==='01:30:00 / target 02:00:00'))throw Error('Measured badge must use the shared HH:MM:SS duration formatter');
 const shared=podiumBadgeCard({name:'Shared win',state:'earned',family:'outbound',tier:'mastery',icon_key:'headset',from:'day',to:'day'});
 if(shared.all.some(e=>e.tag==='progress'))throw Error('Shared badges must not fabricate private progress');
`,context);
console.log(JSON.stringify({passed:true,production_writes:0}));
'''


@unittest.skipUnless(Path(NODE).exists(),'Node is required for Podium UI regression')
class RecognitionUiTests(unittest.TestCase):
    setUp=RecognitionTests.setUp
    evidence=RecognitionTests.evidence
    badges=RecognitionTests.badges
    def test_role_path_and_badge_render_use_the_real_controller(self):
        for group in rosters.GROUPS:
            c=career.view(self.root,'test-person',{'days':{}},group)
            player={'career':c,'achievements':self.badges(group)}
            result=subprocess.run([NODE,'-e',HARNESS,str(Path(podium.__file__).parent/'static/duration.js'),str(Path(podium.__file__).parent/'static/podium.js'),json.dumps(player)],capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue(json.loads(result.stdout)['passed'])


if __name__=='__main__':unittest.main()
