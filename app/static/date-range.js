/* Shared synced-date picker. Coverage describes evidence, never employee performance. */
(()=>{
 'use strict';
 let catalog=null,promise=null;const listeners=new Set();
 const iso=date=>date.toISOString().slice(0,10),date=day=>new Date(day+'T12:00:00Z');
 const label=day=>date(day).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'});
 function element(tag,text,cls){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node;}
 function setCatalog(value){if(!value||!Array.isArray(value.dates))return;catalog=value;for(const fn of listeners)fn(catalog);}
 async function load(force=false){if(force)promise=null;if(!promise)promise=pulseFetch('/api/coverage').then(value=>{setCatalog(value.coverage_catalog||value);return catalog;}).catch(()=>null);return promise;}
 function evidence(day,group='all'){
  if(!catalog)return {known:false,available:true,partial:false,label:'Coverage not verified'};
  const row=catalog.dates.find(row=>row.date===day),keys=group==='outbound'?['voice','aux','login_logout']:['voice','aux','login_logout','chat'];
  const found=keys.filter(key=>!!row?.[key]);
  return {known:true,available:found.length>0,partial:found.length>0&&found.length<keys.length,label:found.length?'Collected: '+found.map(key=>({voice:'calls',aux:'AUX',login_logout:'logins',chat:'chats'})[key]).join(', '):'No synced report data'};
 }
 function create(container,options){
  let from=options.from,to=options.to,month=(to||from||iso(new Date())).slice(0,7),anchor=null;
  const wrap=element('details',undefined,'synced-date-picker'),summary=element('summary'),panel=element('div',undefined,'synced-date-panel');
  const nav=element('div',undefined,'calendar-nav'),previous=element('button','‹'),title=element('strong'),next=element('button','›');previous.type=next.type='button';previous.setAttribute('aria-label','Previous month');next.setAttribute('aria-label','Next month');nav.append(previous,title,next);
  const hint=element('p',undefined,'note'),grid=element('div',undefined,'calendar-picker'),fields=element('div',undefined,'synced-date-fields'),fromLabel=element('label','From'),toLabel=element('label','Through'),start=element('input'),end=element('input'),apply=element('button','View period');start.type=end.type='date';start.required=end.required=true;apply.type='button';fromLabel.append(start);toLabel.append(end);fields.append(fromLabel,toLabel,apply);
  const status=element('p',undefined,'note');status.setAttribute('role','status');panel.append(nav,hint,grid,fields,status);wrap.append(summary,panel);container.replaceChildren(wrap);
  function move(n){const d=date(month+'-01');d.setUTCMonth(d.getUTCMonth()+n);month=iso(d).slice(0,7);draw();}
  function draw(){
   summary.textContent=(options.label||'Custom dates')+' · '+label(from)+' – '+label(to);start.value=from;end.value=to;title.textContent=date(month+'-01').toLocaleDateString('en-GB',{month:'long',year:'numeric',timeZone:'UTC'});
   hint.textContent=anchor?'Start: '+label(anchor)+'. Choose the end date.':'Choose a start and end date. Grey dates have no synced data; a dot marks partial coverage.';
   grid.replaceChildren();for(const name of ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'])grid.append(element('span',name,'weekday'));
   const d=date(month+'-01'),last=new Date(d);last.setUTCMonth(last.getUTCMonth()+1,0);const count=Math.ceil((d.getUTCDay()+last.getUTCDate())/7)*7;d.setUTCDate(d.getUTCDate()-d.getUTCDay());
   for(let i=0;i<count;i++,d.setUTCDate(d.getUTCDate()+1)){
    const day=iso(d),info=evidence(day,options.group),selected=anchor?day===anchor:day>=from&&day<=to,b=element('button',String(d.getUTCDate()),'calendar-day'+(day.slice(0,7)!==month?' muted':'')+(selected?' selected':'')+(info.partial?' partial':''));b.type='button';b.disabled=day>(options.today||iso(new Date()))||(info.known&&!info.available);b.title=day+' · '+info.label;b.setAttribute('aria-label',label(day)+' · '+info.label);b.setAttribute('aria-pressed',selected);
    b.onclick=()=>{if(anchor){[from,to]=[anchor,day].sort();anchor=null;draw();commit();}else{anchor=day;month=day.slice(0,7);draw();}};grid.append(b);
   }
   status.textContent=catalog?'Missing dates inside a range stay visible as gaps, not zero results.':'Checking synced dates…';
  }
  function commit(){
   const values=[start.value,end.value].sort();if(!values[0]||!values[1])return;
   if((date(values[1])-date(values[0]))/86400000>365){status.textContent='Choose up to 366 days.';return;}
   if(values[1]>(options.today||iso(new Date()))){status.textContent='Future dates do not have verified report data.';return;}
   if(values.some(day=>{const info=evidence(day,options.group);return info.known&&!info.available;})){status.textContent='Choose a start and end date with synced data. Gaps between them are allowed.';return;}
   [from,to]=values;anchor=null;draw();wrap.open=false;options.onApply(from,to);
  }
  previous.onclick=()=>move(-1);next.onclick=()=>move(1);apply.onclick=commit;wrap.addEventListener('keydown',event=>{if(event.key==='Escape'){wrap.open=false;summary.focus();}if(event.key==='Enter'&&[start,end].includes(event.target)){event.preventDefault();commit();}});
  const update=()=>draw();listeners.add(update);draw();load().then(value=>{if(!value){status.textContent='Synced-date coverage could not be checked. Refresh to verify; reports still show missing evidence.';}});
  return {setRange(a,b){from=a;to=b;if(!wrap.open)month=b.slice(0,7);draw();},destroy(){listeners.delete(update);wrap.remove();},open(){wrap.open=true;summary.focus();},root:wrap};
 }
 window.PulseDateRange={create,load,evidence,setCatalog,get catalog(){return catalog;}};
 window.addEventListener('pulse:source-updated',()=>load(true));
})();
