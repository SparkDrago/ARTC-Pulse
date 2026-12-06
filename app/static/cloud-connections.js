window.PulseConnections={started:false,start(){if(this.started)return;this.started=true;
let cloudLastError='',cloudToken='',cloudState=null,cloudBusy=false,cloudRangeBusy=false,cloudStop=false,cloudToday='',cloudProgressKey='',cloudResume=null;
this.collectionTasks=collectionTasks;
const cloudEl=id=>document.getElementById(id),providers={brightpattern:['BrightPattern','Calls, AUX and logins · both teams','Username'],twixor:['Twixor','Closed and missed chat reports','Email'],greythr:['GreytHR','Shifts and leave · both teams','Username'],frappe:['Frappe quality','Call quality audits for ARTC · once per month','Email']},reportLabels={aux:'AUX & call attribution',surveys:'Call details',login_logout:'Login / logout'};
const dayString=date=>date.toISOString().slice(0,10),atNoon=day=>new Date(day+'T12:00:00Z');
function node(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
function message(text,tone='info'){cloudEl('cloud-message').textContent=text;cloudEl('cloud-message').dataset.tone=tone;}
function collectionTasks(from,to,selected){
 const start=atNoon(from),end=atNoon(to);if(!Number.isFinite(+start)||!Number.isFinite(+end)||dayString(start)!==from||dayString(end)!==to||end<start||end-start>365*86400000)throw Error('Choose an ordered range of up to 366 days.');
 const tasks=[],days=[],months=new Set();for(let day=start;day<=end;day=new Date(+day+86400000)){const date=dayString(day);days.push(date);if(!months.has(date.slice(0,7))){if(selected.includes('greythr'))tasks.push({provider:'greythr',date});if(selected.includes('frappe'))tasks.push({provider:'frappe',date});months.add(date.slice(0,7));}}
 if(selected.includes('brightpattern'))for(let i=0;i<days.length;i+=31)for(const report of ['aux','surveys','login_logout'])tasks.push({provider:'brightpattern',date:days[i],to:days[Math.min(i+30,days.length-1)],report});
 if(selected.includes('twixor'))for(let i=0;i<days.length;i+=31)tasks.push({provider:'twixor',date:days[i],to:days[Math.min(i+30,days.length-1)]});return tasks;
}
function selection(){const form=cloudEl('collect-form');return {from:cloudEl('from').value,to:cloudEl('to').value,selected:Object.keys(providers).filter(p=>form.elements[p]?.checked)};}
function signature(value){return JSON.stringify([value.from,value.to,value.selected]);}
function remember(){try{if(cloudResume)sessionStorage.setItem(cloudProgressKey,JSON.stringify(cloudResume));else sessionStorage.removeItem(cloudProgressKey);}catch{}}
function syncButtons(){
 document.querySelectorAll('[data-operation],#collect-reset,.date-presets button').forEach(b=>b.disabled=cloudBusy||cloudRangeBusy);
 cloudEl('collect-stop').hidden=!cloudRangeBusy;cloudEl('collect-stop').disabled=cloudStop;cloudEl('collect-reset').hidden=!cloudResume;cloudEl('collect-submit').textContent=cloudRangeBusy?'Syncing…':cloudResume?'Continue sync':'Start sync';
 cloudEl('collect-form').setAttribute('aria-busy',String(cloudRangeBusy));for(const input of cloudEl('collect-form').querySelectorAll('input'))input.disabled=cloudRangeBusy;cloudEl('connect-zoho').setAttribute('aria-disabled',String(cloudBusy||cloudRangeBusy));
}
function progress(index,total,title,text){cloudEl('collection-status').hidden=false;cloudEl('collect-stage').textContent=title;cloudEl('collect-count').textContent=index+' / '+total;cloudEl('collect-meter').max=Math.max(1,total);cloudEl('collect-meter').value=index;cloudEl('collect-progress').textContent=text;}
function clearProgress(){cloudResume=null;remember();cloudEl('collection-status').hidden=true;syncButtons();}
cloudEl('cloud-origin').value=location.origin;cloudEl('zoho-redirect').value=location.origin+'/api/zoho/callback';
for(const [provider,[title,description,userLabel]]of Object.entries(providers)){
 const card=node('section',undefined,'provider-row');card.id=provider;const top=node('div',undefined,'provider-heading'),heading=node('div');heading.append(node('h3',title),node('p',description));const badge=node('span','Checking…','badge');badge.id=provider+'-state';top.append(heading,badge);card.append(top);const status=node('p',undefined,'provider-status');status.id=provider+'-message';card.append(status);const freshness=node('p',undefined,'provider-freshness');freshness.id=provider+'-freshness';card.append(freshness);
 const tools=node('div',undefined,'provider-tools'),checkButton=node('button','Check connection');checkButton.type='button';checkButton.dataset.provider=provider;checkButton.dataset.action='check';checkButton.dataset.operation='';tools.append(checkButton);card.append(tools);
 const details=node('details');details.id=provider+'-credentials';details.append(node('summary','Connect / update credentials'));const form=node('form');form.id=provider+'-form';
 for(const [name,label,type]of [['username',userLabel,['twixor','frappe'].includes(provider)?'email':'text'],['password','Password','password'],['otp','Verification code','text'],['captcha','CAPTCHA characters','text']]){
  const l=node('label',label),input=node('input');input.name=name;input.type=type;input.autocomplete=name==='password'?'current-password':name==='otp'?'one-time-code':name==='username'?'username':'off';l.append(input);if(['otp','captcha'].includes(name)){l.hidden=true;l.dataset.challenge=name;}form.append(l);
 }
 const image=node('img');image.id=provider+'-captcha';image.alt='Provider verification image';image.hidden=true;form.append(image);const replace=node('label',' End my existing Twixor session');replace.hidden=true;replace.dataset.challenge='replace_session';const check=node('input');check.type='checkbox';check.name='replace_session';replace.prepend(check);form.append(replace);const submit=node('button','Save & connect');submit.className='primary';submit.dataset.operation='';form.append(submit);details.append(form,node('p','Passwords are encrypted and never filled back into this form.','note'));card.append(details);
 const disconnect=node('details',undefined,'disconnect-section');disconnect.append(node('summary','Remove saved credentials'));const forget=node('button','Remove '+title+' credentials');forget.type='button';forget.dataset.provider=provider;forget.dataset.action='forget';forget.dataset.operation='';disconnect.append(node('p','Saved reports and review history are kept.'),forget);card.append(disconnect);cloudEl('source-cards').append(card);
 form.onsubmit=async event=>{event.preventDefault();const body={provider,action:'login'};for(const [name,value]of new FormData(form))body[name]=value;body.replace_session=check.checked;const result=await cloudAction(body);form.elements.password.value='';form.elements.otp.value='';if(result){details.open=false;window.dispatchEvent(new Event('pulse:source-updated'));}};
 if(provider==='greythr'){
  const area=node('details');area.id='roster-upload';area.append(node('summary','Use a fresh GreytHR roster export'));
  const instructions=node('p','If direct roster access fails, open GreytHR → Shift Roster, choose the current month and download its Excel export. Upload it here after checking today’s leave/off changes. All active qualifiers and every date must be present. Only projected schedules are saved; the original workbook is discarded.','note'),upload=node('form'),fileLabel=node('label','GreytHR Shift Roster Summary · .xls or .xlsx'),file=node('input');file.type='file';file.accept='.xls,.xlsx';file.required=true;file.setAttribute('aria-label','GreytHR roster export');fileLabel.append(file);
  const attestation=node('label',' I downloaded and reviewed this roster today. Use it for manual Fair Play for up to two hours.'),verified=node('input');verified.type='checkbox';verified.required=true;verified.setAttribute('aria-label','Confirm fresh roster export for Fair Play');attestation.prepend(verified);
  const importButton=node('button','Validate & use roster export','primary');importButton.dataset.operation='';const status=node('p',undefined,'note');status.id='roster-upload-status';status.setAttribute('role','status');upload.append(fileLabel,attestation,importButton,status);area.append(instructions,upload);card.append(area);
  upload.onsubmit=async event=>{event.preventDefault();const selected=file.files?.[0];if(!selected||selected.size>1000000){message('Choose the original GreytHR Excel export under 1 MB.','error');return;}if(!verified.checked)return;const reader=new FileReader();try{const encoded=await new Promise((resolve,reject)=>{reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('Could not read the selected export. Select it again.'));reader.readAsDataURL(selected);});const result=await cloudAction({provider:'greythr',action:'import_roster',date:cloudToday,verified_today:true,file_base64:encoded});if(result){file.value='';verified.checked=false;status.textContent=result.message;window.dispatchEvent(new Event('pulse:source-updated'));}}catch(e){message(e.message,'error');}};
 }
}
function renderJobs(jobs){
 const holder=cloudEl('cloud-jobs');holder.replaceChildren();if(!jobs.length){holder.append(node('p','No cloud actions yet. Start a sync above.','note'));return;}
 for(const j of jobs.slice(0,12)){const row=node('div',undefined,'job'),head=node('div',undefined,'job-head');const title=j.provider?(providers[j.provider]?.[0]||'Zoho')+' · '+({collect:'Sync',check:'Connection check',login:'Connect',configure:'App setup',forget:'Disconnect',import_roster:'Verified roster export'}[j.action]||j.action)+(j.date?' · '+j.date:'')+(j.to&&j.to!==j.date?' → '+j.to:'')+(j.report?' · '+reportLabels[j.report]:''):j.kind.replace('/api/','').replaceAll('/',' · ');head.append(node('strong',title),node('small',j.needs_review?'Unconfirmed · review required':j.outcome==='pending'?'Report preparing':j.outcome==='partial'?'Partially saved':j.state==='done'?'Completed':j.state));row.append(head);if(j.message)row.append(node('p',j.message));row.append(node('p',new Date(j.created*1000).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai'));holder.append(row);}
}
async function refreshCloud(){
 const initial=!cloudState;cloudState=await pulseFetch('/api/connections');
 for(const [p,s]of Object.entries(cloudState.sources)){
  const ready=s.state==='connected';cloudEl(p+'-state').textContent=ready?'Connected':s.state==='needs_sign_in'?'Verification needed':s.saved?'Needs attention':'Not connected';cloudEl(p+'-state').className='badge '+(ready?'connected':s.saved?'attention':'');cloudEl(p+'-message').textContent=s.message||'Connect your provider account to collect reports.';cloudEl(p+'-message').dataset.tone=s.state==='unavailable'?'error':'info';const r=s.reports||{};cloudEl(p+'-freshness').textContent=p==='frappe'?(r.last_saved_at?'Audits last saved '+new Date(typeof r.last_saved_at==='number'?r.last_saved_at*1000:r.last_saved_at).toLocaleString('en-GB',{timeZone:'Asia/Dubai'}):'No audits saved yet.'):r.latest_complete?'Latest complete '+(p==='greythr'?'month: ':'day: ')+r.latest_complete:'No complete '+(p==='greythr'?'roster month':'report day')+' saved yet.';cloudEl(p+'-ready').textContent=ready?'Ready':s.saved?'Check needed':'Connect first';cloudEl(p+'-ready').dataset.ready=String(ready);
  const form=cloudEl(p+'-form');for(const l of form.querySelectorAll('[data-challenge]'))l.hidden=l.dataset.challenge!==s.verification?.challenge;const image=cloudEl(p+'-captcha');image.hidden=!s.verification?.captcha;if(s.verification?.captcha)image.src='data:image/jpeg;base64,'+s.verification.captcha;const missingRosterCookie=p==='greythr'&&/roster verification cookie/.test(s.message||'');if(missingRosterCookie){cloudEl(p+'-message').textContent='Direct roster sync is unavailable because GreytHR did not issue a verification cookie. Use the fresh-export option below.';if(initial){cloudEl(p+'-credentials').open=false;cloudEl('roster-upload').open=true;}}else if(s.verification?.challenge)cloudEl(p+'-credentials').open=true;else if(initial)cloudEl(p+'-credentials').open=!s.saved;
  if(p==='greythr'&&cloudState.roster_import?.selected&&cloudState.roster_import?.ready){cloudEl(p+'-state').textContent='Export ready';cloudEl(p+'-state').className='badge connected';cloudEl(p+'-message').textContent='Today’s verified export is ready for manual Fair Play.'+(ready?'':' Direct roster sync is still unavailable.');}
 }
 cloudEl('recovery-message').hidden=!cloudState.cloud_warning;cloudEl('recovery-message').textContent=cloudState.cloud_warning||'';const z=cloudState.zoho;cloudEl('zoho-state').textContent=z.connected?'Connected':z.configured?'Consent needed':'Not connected';cloudEl('zoho-state').className='badge '+(z.connected?'connected':'attention');cloudEl('connect-zoho').hidden=!z.configured;cloudEl('connect-zoho').textContent=z.connected?'Reconnect Zoho CRM':'Connect Zoho CRM';cloudEl('zoho-message').textContent=z.connected?'Zoho authorization is saved. Sync CRM reports to check current access.':z.configured?'Your app is saved. Select Connect Zoho CRM to finish authorization.':'Save your Zoho app credentials, then connect your CRM organization.';
 const imported=cloudState.roster_import;if(imported&&cloudEl('roster-upload-status'))cloudEl('roster-upload-status').textContent=imported.selected?(imported.ready?'Verified export selected for Fair Play · expires two hours after upload.':'Export mode selected · upload a fresh verified roster before distributing.'):'Direct GreytHR selected. Uploading a validated export switches Fair Play to export mode.';
 if(initial){cloudEl('zoho-config').open=!z.configured;cloudEl('zoho-form').elements.region.value=z.region||'US';}document.querySelectorAll('button[data-provider="zoho"][data-action="check"],button[data-provider="zoho"][data-action="refresh"]').forEach(b=>b.hidden=!z.connected);renderJobs(cloudState.jobs||[]);
}
async function cloudAction(body,{refresh=true}={}){
 if(cloudBusy)return null;cloudBusy=true;syncButtons();message(body.action==='import_roster'?'Validating the roster export in the cloud…':(body.action==='collect'?'Syncing ':'Connecting to ')+(providers[body.provider]?.[0]||'Zoho')+' in the cloud…');
 try{const result=await pulseFetch('/api/connections',body,cloudToken);message([result.message,...(result.warnings||[])].filter(Boolean).join(' · ')||'Connection updated.',result.state==='blocked'?'error':result.state==='partial'||result.state==='ready_with_skips'||result.warnings?.length?'info':'success');if(body.provider==='zoho'&&Array.isArray(result.recipients))renderRecipients(result);if(refresh)await refreshCloud();return result;}
 catch(e){cloudLastError=e.message||'';message(e.message,'error');if(refresh)try{await refreshCloud();}catch{}return null;}finally{cloudBusy=false;syncButtons();}
}
document.querySelectorAll('button[data-action]').forEach(b=>b.onclick=()=>cloudAction({provider:b.dataset.provider,action:b.dataset.action}));
function renderRecipients(result){
 // Live Zoho status per Fair Play recipient; names only, never Zoho IDs.
 let box=document.getElementById('zoho-recipients');
 if(!box){const anchor=document.querySelector('button[data-provider="zoho"][data-action="refresh"]')?.parentElement;if(!anchor)return;box=node('div',undefined,'recipient-readiness');box.id='zoho-recipients';box.setAttribute('aria-live','polite');anchor.after(box);}
 box.replaceChildren();box.hidden=false;
 const ready=result.recipients.filter(r=>r.ready).length,total=result.recipients.length;
 const head=node('div',undefined,'recipient-head');head.append(node('strong','Fair Play recipients'),node('span',ready+' of '+total+' active in Zoho','recipient-count'));box.append(head);
 const list=node('ul',undefined,'recipient-list');
 for(const r of result.recipients){const item=node('li',undefined,r.ready?'ready':'skipped');item.append(node('span',r.name),node('small',r.ready?'Active':(result.state==='blocked'?'Blocks allocation · ':'Skipped · ')+'Zoho '+r.zoho_status));list.append(item);}
 box.append(list);
 if(result.recipients.some(r=>!r.ready)){const fix=node('a','Archive or opt out in Accounts →','button');fix.href='/accounts#reporting-rosters';box.append(fix);}
}
cloudEl('reload-connections').onclick=async()=>{try{await refreshCloud();message('Connection status refreshed.');}catch(e){message(e.message,'error');}};
cloudEl('connect-zoho').onclick=e=>{if(cloudBusy||cloudRangeBusy)e.preventDefault();};
cloudEl('zoho-form').onsubmit=async event=>{event.preventDefault();const form=event.target;await cloudAction({provider:'zoho',action:'configure',...Object.fromEntries(new FormData(form))});form.elements.client_secret.value='';};
cloudEl('collect-stop').onclick=()=>{cloudStop=true;cloudEl('collect-stop').disabled=true;cloudEl('collect-progress').textContent='Pausing after the current report finishes. Its result will be saved.';};cloudEl('collect-reset').onclick=clearProgress;
for(const input of cloudEl('collect-form').querySelectorAll('input'))input.addEventListener('change',clearProgress);
document.querySelectorAll('[data-preset]').forEach(button=>button.onclick=()=>{const yesterday=atNoon(cloudToday);yesterday.setUTCDate(yesterday.getUTCDate()-1);const end=button.dataset.preset==='today'?cloudToday:dayString(yesterday);cloudEl('to').value=end;cloudEl('from').value=button.dataset.preset==='month'?end.slice(0,8)+'01':end;clearProgress();});
cloudEl('collect-form').onsubmit=async event=>{
 event.preventDefault();if(cloudBusy||cloudRangeBusy)return;let tasks,chosen;
 try{chosen=selection();tasks=collectionTasks(chosen.from,chosen.to,chosen.selected);if(!tasks.length)throw Error('Select at least one report source.');if(!cloudState)throw Error('Refresh connection status before syncing.');const missing=chosen.selected.filter(p=>!cloudState.sources[p].saved);if(missing.length)throw Error('Connect '+missing.map(p=>providers[p][0]).join(', ')+' or uncheck it before syncing.');}catch(e){message(e.message,'error');return;}
 const key=signature(chosen);if(!cloudResume||cloudResume.signature!==key)cloudResume={signature:key,index:0,selection:chosen,done:[],errors:{}};cloudResume.done||=[];cloudResume.errors||={};cloudRangeBusy=true;cloudStop=false;syncButtons();remember();let index=cloudResume.index;
 try{
  for(;index<tasks.length;){
   if(cloudResume.done.includes(index)){index++;continue;}
   const task=tasks[index],label=providers[task.provider][0]+' · '+task.date+(task.to&&task.to!==task.date?' → '+task.to:'')+(task.report?' · '+reportLabels[task.report]:'');progress(cloudResume.done.length,tasks.length,label,'Collecting in the cloud. Your completed reports are saved.');let result=null;
   // One click: keep checking BrightPattern's saved job until the report is ready (up to ~15 min),
   // retry temporary failures, and move on past a failed report instead of stopping the whole sync.
   const started=Date.now();let retries=0,checks=0;
   while(true){
    cloudLastError='';result=await cloudAction({...task,action:'collect'},{refresh:false});
    if(cloudStop||/cancelled|stopped by a supervisor/i.test(cloudLastError))break;
    if(result?.state==='pending'&&Date.now()-started<15*60*1000){checks++;progress(cloudResume.done.length,tasks.length,label,'BrightPattern is still preparing this report. Checking the same saved job automatically (check '+checks+', '+Math.round((Date.now()-started)/60000)+' min).');await new Promise(r=>setTimeout(r,5000));continue;}
    if(!result&&retries<2&&/another cloud operation|did not return|not confirmed|could not securely|timed out|HTTP 5\d\d|storage|try again|retry/i.test(cloudLastError)){retries++;progress(cloudResume.done.length,tasks.length,label,'Temporary problem: '+cloudLastError+' Retrying automatically ('+retries+' / 2)…');await new Promise(r=>setTimeout(r,8000*retries));continue;}
    break;
   }
   if(cloudStop||/cancelled|stopped by a supervisor/i.test(cloudLastError)){cloudResume.index=index;remember();progress(cloudResume.done.length,tasks.length,'Sync stopped','Completed reports are saved. Start sync again to continue from here.');return;}
   if(result?.state==='partial'||!result||result.state==='pending'){cloudResume.errors[index]=label+': '+(result?.message||cloudLastError||'Not completed');index++;cloudResume.index=index;remember();continue;}
   cloudResume.done.push(index);delete cloudResume.errors[index];index++;cloudResume.index=index;remember();progress(cloudResume.done.length,tasks.length,'Report saved',label);if(cloudStop&&index<tasks.length){progress(cloudResume.done.length,tasks.length,'Sync paused','Progress saved. Continue sync when you are ready.');return;}
  }
  const failed=Object.keys(cloudResume.errors);if(failed.length){cloudResume.index=Math.min(...failed.map(Number));remember();progress(cloudResume.done.length,tasks.length,'Some reports need attention',Object.values(cloudResume.errors).join(' · '));message('Other reports were saved. Continue sync retries only the unfinished reports.','info');return;}
  cloudResume=null;remember();window.dispatchEvent(new Event('pulse:source-updated'));progress(tasks.length,tasks.length,'Sync complete','Reports saved. Open the dashboard or outbound team to view the refreshed evidence.');message('Sync complete. Calls and rosters are available to both teams.','success');
 }finally{cloudRangeBusy=false;cloudStop=false;syncButtons();try{await refreshCloud();}catch(e){message('Sync result saved. Status could not refresh: '+e.message,'error');}}
};
(async()=>{
 try{const b=await pulseFetch('/api/bootstrap');cloudToken=b.csrf;cloudToday=b.today;cloudProgressKey='pulse-collection-v4:'+b.user?.username;const day=atNoon(b.today);day.setUTCDate(day.getUTCDate()-1);cloudEl('from').value=cloudEl('to').value=dayString(day);const query=new URLSearchParams(location.search);
  for(const key of ['from','to']){const value=query.get(key);if(value&&/^\d{4}-\d{2}-\d{2}$/.test(value)&&Number.isFinite(+atNoon(value)))cloudEl(key).value=value;}
  if(query.has('sources'))for(const p of Object.keys(providers))if(cloudEl('collect-form').elements[p])cloudEl('collect-form').elements[p].checked=query.get('sources').split(',').includes(p);
  try{const saved=JSON.parse(sessionStorage.getItem(cloudProgressKey));if(saved?.selection&&!['from','to','sources'].some(k=>query.has(k))){collectionTasks(saved.selection.from,saved.selection.to,saved.selection.selected);cloudEl('from').value=saved.selection.from;cloudEl('to').value=saved.selection.to;for(const p of Object.keys(providers))cloudEl('collect-form').elements[p].checked=saved.selection.selected.includes(p);}const chosen=selection(),tasks=collectionTasks(chosen.from,chosen.to,chosen.selected);if(saved?.signature===signature(chosen)&&Number.isInteger(saved.index)&&saved.index>=0&&saved.index<tasks.length){cloudResume=saved;progress(saved.index,tasks.length,'Saved sync to continue','Continue from the unfinished report. Completed reports will not restart.');}}catch{}
  await refreshCloud();syncButtons();message(query.get('zoho')==='review'?'Zoho authorization needs review. Check the app region and redirect URI, then reconnect.':'Ready to sync. Choose your dates and report sources.');
 }catch(e){message(e.message,'error');}
})();

}};if(location.pathname==='/connections'||location.pathname==='/hosting')PulseConnections.start();
