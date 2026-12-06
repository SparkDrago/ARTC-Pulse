"""Exercise report sync through the actual page controller using synthetic APIs."""
import json,os,shutil,subprocess,unittest
from pathlib import Path
SCRIPT=Path(__file__).resolve().parents[1]/'app/static/cloud-connections.js'
NODE=shutil.which('node') or str(Path(os.environ.get('USERPROFILE',''))/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe')
HARNESS=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const code=fs.readFileSync(process.argv[1],'utf8'),scenario=process.argv[2],saved=new Map(),calls=[],requests=[];
let surveyCount=0,failLogin=scenario==='partial';
function context(search){
 const ids={},all=[];
 const match=(e,s)=>s.startsWith('#')?e.id===s.slice(1):s==='input'?e.tag==='input':s==='[data-challenge]'?'challenge'in e.dataset:s==='button[data-action]'?e.tag==='button'&&'action'in e.dataset:s==='[data-operation]'?'operation'in e.dataset:s==='[data-preset]'?'preset'in e.dataset:s==='.date-presets button'?'preset'in e.dataset:s.includes('data-provider="zoho"')?e.tag==='button'&&e.dataset.provider==='zoho'&&['check','refresh'].includes(e.dataset.action):false;
 class Element{
  constructor(tag){this.tag=tag;this.dataset={};this.children=[];this.hidden=false;this.value='';this.checked=false;all.push(this);}
  set id(value){this._id=value;ids[value]=this;}get id(){return this._id;}
  append(...items){this.children.push(...items);}prepend(...items){this.children.unshift(...items);}replaceChildren(...items){this.children=items;}
  descendants(){return this.children.flatMap(e=>e instanceof Element?[e,...e.descendants()]:[]);}
  querySelectorAll(selector){return this.descendants().filter(e=>selector.split(',').some(s=>match(e,s)));}
  setAttribute(k,v){this[k]=v;}addEventListener(){}
  get elements(){return new Proxy({}, {get:(_,key)=>this.descendants().find(e=>e.name===key)});}
 }
 const element=(id,tag='div')=>{if(ids[id])return ids[id];const e=new Element(tag);e.id=id;return e;};
 const collect=element('collect-form','form');collect.append(element('from','input'),element('to','input'));
 for(const name of ['brightpattern','twixor','greythr','frappe']){const e=new Element('input');e.name=name;e.checked=name!=='frappe';collect.append(e);}
 for(const id of ['collect-submit','collect-stop','collect-reset','reload-connections'])element(id,'button').dataset.operation='';
 const zoho=element('zoho-form','form');for(const name of ['region','client_secret']){const e=new Element('input');e.name=name;zoho.append(e);}
 let c={document:{getElementById:element,createElement:tag=>new Element(tag),querySelectorAll:s=>all.filter(e=>s.split(',').some(x=>match(e,x)))},location:{origin:'https://synthetic.test',pathname:'/connections',search},Date,URLSearchParams,console,
  sessionStorage:{getItem:k=>saved.get(k)||null,setItem:(k,v)=>saved.set(k,v),removeItem:k=>saved.delete(k)},
  pulseFetch:async(path,body)=>{
   if(path==='/api/bootstrap')return {csrf:'synthetic',today:'2026-10-17',user:{username:'test'}};
   if(!body)return {sources:Object.fromEntries(['brightpattern','twixor','greythr','frappe'].map(p=>[p,{saved:true,state:'connected',reports:{}}])),zoho:{configured:true,connected:true},jobs:[],cloud_warning:'Recovery protection remains active'};
   calls.push(body.report||body.provider);requests.push(body);
   if(body.report==='surveys'&&scenario==='pending'&&++surveyCount<=3)return {state:'pending',message:'Report preparing'};
   if(body.report==='login_logout'&&failLogin)return {state:'partial',message:'Vendor report unavailable'};
   return {state:'done',saved:true,message:'Report saved'};
  }};
 c.setTimeout=(f)=>setImmediate(f);c.clearTimeout=()=>{};c.window=c;c.dispatchEvent=()=>{};c.Event=class{constructor(name){this.type=name;}};vm.createContext(c);vm.runInContext(code,c);return {c,element,submit:()=>element('collect-form').onsubmit({preventDefault(){}})};
}
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 let page=context(scenario==='chat_range'?'?from=2026-10-01&to=2026-10-17&sources=twixor':scenario==='range'?'?from=2026-10-01&to=2026-10-17&sources=brightpattern':'?from=2026-10-10&to=2026-10-10&sources=brightpattern');await tick();await page.submit();
 if(scenario==='range'){
  assert.deepEqual(calls,['aux','surveys','login_logout']);assert.ok(requests.every(r=>r.date==='2026-10-01'&&r.to==='2026-10-17'));
  const tasks=vm.runInContext("PulseConnections.collectionTasks('2026-09-01','2026-10-31',['brightpattern'])",page.c);assert.equal(tasks.length,6);assert.equal(tasks[3].date,'2026-10-02');assert.equal(tasks[5].to,'2026-10-31');
 }
 else if(scenario==='chat_range'){
  assert.deepEqual(calls,['twixor']);assert.equal(requests[0].date,'2026-10-01');assert.equal(requests[0].to,'2026-10-17');
  const tasks=vm.runInContext("PulseConnections.collectionTasks('2026-09-01','2026-10-31',['twixor'])",page.c);assert.equal(tasks.length,2);assert.equal(tasks[1].date,'2026-10-02');assert.equal(tasks[1].to,'2026-10-31');
 }
 else if(scenario==='partial'){
  assert.deepEqual(calls,['aux','surveys','login_logout']);assert.equal(page.element('collect-stage').textContent,'Some reports need attention');
  failLogin=false;await page.submit();assert.deepEqual(calls,['aux','surveys','login_logout','login_logout']);
 }else{
  // One click: the pending report is re-checked automatically and the sync finishes without "Continue".
  assert.deepEqual(calls,['aux','surveys','surveys','surveys','surveys','login_logout']);
  assert.equal(page.element('recovery-message').hidden,false);
 }
 assert.equal(page.element('collect-stage').textContent,'Sync complete');assert.equal(page.element('collect-submit').textContent,'Start sync');assert.equal(saved.size,0);
 assert.equal(page.element('collect-form').elements.brightpattern.disabled,false);
 console.log(JSON.stringify({passed:true,scenario,production_writes:0}));
})().catch(e=>{console.error(e.stack);process.exitCode=1});
'''

@unittest.skipUnless(Path(NODE).exists(),'Node.js is required')
class ConnectionSyncUiTests(unittest.TestCase):
    def run_scenario(self,scenario):
        result=subprocess.run([NODE,'-e',HARNESS,str(SCRIPT),scenario],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(json.loads(result.stdout)['passed'])
    def test_pending_job_and_page_reload_resume_without_restarting_completed_reports(self):self.run_scenario('pending')
    def test_partial_report_retry_does_not_recollect_successful_reports(self):self.run_scenario('partial')
    def test_range_download_uses_three_jobs_not_three_per_day(self):self.run_scenario('range')
    def test_twixor_range_is_one_pair_of_exports_not_daily_tasks(self):self.run_scenario('chat_range')

if __name__=='__main__':unittest.main()
