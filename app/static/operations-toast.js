// Live cloud operations toast (supervisors): shows anything running in the cloud, its progress,
// and a safe Stop for allocations and report syncs. Polls quietly; stops for agents.
(()=>{
if(window.PulseOps)return;
const LABELS={'/api/fair-play/request':'Fair Play allocation','/api/crm/refresh':'CRM refresh','/api/live':'Live queue refresh','/api/zoho/config':'Saving Zoho settings','/api/rosters':'Saving registry','/api/career/sync':'Career sync','/api/supervisor':'Saving schedule'};
const PROVIDERS={brightpattern:'BrightPattern',twixor:'Twixor',greythr:'GreytHR',frappe:'Frappe quality',zoho:'Zoho'};
const REPORTS={aux:'AUX',surveys:'Calls',login_logout:'Login / logout'};
const CANCELLABLE=op=>op.kind==='/api/fair-play/request'||(op.kind==='/api/connections'&&op.action==='collect');
let token='',timer=null,stopped=false,listeners=new Set(),last=[];
const style=document.createElement('style');
style.textContent=`.pulse-ops{position:fixed;right:16px;bottom:16px;z-index:9999;display:grid;gap:8px;width:min(360px,calc(100vw - 32px))}
.pulse-op{background:var(--pulse-surface,#fff);color:var(--pulse-text,#202727);border:1px solid var(--pulse-border,#d9e5e8);border-left:4px solid var(--pulse-action,#00758a);border-radius:12px;padding:10px 12px;box-shadow:0 8px 24px rgba(0,0,0,.14);font-size:13px}
.pulse-op header{display:flex;justify-content:space-between;gap:8px;align-items:baseline;padding:0;margin:0;border:0;background:none;position:static;min-height:0;box-shadow:none}.pulse-op strong{margin:0;line-height:1.35}.pulse-op strong{font-size:13px}.pulse-op small{color:var(--pulse-muted,#526a70)}
.pulse-op .bar{height:6px;border-radius:999px;background:var(--pulse-border,#d9e5e8);overflow:hidden;margin:7px 0 3px}.pulse-op .bar i{display:block;height:100%;background:var(--pulse-action,#00758a);transition:width .4s}
.pulse-op .bar.indeterminate i{width:35%;animation:pulse-op-slide 1.4s ease-in-out infinite}@keyframes pulse-op-slide{0%{margin-left:-35%}100%{margin-left:100%}}
.pulse-op .row{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px}.pulse-op button{font-size:12px;padding:4px 10px;border-radius:8px;cursor:pointer}
.pulse-op.cancelling{border-left-color:var(--pulse-warning,#805316)}@media (prefers-reduced-motion:reduce){.pulse-op .bar.indeterminate i{animation:none;width:100%;opacity:.5}}`;
document.head.append(style);
const box=document.createElement('div');box.className='pulse-ops';box.setAttribute('role','status');box.setAttribute('aria-live','polite');
const el=(t,txt,c)=>{const n=document.createElement(t);if(txt!==undefined)n.textContent=txt;if(c)n.className=c;return n;};
const mmss=s=>Math.floor(s/60)+':'+String(s%60).padStart(2,'0');
function title(op){
 if(op.kind==='/api/connections')return (PROVIDERS[op.provider]||'Connection')+' '+(op.action==='collect'?'sync':op.action||'')+(op.report?' · '+REPORTS[op.report]:'')+(op.date?' · '+op.date+(op.to&&op.to!==op.date?' → '+op.to:''):'');
 return LABELS[op.kind]||op.kind.replace('/api/','').replaceAll('/',' · ');
}
function render(ops){
 box.replaceChildren();
 for(const op of ops){
  const card=el('section',undefined,'pulse-op'+(op.cancelling?' cancelling':''));const head=el('header');head.append(el('strong',title(op)),el('small',mmss(op.elapsed)));card.append(head);
  const p=op.progress||{},known=Number.isFinite(p.total)&&p.total>0;
  const bar=el('div',undefined,'bar'+(known?'':' indeterminate'));const fill=el('i');if(known)fill.style.width=Math.min(100,Math.round(100*(p.done||0)/p.total))+'%';bar.append(fill);card.append(bar);
  const row=el('div',undefined,'row');row.append(el('small',op.cancelling?'Stopping after the current step…':(p.phase||'Working')+(known?' · '+(p.done||0)+' of '+p.total:'')));
  if(CANCELLABLE(op)&&!op.cancelling){
   const stop=el('button','Stop');stop.type='button';let armed=false;
   stop.onclick=async()=>{if(!armed){armed=true;stop.textContent='Confirm stop';setTimeout(()=>{armed=false;stop.textContent='Stop';},4000);return;}stop.disabled=true;
    try{if(!token)token=(await pulseFetch('/api/bootstrap')).csrf;await pulseFetch('/api/operations/cancel',{id:op.id},token);poll(true);}catch(e){stop.disabled=false;stop.textContent='Stop';row.querySelector('small').textContent=e.message;}};
   row.append(stop);
  }
  card.append(row);box.append(card);
 }
 if(ops.length&&!box.isConnected)document.body.append(box);if(!ops.length)box.remove();
}
async function poll(now){
 clearTimeout(timer);if(stopped)return;
 if(document.hidden&&!now){timer=setTimeout(poll,15000);return;}
 try{const r=await fetch('/api/operations',{cache:'no-store'});if(r.status===401||r.status===403){stopped=true;box.remove();return;}
  const d=await r.json();last=d.operations||[];render(last);listeners.forEach(f=>{try{f(last);}catch{}});}
 catch{}
 timer=setTimeout(poll,last.length?3000:15000);
}
window.PulseOps={poll:()=>poll(true),subscribe(fn){listeners.add(fn);poll(true);return()=>listeners.delete(fn);},title};
document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll(true);});
poll(true);
})();
