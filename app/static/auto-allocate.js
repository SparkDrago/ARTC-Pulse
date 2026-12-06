// Auto-allocate from an open supervisor tab: runs "Distribute now" every 10 minutes,
// 08:00–18:00 Dubai, only while this page is open. Safe by default:
// skips while paused, busy or not ready; switches itself off after a failure.
(()=>{
if(window.PulseAutoAllocate)return;
const KEY='pulse-auto-allocate',LEASE='pulse-auto-allocate-lease',EVERY=10*60*1000,START=8*60,END=18*60,TAB=Math.random().toString(36).slice(2);
const read=()=>{try{return JSON.parse(localStorage.getItem(KEY))||{};}catch{return {};}};
const write=v=>{try{localStorage.setItem(KEY,JSON.stringify(v));}catch{}};
let state={enabled:false,nextAt:0,last:null,...read()},running=false;
const listeners=new Set(),emit=()=>{write(state);listeners.forEach(f=>{try{f(state);}catch{}});};
const dubai=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Dubai',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const clock=t=>dubai.format(new Date(t));
const minutesNow=()=>{const [h,m]=dubai.format(new Date()).split(':').map(Number);return h*60+m;};
const inHours=()=>{const m=minutesNow();return m>=START&&m<END;};
function lease(){
 // One tab runs at a time on this computer; the cloud also refuses overlapping operations.
 try{const l=JSON.parse(localStorage.getItem(LEASE)||'null');if(l&&l.tab!==TAB&&l.until>Date.now())return false;localStorage.setItem(LEASE,JSON.stringify({tab:TAB,until:Date.now()+4*60*1000}));return true;}catch{return true;}
}
function release(){try{const l=JSON.parse(localStorage.getItem(LEASE)||'null');if(l&&l.tab===TAB)localStorage.removeItem(LEASE);}catch{}}
function record(kind,message){state.last={at:Date.now(),kind,message};emit();}
async function token(){return (await pulseFetch('/api/bootstrap')).csrf;}
async function run(){
 if(!state.enabled||running)return;
 state.nextAt=Date.now()+EVERY;emit();
 if(!inHours()){record('skip','Outside 08:00–18:00 Dubai · waiting');return;}
 if(!lease()){record('skip','Another open tab is running auto-allocate');return;}
 running=true;
 try{
  const fp=await pulseFetch('/api/fair-play');
  if(!fp.settings?.enabled){record('skip','Allocation is paused · skipped');return;}
  if((fp.requests||[]).some(r=>['queued','running'].includes(r.state))||fp.last_run?.state==='running'){record('skip','An allocation is already running · skipped');return;}
  if(fp.last_run?.requires_audit){stop('The last allocation needs an audit first (button on the Fair Play card).');return;}
  if(fp.execution_mode==='cloud-manual'&&!fp.connection_ready){stop('Connections are not ready (Zoho or roster). Fix them, then switch auto-allocate back on.');return;}
  const ops=await pulseFetch('/api/operations').catch(()=>({operations:[]}));
  if((ops.operations||[]).length){record('skip','Another cloud operation is running · skipped');return;}
  const result=await pulseFetch('/api/fair-play/request',{},await token());
  record('done',(result?.message||'Allocation finished')+(result?.warnings?.length?' · '+result.warnings.join(' · '):''));
  window.dispatchEvent(new Event('pulse:fair-play-changed'));
 }catch(e){
  const text=String(e?.message||e);
  if(/another cloud operation|already running|wait for its result/i.test(text))record('skip','Another cloud operation is running · skipped');
  else stop('Stopped after a failure: '+text);
 }finally{running=false;release();}
}
function stop(reason){state.enabled=false;state.nextAt=0;record('error',reason);}
function set(on){state.enabled=!!on;state.nextAt=on?Date.now()+1000:0;if(on)state.last={at:Date.now(),kind:'info',message:'Auto-allocate switched on · first run now'};emit();if(on)setTimeout(run,1000);}
// Background tabs throttle timers; a 30-second check keeps the 10-minute cadence.
setInterval(()=>{if(state.enabled&&!running&&Date.now()>=state.nextAt)run();},30000);
window.addEventListener('storage',e=>{if(e.key===KEY){state={...state,...read()};listeners.forEach(f=>f(state));}});
if(state.enabled&&(!state.nextAt||state.nextAt<Date.now()))state.nextAt=Date.now()+5000;
window.PulseAutoAllocate={get state(){return state;},set,subscribe(f){listeners.add(f);f(state);return()=>listeners.delete(f);},clock,EVERY,inHours,_run:run};
})();
