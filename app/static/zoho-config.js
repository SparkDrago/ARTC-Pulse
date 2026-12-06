// Lead filter builder: supervisors define the Pending and Overdue conditions themselves.
// Every condition is validated against the live Zoho schema on the server before use.
(()=>{
const z=document.getElementById('zoho-config-editor'),zStatus=document.getElementById('zoho-config-status');
if(!z)return;
let zohoToken='',zohoData=null,zohoSchema=null,draft=null,dirty=false;
const SECTIONS=[['pending','Pending leads','Counted as pending when every condition matches.'],['overdue','Overdue leads','Counted as overdue when every condition matches. A lead that matches both lists counts as pending.']];
const NUMERIC=['integer','long','double','currency','percent','decimal'];
const OPS={equals:'is',not_equals:'is not',in:'is one of',not_in:'is not one of',is_empty:'is empty',is_not_empty:'is not empty',greater_than:'is after / greater than',greater_or_equal:'is on or after / at least',less_than:'is before / less than',less_or_equal:'is on or before / at most',contains:'contains',not_contains:'does not contain'};
function zNode(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function zLabel(text,control){const l=zNode('label',undefined,'zoho-config-field');l.append(zNode('span',text),control);return l;}
function zSelect(rows,selected,aria){const s=document.createElement('select');if(aria)s.setAttribute('aria-label',aria);for(const row of rows){const o=zNode('option',row.label);o.value=row.value;o.selected=row.value===selected;s.append(o);}return s;}
const zType=field=>String(field?.type||'text').toLowerCase();
const fieldOf=name=>zohoSchema?.fields.find(f=>f.api_name===name);
function operators(field){
 const t=zType(field),base=['equals','not_equals','in','not_in','is_empty','is_not_empty'];
 if(field?.api_name==='Owner'||field?.lookup_module||['picklist','ownerlookup','lookup','boolean'].includes(t))return base;
 if(['date','datetime',...NUMERIC].includes(t))return [...base,'greater_than','greater_or_equal','less_than','less_or_equal'];
 return [...base,'contains','not_contains'];
}
const summary=row=>{const f=fieldOf(row.field),name=f?f.label:row.field,op=OPS[row.operator]||row.operator;if(['is_empty','is_not_empty'].includes(row.operator))return name+' '+op;const v=Array.isArray(row.value)?row.value.join(', '):row.value;return name+' '+op+' '+(v??'');};
function valueInput(row){
 const field=fieldOf(row.field),kind=zType(field),multi=['in','not_in'].includes(row.operator);
 const users=zohoSchema?.users||[],isUser=field?.api_name==='Owner'||String(field?.lookup_module||'').toLowerCase()==='users';
 const options=isUser?users.map(u=>({value:u.id,label:u.name+(u.status&&u.status!=='active'?' · '+u.status:'')})):(field?.values||[]).map(v=>({value:v,label:v}));
 if(multi&&options.length){
  // Checkbox list for picklists and users: no typing errors, values come from Zoho.
  const chosen=new Set(Array.isArray(row.value)?row.value.map(String):[]);const box=zNode('div',undefined,'zoho-multi');box.setAttribute('role','group');box.setAttribute('aria-label','Values');
  const filter=document.createElement('input');filter.type='search';filter.placeholder='Filter values';filter.className='zoho-multi-search';box.append(filter);
  const list=zNode('div',undefined,'zoho-multi-list');
  for(const o of options){const l=zNode('label',undefined,'zoho-chip'),c=document.createElement('input');c.type='checkbox';c.checked=chosen.has(String(o.value));c.onchange=()=>{c.checked?chosen.add(String(o.value)):chosen.delete(String(o.value));row.value=options.map(x=>String(x.value)).filter(v=>chosen.has(v));dirty=true;};l.append(c,zNode('span',o.label));l.dataset.search=o.label.toLowerCase();list.append(l);}
  for(const v of chosen)if(!options.some(o=>String(o.value)===v)){const l=zNode('label',undefined,'zoho-chip stale'),c=document.createElement('input');c.type='checkbox';c.checked=true;c.onchange=()=>{c.checked?chosen.add(v):chosen.delete(v);row.value=[...chosen];dirty=true;};l.title='Not in the current Zoho picklist';l.append(c,zNode('span',v+' (not in Zoho list)'));list.append(l);}
  filter.oninput=()=>{const q=filter.value.toLowerCase();for(const l of list.children)l.hidden=!!q&&!String(l.dataset.search||l.textContent.toLowerCase()).includes(q);};
  box.append(list);return box;
 }
 let input;
 if(multi){input=document.createElement('textarea');input.rows=2;input.placeholder='One value per line';input.value=Array.isArray(row.value)?row.value.join('\n'):(row.value||'');input.oninput=()=>{row.value=input.value.split(/\n|,/).map(v=>v.trim()).filter(Boolean);dirty=true;};return input;}
 if(options.length){input=zSelect([{value:'',label:'Choose a value'},...options],String(row.value??''),'Value');}
 else{input=document.createElement('input');input.type=['date','datetime'].includes(kind)?'date':(NUMERIC.includes(kind)?'number':'text');if(input.type==='number')input.step='any';input.value=row.value??'';}
 input.oninput=input.onchange=()=>{row.value=input.value;dirty=true;};input.setAttribute('aria-label','Value');return input;
}
function conditionList(kind,title,help){
 const group=zNode('fieldset',undefined,'zoho-filter-group');group.append(zNode('legend',title),zNode('p',help,'note'));
 const list=zNode('ol',undefined,'zoho-condition-list'),rows=draft.sections[kind];
 const fields=(zohoSchema?.fields||[]).map(f=>({value:f.api_name,label:f.label+(f.label!==f.api_name?' · '+f.api_name:'')})).sort((a,b)=>a.label.localeCompare(b.label));
 const draw=()=>{
  list.replaceChildren();
  rows.forEach((row,index)=>{
   const line=zNode('li',undefined,'zoho-condition-row');const field=fieldOf(row.field);
   const fieldSelect=zSelect(field?fields:[{value:row.field,label:row.field+' (not in Zoho)'},...fields],row.field,'Field');
   const ops=operators(field),opSelect=zSelect(ops.map(o=>({value:o,label:OPS[o]})),ops.includes(row.operator)?row.operator:ops[0],'Condition');row.operator=opSelect.value;
   fieldSelect.onchange=()=>{row.field=fieldSelect.value;const next=operators(fieldOf(row.field));if(!next.includes(row.operator))row.operator=next[0];row.value=['in','not_in'].includes(row.operator)?[]:'';dirty=true;draw();};
   opSelect.onchange=()=>{const wasMulti=['in','not_in'].includes(row.operator);row.operator=opSelect.value;const isMulti=['in','not_in'].includes(row.operator);if(wasMulti!==isMulti)row.value=isMulti?(row.value?[String(row.value)]:[]):(Array.isArray(row.value)?row.value[0]||'':row.value);dirty=true;draw();};
   const remove=zNode('button','Remove','zoho-remove');remove.type='button';remove.setAttribute('aria-label','Remove condition '+(index+1));remove.onclick=()=>{rows.splice(index,1);dirty=true;draw();};
   line.append(zLabel('Field',fieldSelect),zLabel('Condition',opSelect));
   if(!['is_empty','is_not_empty'].includes(row.operator))line.append(zLabel('Value',valueInput(row)));
   line.append(remove);list.append(line);
  });
  if(!rows.length)list.append(zNode('li','Add at least one condition.','note'));
 };
 draw();
 const add=zNode('button','+ Add condition');add.type='button';add.onclick=()=>{rows.push({field:fields[0]?.value||'',operator:'equals',value:''});dirty=true;draw();};
 group.append(list,add);return group;
}
function renderSummary(){
 const box=zNode('div',undefined,'zoho-summary');const s=zohoData?.settings?.summary||{};
 for(const [kind,title] of SECTIONS){const p=zNode('p');p.append(zNode('strong',title.replace(' leads','')+': '),document.createTextNode(s[kind]||'Not set'));box.append(p);}
 return box;
}
function render(){
 z.replaceChildren();if(!zohoData)return;
 const settings=zohoData.settings||{};
 if(!zohoSchema){
  z.append(renderSummary());
  const load=zNode('button','Edit lead filters','primary');load.type='button';
  load.onclick=async()=>{load.disabled=true;zStatus.textContent='Loading the current Zoho Lead fields and users…';try{zohoSchema=await pulseFetch('/api/zoho/schema');draft=JSON.parse(JSON.stringify(settings.filters));dirty=false;render();zStatus.textContent='Zoho fields loaded · '+zohoSchema.fields.length+' fields. Changes apply from the next CRM refresh and Fair Play run.';}catch(e){zStatus.textContent=e.message;load.disabled=false;}};
  z.append(load);
 }else{
  for(const [kind,title,help] of SECTIONS)z.append(conditionList(kind,title,help));
  const actions=zNode('div',undefined,'zoho-actions');
  const save=zNode('button','Save lead filters','primary');save.type='button';
  const reset=zNode('button','Discard changes');reset.type='button';reset.onclick=()=>{draft=JSON.parse(JSON.stringify(settings.filters));dirty=false;render();zStatus.textContent='Changes discarded.';};
  save.onclick=async()=>{save.disabled=true;zStatus.textContent='Validating against the live Zoho schema…';try{const result=await pulseFetch('/api/zoho/config',{filters:draft},zohoToken);dirty=false;await load();zStatus.textContent=result.message;}catch(e){zStatus.textContent=e.message;save.disabled=false;}};
  actions.append(save,reset);z.append(actions);
 }
 // Citroën specialist routing stays with the lead rules it changes.
 const specialist=String(settings.citroen_specialist||'Citroën specialist').split(' ')[0];
 const routing=zNode('label',undefined,'zoho-routing-switch'),routeCheck=document.createElement('input');routeCheck.type='checkbox';routeCheck.checked=!!settings.jaffar_include_suzuki;
 const routeCopy=zNode('span');const strong=zNode('strong');const setLabel=()=>strong.textContent=specialist+' · Citroën '+(routeCheck.checked?'+ balanced Suzuki leads':'only');setLabel();
 routeCopy.append(strong,zNode('small','When on, '+specialist+' also joins Suzuki balancing; Citroën cover still follows availability. Saves immediately.'));
 routeCheck.onchange=async()=>{setLabel();routeCheck.disabled=true;try{const r=await pulseFetch('/api/zoho/config',{jaffar_include_suzuki:routeCheck.checked},zohoToken);zohoData.settings={...zohoData.settings,...r.settings};zStatus.textContent=r.message;window.dispatchEvent(new Event('pulse:fair-play-changed'));}catch(e){routeCheck.checked=!routeCheck.checked;setLabel();zStatus.textContent=e.message;}finally{routeCheck.disabled=false;}};
 routing.append(routeCheck,routeCopy);z.append(routing);
}
async function load(){
 try{zohoToken=(await pulseFetch('/api/bootstrap')).csrf;zohoData=await pulseFetch('/api/zoho/config');if(!dirty)draft=zohoSchema?JSON.parse(JSON.stringify(zohoData.settings.filters)):null;render();}
 catch(e){z.replaceChildren(zNode('p','Lead filters are unavailable. Check the Zoho connection in Connections. '+e.message,'error'));}
}
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
// Load only when a supervisor opens the filters panel (no extra calls on every dashboard view).
const holder=z.closest('details');
if(holder&&!holder.open)holder.addEventListener('toggle',()=>{if(holder.open&&!zohoData)load();});else load();
})();
