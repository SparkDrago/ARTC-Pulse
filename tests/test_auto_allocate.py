"""Open-tab auto-allocation: runs in hours, skips when paused/busy, stops after a failure."""
import json, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = r'''
const vm=require('vm'),fs=require('fs'),assert=require('assert');
const code=fs.readFileSync(process.argv[1],'utf8');
async function scenario(dubaiTime,api){
  const RealDate=Date,fixed=new RealDate('2026-11-13T'+dubaiTime+':00+04:00').getTime();
  class FakeDate extends RealDate{constructor(...a){super(...(a.length?a:[fixed]));}static now(){return fixed;}}
  const store={},calls=[];
  const c={console,Intl,Math,JSON,String,Number,Promise,Error,Event:class{constructor(t){this.type=t;}},
    Date:FakeDate,setTimeout:()=>0,setInterval:()=>0,
    localStorage:{getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=v;},removeItem:k=>{delete store[k];}},
    addEventListener(){},dispatchEvent(){},
    pulseFetch:async(path,body)=>{calls.push(path+(body?' POST':''));return api(path,body);}};
  c.window=c;vm.createContext(c);vm.runInContext(code,c);
  const A=c.PulseAutoAllocate;A.set(true);await A._run();return {state:A.state,calls};
}
const ready={settings:{enabled:true},requests:[],execution_mode:'cloud-manual',connection_ready:true,last_run:null};
(async()=>{
  let r=await scenario('10:00',p=>p==='/api/fair-play'?ready:p==='/api/operations'?{operations:[]}:p==='/api/bootstrap'?{csrf:'t'}:{message:'5 owner changes verified'});
  assert.ok(r.calls.includes('/api/fair-play/request POST'));assert.equal(r.state.last.kind,'done');assert.equal(r.state.enabled,true);
  r=await scenario('19:30',()=>ready);assert.ok(!r.calls.some(c=>c.includes('/api/fair-play')));assert.equal(r.state.last.kind,'skip');
  r=await scenario('10:00',p=>p==='/api/fair-play'?{...ready,settings:{enabled:false}}:{});assert.ok(!r.calls.includes('/api/fair-play/request POST'));assert.match(r.state.last.message,/paused/);
  r=await scenario('10:00',p=>p==='/api/fair-play'?ready:p==='/api/operations'?{operations:[{id:1}]}:{});assert.ok(!r.calls.includes('/api/fair-play/request POST'));assert.equal(r.state.enabled,true);
  r=await scenario('10:00',p=>{if(p==='/api/fair-play')return ready;if(p==='/api/operations')return {operations:[]};if(p==='/api/bootstrap')return {csrf:'t'};throw new Error('Zoho returned HTTP 400');});
  assert.equal(r.state.enabled,false);assert.equal(r.state.last.kind,'error');assert.match(r.state.last.message,/HTTP 400/);
  r=await scenario('10:00',p=>{if(p==='/api/fair-play')return ready;if(p==='/api/operations')return {operations:[]};if(p==='/api/bootstrap')return {csrf:'t'};throw new Error('Another cloud operation is running; wait for its result');});
  assert.equal(r.state.enabled,true);assert.equal(r.state.last.kind,'skip');
  r=await scenario('10:00',p=>p==='/api/fair-play'?{...ready,last_run:{requires_audit:true}}:{});assert.equal(r.state.enabled,false);
  console.log('ok');
})().catch(e=>{console.error(e);process.exit(1);});
'''


class AutoAllocate(unittest.TestCase):
    def test_scenarios(self):
        r = subprocess.run(['node', '-e', SCRIPT, str(ROOT / 'app/static/auto-allocate.js')], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)


if __name__ == '__main__':
    unittest.main()
