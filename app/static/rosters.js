let rosterData=null,rosterCsrf='';
const rosterForm=document.getElementById('roster-form'),rosterStatus=document.getElementById('roster-status');
const rosterField=name=>rosterForm.elements.namedItem(name);
function rosterNode(tag,value,cls){const e=document.createElement(tag);if(value!==undefined)e.textContent=value;if(cls)e.className=cls;return e;}
function clearRosterForm(){rosterForm.reset();rosterField('id').value='';rosterField('name').readOnly=false;rosterField('group').disabled=false;document.getElementById('zoho-id-field').hidden=rosterField('group').value!=='qualifiers';}
function renderRosters(){
 const list=document.getElementById('roster-list');list.replaceChildren();
 for(const [group,title]of [['qualifiers','Qualifiers'],['outbound','Outbound specialists']]){
  const section=rosterNode('section',undefined,'roster-group');section.append(rosterNode('h3',title));
  for(const r of rosterData.agents.filter(r=>r.group===group)){
   const row=rosterNode('div',undefined,'job roster-identity');row.append(rosterNode('strong',r.name),rosterNode('p',(r.active?'Active':'Disabled · history retained')+' · Zoho: '+(r.group==='qualifiers'?(r.zoho_user_id||'ID needed'):'Outbound · no Zoho owner')+' · Call logins: '+(r.calls.join(', ')||'Needs mapping')));
   const edit=rosterNode('button','Edit identity');edit.onclick=()=>{clearRosterForm();for(const k of ['id','name','group'])rosterField(k).value=r[k];rosterField('zoho_user_id').value=r.zoho_user_id||'';for(const k of ['calls','aux','chat','hr'])rosterField(k).value=r[k].join(k==='calls'?', ':'; ');rosterField('name').readOnly=true;rosterField('group').disabled=true;document.getElementById('zoho-id-field').hidden=r.group!=='qualifiers';rosterForm.scrollIntoView({block:'center'});(r.group==='qualifiers'?rosterField('zoho_user_id'):rosterField('calls')).focus({preventScroll:true});};
   const archive=rosterNode('button',r.active?'Archive agent':'Restore agent');archive.onclick=async()=>{archive.disabled=true;await rosterSave({id:r.id,action:r.active?'archive':'restore'});};row.append(edit,archive);section.append(row);
  }list.append(section);
 }
 if(rosterData.unmatched_sources?.length){const box=rosterNode('details');box.append(rosterNode('summary','Unmatched provider names · check mappings before awarding attendance'));for(const r of rosterData.unmatched_sources)box.append(rosterNode('p',r.date+' · '+r.channel+': '+r.names.join(', ')));list.append(box);}
}
async function rosterLoad(){rosterData=await pulseFetch('/api/rosters');renderRosters();rosterStatus.textContent=rosterData.note;}
async function rosterSave(body){try{const r=await pulseFetch('/api/rosters',{...body,revision:rosterData.revision},rosterCsrf);if(!r.saved)throw Error(r.error||'Roster save was not confirmed');try{localStorage.setItem('pulse-roster-revision',r.revision);}catch{}await rosterLoad();clearRosterForm();rosterStatus.textContent='Active roster updated across Pulse. Archived agents leave current Podium, Fair Play and live staffing immediately; historical records remain saved. Collect fresh reports only for changed source mappings.';if(typeof listAccounts==='function')await listAccounts();}catch(e){await rosterLoad().catch(()=>{});rosterStatus.textContent=e.message;}}
rosterForm.elements.group.onchange=()=>document.getElementById('zoho-id-field').hidden=rosterField('group').value!=='qualifiers';
rosterForm.onsubmit=async e=>{e.preventDefault();e.submitter.disabled=true;const body={};for(const k of ['id','name','group','zoho_user_id'])body[k]=rosterField(k).value;for(const k of ['calls','aux','chat','hr'])body[k]=rosterField(k).value.split(k==='calls'?',':';').map(v=>v.trim()).filter(Boolean);try{await rosterSave(body);}finally{e.submitter.disabled=false;}};
document.getElementById('roster-new').onclick=clearRosterForm;
document.getElementById('career-sync').onsubmit=async e=>{
 e.preventDefault();const button=e.submitter;button.disabled=true;
 try{
  const form=e.currentTarget,a=form.elements.namedItem('from').value,b=form.elements.namedItem('to').value,start=new Date(a+'T12:00:00Z'),end=new Date(b+'T12:00:00Z');
  if(!Number.isFinite(+start)||!Number.isFinite(+end)||end<start||(end-start)/86400000>365)throw Error('Choose an ordered period of up to 366 closed days');
  let count=0;for(let cursor=new Date(start);cursor<=end;){const finish=new Date(Math.min(+end,+cursor+30*86400000)),from=cursor.toISOString().slice(0,10),to=finish.toISOString().slice(0,10);rosterStatus.textContent='Reconciling career history '+from+' → '+to+'…';const r=await pulseFetch('/api/career/sync',{from,to},rosterCsrf);if(!r.saved)throw Error(r.error||'Career sync was not confirmed');count+=r.changed_awards||0;cursor=new Date(+finish+86400000);}
  rosterStatus.textContent='Career history reconciled · '+count+' daily awards updated. Repeat syncs do not duplicate XP.';
 }catch(error){rosterStatus.textContent=error.message;}finally{button.disabled=false;}
};
(async()=>{try{const b=await pulseFetch('/api/bootstrap');rosterCsrf=b.csrf;const yesterday=new Date(b.today+'T12:00:00Z');yesterday.setUTCDate(yesterday.getUTCDate()-1);const end=yesterday.toISOString().slice(0,10),form=document.getElementById('career-sync');form.elements.namedItem('from').value=end.slice(0,8)+'01';form.elements.namedItem('to').value=end;form.elements.namedItem('to').max=end;await rosterLoad();}catch(e){rosterStatus.textContent=e.message;}})();
