/* Read-only agent evidence. Source gaps never become zero or a connected line. */
(()=>{
 'use strict';
 const NS='http://www.w3.org/2000/svg';
 const state={started:false,starting:null,loading:false,pending:false,from:'',to:'',comparison:'day',renderComparison:'day',people:[],selected:new Set(),includeArchived:false,bootstrap:null,result:null,range:null};
 const dom={};
 const fmt=(value,places=0)=>value===null||value===undefined||!Number.isFinite(Number(value))?'—':Number(value).toLocaleString(undefined,{maximumFractionDigits:places});
 const duration=value=>window.PulseDuration?.seconds(value)||'—';
 const percent=value=>value===null||value===undefined?'—':fmt(value,1)+'%';
 const iso=d=>d.toISOString().slice(0,10);
 const date=day=>new Date(day+'T12:00:00Z');
 const dayLabel=day=>date(day).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'});
 function el(tag,text,cls){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node;}
 function svg(tag,attrs,text){const node=document.createElementNS(NS,tag);for(const [key,value]of Object.entries(attrs))node.setAttribute(key,value);if(text!==undefined)node.textContent=text;return node;}
 function button(label,handler,cls){const node=el('button',label,cls);node.type='button';node.onclick=handler;return node;}
 function checkedCoverage(row,key){const value=row.coverage?.[key];return typeof value==='object'?value.known===value.requested:!!value;}
 function coverageText(row){return Object.entries(row.coverage||{}).map(([key,value])=>key+': '+(typeof value==='object'?value.known+'/'+value.requested:value?'verified':'unavailable')).join(' · ');}
 function known(row,key){return row[key]!==null&&row[key]!==undefined&&Number.isFinite(Number(row[key]));}
 function periodLabel(row){return row.period?.length===7?date(row.period+'-01').toLocaleDateString('en-GB',{month:'short',year:'numeric',timeZone:'UTC'}):dayLabel(row.date||row.from||row.period);}
 const METRICS={
  calls:{title:'Calls by direction',unit:'calls',series:[['inbound_calls','Inbound','inbound',['voice']],['outbound_calls','Outbound','outbound',['voice','attribution']],['internal_calls','Internal','internal',['voice']]],note:'One call ID is counted once. The outbound attribution check applies to outbound counts; it does not invalidate collected inbound or internal counts.'},
  productive:{title:'Outbound call activity',unit:'duration',series:[['productive_outbound_seconds','Attributed call activity','outbound',['voice','aux','login','schedule','attribution']]],note:'Actual matched Outbound Call activity within shift. Generic Outbound Task AUX is excluded. Overlap is counted once; timing has minute-resolution bounds.'},
  adherence:{title:'Adherence',unit:'percent',max:100,series:[['adherence_pct','Login coverage','inbound',['aux','login','schedule']],['adjusted_adherence_pct','Adjusted adherence','outbound',['aux','login','schedule']]],note:'Adjusted adherence applies the existing reviewed exception rules. Missing login intervals and unresolved shifts remain unavailable.'},
  breaks:{title:'Break activity',unit:'duration',series:[['break_seconds','Total break time','inbound',['aux','schedule']],['unauthorized_break_seconds','Unauthorized time','outbound',['aux','login','schedule']],['break_excess_seconds','Daily allowance excess','internal',['aux','schedule']]],note:'Unauthorized and daily allowance excess can overlap. These are diagnostic views; do not add them as further score deductions.'},
  feedback:{title:'Customer feedback',unit:'rating',max:5,series:[['voice_csat','Call CSAT','inbound',['voice']],['chat_csat','Chat CSAT','outbound',['chat']]],note:'Means use only valid 1–5 ratings. Check sample counts in Feedback & quality before comparing periods.'},
  qa:{title:'Quality audits',unit:'percent',max:100,series:[['qa_pct','Verified QA','inbound',[]]],note:'Verified Frappe audits only. Critical failures score zero; missing audits remain unavailable.'},
  targets:{title:'Outbound duty target',unit:'calls',series:[['outbound_shift_calls','Calls on outbound duty','outbound',['voice','aux','login','schedule','attribution']],['outbound_target','Reviewed target','inbound',['schedule']]],note:'Only assigned outbound-duty dates are compared. Confirmed off / leave dates are excluded; other outbound calls remain in Calls by direction. Partial sums are provisional and do not establish a target shortfall.'}
 };
 function metricValue(value,unit){return unit==='duration'?duration(value):unit==='percent'?percent(value):unit==='rating'?fmt(value,2)+'/5':fmt(value);}
 let chartSequence=0;
 function chartScale(values,unit,minimum=0){
  const peak=Math.max(0,...values),target=Math.max(unit==='calls'?4:1,minimum,peak*1.08);
  if(unit==='rating'&&peak<=5)return {max:5,ticks:[0,1,2,3,4,5]};
  if(unit==='percent'&&peak<=100)return {max:100,ticks:[0,25,50,75,100]};
  const raw=target/4,power=10**Math.floor(Math.log10(raw));
  let step=[1,2,2.5,5,10].map(n=>n*power).find(n=>n>=raw)||power*10;
  if(unit==='calls')step=Math.max(1,Math.ceil(step));
  if(unit==='duration')step=[1,5,10,15,30,60,120,300,600,900,1800,3600,7200,10800,21600,43200,86400].find(n=>n>=raw)||Math.ceil(raw/86400)*86400;
  const max=Math.ceil(target/step)*step,ticks=Array.from({length:Math.round(max/step)+1},(_,i)=>i*step);
  return {max,ticks};
 }
 function dutyPeriods(periods,days){
  return periods.map(period=>{
   const from=period.from||period.date||period.period,to=period.to||period.date||period.period;
   const assigned=days.filter(day=>{const when=day.date||day.from||day.period;return day.duty&&when>=from&&when<=to;});
   const candidates=assigned.filter(day=>day.target_state!=='not_working');
   const sum=key=>{const values=candidates.filter(day=>known(day,key));return values.length?values.reduce((total,day)=>total+Number(day[key]),0):null;};
   const coverage=Object.fromEntries(['voice','aux','login','schedule','attribution'].map(key=>[key,{known:candidates.filter(day=>checkedCoverage(day,key)).length,requested:candidates.length}]));
   return {...period,duty_chart:true,duty_assigned_dates:assigned.length,duty_dates:candidates.length,duty_nonworking_dates:assigned.length-candidates.length,outbound_shift_calls:sum('outbound_shift_calls'),outbound_target:sum('outbound_target'),coverage};
  });
 }
 function trend(rows,metric,seriesKey=null){
  if(metric==='targets'&&!rows.every(row=>row.duty_chart))rows=dutyPeriods(rows,rows);
  const config=METRICS[metric],series=config.series.filter(([key])=>!seriesKey||key===seriesKey),figure=el('figure',undefined,'performance-chart');
  const heading=el('figcaption',config.title),legend=el('ul',undefined,'performance-legend');
  const barChart=metric==='calls'||metric==='targets';
  for(const [,label,color]of series){const item=el('li'),swatch=el('span',undefined,'performance-swatch '+color+(barChart?' bar':''));swatch.setAttribute('aria-hidden','true');item.append(swatch,document.createTextNode(label));legend.append(item);}
  const help=el('p',(config.note?config.note+' ':'')+(barChart?'Striped bars are partial counts; solid bars have the required coverage. Missing values remain gaps.':'Hollow points indicate partial source coverage; missing and partial values interrupt the solid line.'),'performance-chart-help');
  figure.append(heading,legend);
  let dutyNote='';
  if(metric==='targets'){
   const assigned=rows.reduce((n,row)=>n+(row.duty_assigned_dates||0),0),working=rows.reduce((n,row)=>n+(row.duty_dates||0),0),off=rows.reduce((n,row)=>n+(row.duty_nonworking_dates||0),0);
   if(!assigned||!working){figure.append(el('p',!assigned?'No outbound duty assigned in this period. Ordinary outbound calls are shown in Calls by direction. A supervisor can add dated cover duties in Connections.':'No working outbound-duty dates in this period. Confirmed off / leave dates are excluded from target comparisons.','performance-empty'),help);return figure;}
   dutyNote=working+' assigned working / unresolved duty date'+(working===1?'':'s')+(off?' · '+off+' off / leave date'+(off===1?'':'s')+' excluded':'')+'. Each period totals only these duty dates.';
  }
  const values=series.flatMap(([key])=>rows.filter(row=>known(row,key)).map(row=>Number(row[key])));
  if(!values.length){figure.append(el('p',metric==='targets'?'Outbound duty is assigned, but its shift or call evidence is not available yet. Sync the reports before comparing against a target.':'No verified values for this metric in the selected period. Check the evidence tables and coverage notes.','performance-empty'),help);return figure;}
  const W=rows.length>31?Math.max(680,rows.length*20+100):680,H=300,L=config.unit==='duration'?96:52,R=24,T=24,B=48,pw=W-L-R,ph=H-T-B;
  const {max,ticks}=chartScale(values,config.unit,config.max||0),bars=barChart,band=pw/Math.max(1,rows.length);
  const plot=svg('svg',{viewBox:`0 0 ${W} ${H}`,width:W,height:H,role:'group','aria-label':config.title+' over the selected periods',class:'performance-plot'});
  plot.style.minWidth=(rows.length>31?W:560)+'px';plot.style.aspectRatio=W+' / '+H;
  plot.append(svg('title',{},config.title),svg('desc',{},'Focusable points show exact values and coverage. Missing evidence interrupts each line. Full values are repeated in the tables.'));
  for(const tick of ticks){const y=T+ph-ph*tick/max;plot.append(svg('line',{x1:L,y1:y,x2:W-R,y2:y,class:'performance-grid-line','vector-effect':'non-scaling-stroke'}),svg('text',{x:L-9,y:y+4,'text-anchor':'end',class:'performance-axis y'},metricValue(tick,config.unit)));}
  const x=i=>bars?L+band*(i+.5):L+(rows.length>1?pw*i/(rows.length-1):pw/2),y=value=>T+ph-Math.max(0,Number(value))/max*ph;
  const status=el('p','Hover or focus a point for its value and evidence coverage.','performance-chart-readout');status.setAttribute('role','status');
  const defs=svg('defs',{});plot.append(defs);const serial=++chartSequence;
  series.forEach(([key,label,color,required],seriesIndex)=>{
   const patternId='performance-partial-'+serial+'-'+seriesIndex;
   if(bars){const pattern=svg('pattern',{id:patternId,width:5,height:5,patternUnits:'userSpaceOnUse'});pattern.append(svg('path',{d:'M-1 1L1 -1M0 5L5 0M4 6L6 4',class:'performance-hatch '+color,fill:'none','stroke-width':1.5}));defs.append(pattern);}
   let segment=[];
   const draw=()=>{if(segment.length>1)plot.append(svg('path',{d:segment.map((p,i)=>(i?'L':'M')+p.join(',')).join(' '),class:'performance-line '+color,fill:'none','vector-effect':'non-scaling-stroke'}));segment=[];};
   rows.forEach((row,i)=>{
    if(!known(row,key)){draw();return;}
    const full=required.every(source=>checkedCoverage(row,source)),value=Number(row[key]),point=[x(i),y(value)];
    if(!bars){if(full)segment.push(point);else draw();}
    const width=Math.min(24,band*.8)/series.length,barX=x(i)-width*series.length/2+seriesIndex*width;
    const mark=bars?(()=>{const bx=barX+1,bw=Math.max(1,width-2),by=value===0?T+ph-1:point[1],bh=value===0?1:T+ph-point[1],r=Math.min(4,bw/2,bh);return svg('path',{d:`M${bx},${by+bh}V${by+r}Q${bx},${by} ${bx+r},${by}H${bx+bw-r}Q${bx+bw},${by} ${bx+bw},${by+r}V${by+bh}Z`,class:'performance-bar '+color+(full?'':' partial'),...(full?{}:{fill:'url(#'+patternId+')'})});})():svg('circle',{cx:point[0],cy:point[1],r:4,class:'performance-point '+color+(full?'':' partial')});
    if(bars&&!full)mark.style.fill='url(#'+patternId+')';
    for(const [name,attribute]of Object.entries({tabindex:0,role:'img','data-series':key,'data-value':value,'data-coverage':full?'complete':'partial'}))mark.setAttribute(name,attribute);
    const message=periodLabel(row)+' · '+label+': '+metricValue(value,config.unit)+(full?'':' · Partial source coverage')+(metric==='targets'?' · '+row.duty_dates+' duty date(s)':'')+' · '+coverageText(row);
    mark.setAttribute('aria-label',message);mark.append(svg('title',{},message));mark.onfocus=mark.onpointerenter=()=>{status.textContent=message;};mark.onblur=mark.onpointerleave=()=>{status.textContent='Hover or focus a point for its value and evidence coverage.';};plot.append(mark);
   });draw();
  });
  const labelEvery=Math.max(1,Math.ceil(rows.length/Math.max(2,Math.floor((W-L-R)/78))));
  rows.forEach((row,i)=>{const last=rows.length-1;if((i%labelEvery===0||i===last)&&(i===0||i===last||x(last)-x(i)>=72))plot.append(svg('text',{x:x(i),y:H-14,'text-anchor':rows.length===1?'middle':i===0?'start':i===last?'end':'middle',class:'performance-axis x'},row.period?.length===7?row.period:((row.date||row.from||row.period)||'').slice(5)));});
  const scroll=el('div',undefined,'performance-chart-scroll');scroll.tabIndex=0;scroll.setAttribute('role','region');scroll.setAttribute('aria-label',config.title+' chart · scroll horizontally for more dates');scroll.append(plot);figure.append(scroll,status);if(dutyNote)figure.append(el('p',dutyNote,'performance-note'));figure.append(help);return figure;
 }
 window.PulsePerformanceCharts={trend,scale:chartScale,metrics:METRICS,dutyPeriods};
 function quantity(row,key){const value=fmt(row[key]);const n=row.known_days?.[key];return value+(n!==undefined&&n<row.days?' · '+n+'/'+row.days+' dates':'');}
 function timed(row,key){const value=duration(row[key]);const n=row.known_days?.[key];return value+(n!==undefined&&n<row.days?' · '+n+'/'+row.days+' dates':'');}
 function targetLabel(row){return ({shortfall:'Review shortfall',awaiting_evidence:'Awaiting evidence',met:'Target met',not_assigned:'No outbound duty',not_working:'Off / leave'})[row.target_state]||'Unknown';}
 function delta(row,previous,key){if(!previous||!known(row,key)||!known(previous,key)||!checkedCoverage(row,'voice')||!checkedCoverage(previous,'voice')||!checkedCoverage(row,'attribution')||!checkedCoverage(previous,'attribution'))return '—';const difference=row[key]-previous[key];return (difference>0?'+':'')+fmt(difference);}
 const TABLES={
  calls:{label:'Calls & duty',columns:[['Period',periodLabel],['Inbound',row=>quantity(row,'inbound_calls')],['Outbound',row=>quantity(row,'outbound_calls')],['Internal',row=>quantity(row,'internal_calls')],['Outbound answered',row=>quantity(row,'outbound_answered')],['Outbound Δ',null],['Calls in shift',row=>quantity(row,'outbound_shift_calls')],['Target',row=>quantity(row,'outbound_target')],['Shortfall',row=>quantity(row,'target_shortfall')],['Duty check',targetLabel]]},
  time:{label:'Time & adherence',columns:[['Period',periodLabel],['Scheduled',row=>timed(row,'scheduled_seconds')],['Outbound call activity',row=>timed(row,'productive_outbound_seconds')],['% of shift',row=>percent(row.outbound_productivity_pct)],['Login adherence',row=>percent(row.adherence_pct)],['Adjusted adherence',row=>percent(row.adjusted_adherence_pct)],['Total breaks',row=>timed(row,'break_seconds')],['Unauthorized events',row=>quantity(row,'unauthorized_break_events')],['Unauthorized time',row=>timed(row,'unauthorized_break_seconds')],['Allowance',row=>timed(row,'break_allowance_seconds')],['Daily excess',row=>timed(row,'break_excess_seconds')]]},
  feedback:{label:'Feedback & quality',columns:[['Period',periodLabel],['Call CSAT',row=>known(row,'voice_csat')?fmt(row.voice_csat,2)+'/5':'—'],['Call ratings',row=>fmt(row.voice_csat_samples)],['Chat CSAT',row=>known(row,'chat_csat')?fmt(row.chat_csat,2)+'/5':'—'],['Chat ratings',row=>fmt(row.chat_csat_samples)],['QA',row=>percent(row.qa_pct)],['Audits',row=>fmt(row.qa_audits)],['Evidence',row=>row.partial?'Partial · inspect notes':'Collected metrics only']]}
 };
 function agentView(agent,index){
  const comparison=state.renderComparison;
  const article=el('article',undefined,'performance-agent');
  const heading=el('div',undefined,'performance-agent-heading'),name=el('h3',agent.name),meta=el('span',(agent.group==='outbound'?'Outbound roster':'Qualifier roster')+(agent.active?'':' · Archived history'),'performance-agent-meta');heading.append(name,meta);
  const summary=el('dl',undefined,'performance-summary');
  for(const [label,value]of [['Inbound calls',quantity(agent.summary,'inbound_calls')],['Outbound calls',quantity(agent.summary,'outbound_calls')],['Internal calls',quantity(agent.summary,'internal_calls')],['Outbound call activity',timed(agent.summary,'productive_outbound_seconds')],['Adjusted adherence',percent(agent.summary.adjusted_adherence_pct)],['Unauthorized breaks',timed(agent.summary,'unauthorized_break_seconds')]]){const item=el('div');item.append(el('dt',label),el('dd',value));summary.append(item);}
  const charts=el('div',undefined,'performance-charts'),first=el('div',undefined,'performance-primary-chart'),second=el('div',undefined,'performance-secondary-chart'),direction=el('label','Call direction '),callSelect=el('select'),callRoot=el('div'),choose=el('label','Explore metric '),select=el('select');select.setAttribute('aria-label','Explore a metric for '+agent.name);callSelect.setAttribute('aria-label','Call direction for '+agent.name);
  for(const [value,label]of [['','All directions'],['inbound_calls','Inbound only'],['outbound_calls','Outbound only'],['internal_calls','Internal only']]){const option=el('option',label);option.value=value;callSelect.append(option);}direction.append(callSelect);callRoot.append(trend(agent.periods,'calls'));callSelect.onchange=()=>callRoot.replaceChildren(trend(agent.periods,'calls',callSelect.value||null));first.append(direction,callRoot);
  for(const [key,config]of Object.entries(METRICS).filter(([key])=>key!=='calls')){const option=el('option',config.title);option.value=key;select.append(option);}select.value='adherence';choose.append(select);
  const chartRoot=el('div'),chartRows=metric=>metric==='targets'?dutyPeriods(agent.periods,agent.days):agent.periods;chartRoot.append(trend(agent.periods,'adherence'));select.onchange=()=>chartRoot.replaceChildren(trend(chartRows(select.value),select.value));second.append(choose,chartRoot);charts.append(first,second);
  const detail=el('section',undefined,'performance-evidence'),tabs=el('div',undefined,'performance-table-tabs'),tableRoot=el('div'),pager=el('div',undefined,'performance-pager');tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',agent.name+' evidence tables');
  let tableKey='calls',page=0;const size=31,tabNodes={};
  function renderTable(){
   const config=TABLES[tableKey],table=el('table'),caption=el('caption',agent.name+' · '+config.label+' · '+(comparison==='month'?'Month over month':'Day over day')),head=el('thead'),header=el('tr'),body=el('tbody');
   for(const [label]of config.columns){const cell=el('th',label);cell.scope='col';header.append(cell);}head.append(header);
   const first=page*size,rows=agent.periods.slice(first,first+size);
   rows.forEach((row,i)=>{const tr=el('tr');config.columns.forEach(([label,format],j)=>{const cell=el(j?'td':'th',format?format(row):delta(row,agent.periods[first+i-1],'outbound_calls'));if(!j)cell.scope='row';if(label==='Duty check'){const tag=el('span',targetLabel(row),'performance-duty '+row.target_state);cell.replaceChildren(tag);}tr.append(cell);});body.append(tr);});
   table.append(caption,head,body);tableRoot.replaceChildren(table);tableRoot.className='performance-table-scroll';tableRoot.id='performance-table-'+index;tableRoot.setAttribute('role','tabpanel');tableRoot.setAttribute('aria-label',config.label);tableRoot.tabIndex=0;
   for(const [key,node]of Object.entries(tabNodes)){node.setAttribute('aria-selected',key===tableKey);node.tabIndex=key===tableKey?0:-1;}
   pager.replaceChildren();if(agent.periods.length>size){const previous=button('Previous dates',()=>{page--;renderTable();}),next=button('Next dates',()=>{page++;renderTable();});previous.disabled=page===0;next.disabled=first+size>=agent.periods.length;pager.append(previous,el('span',(first+1)+'–'+Math.min(first+size,agent.periods.length)+' of '+agent.periods.length+' periods'),next);}
  }
  for(const [key,config]of Object.entries(TABLES)){const node=button(config.label,()=>{tableKey=key;renderTable();});node.setAttribute('role','tab');node.setAttribute('aria-controls','performance-table-'+index);tabs.append(node);tabNodes[key]=node;}
  tabs.onkeydown=event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const keys=Object.keys(TABLES),current=keys.indexOf(tableKey);tableKey=keys[event.key==='Home'?0:event.key==='End'?keys.length-1:(current+(event.key==='ArrowRight'?1:-1)+keys.length)%keys.length];renderTable();tabNodes[tableKey].focus();};
  detail.append(el('h4','Evidence by period'),el('p','Durations use HH:MM:SS. A dash means unavailable. Partial sums show their known-date count; outbound Δ requires complete voice and attribution evidence in both periods.','performance-note'),tabs,tableRoot,pager);renderTable();
  const notes=el('details',undefined,'performance-limitations');notes.append(el('summary','Coverage & interpretation'),el('p',coverageText(agent.summary),'performance-note'));
  const list=el('ul');for(const note of agent.summary.limitations||[])list.append(el('li',note));if(!list.childNodes.length)list.append(el('li','No additional source warnings for the selected metrics. Missing ratings and audits remain unavailable.'));notes.append(list);
  const duties=agent.days.filter(row=>row.duty),temporary=duties.filter(row=>row.duty.temporary);if(duties.length)notes.append(el('p',duties.length+' dated outbound duties in this view'+(temporary.length?' · '+temporary.length+' temporary cover dates':'')+'. Permanent roster and chat eligibility are unchanged.','performance-note'));
  const unknownFriday=agent.days.filter(row=>row.break_allowance_seconds===null&&row.break_allowance_basis?.includes('Friday'));if(unknownFriday.length)notes.append(el('p','Friday allowance is awaiting supervisor confirmation on '+unknownFriday.length+' date(s). The extended allowance is never inferred from a person’s name.','performance-note'));
  article.append(heading,summary,charts,detail,notes);return article;
 }
 function selectedPeople(){return state.people.filter(person=>state.selected.has(person.name));}
 function renderPeople(){
  dom.people.replaceChildren();const visible=state.people.filter(person=>person.active!==false||state.includeArchived);
  for(const person of visible){const label=el('label',undefined,'performance-person'),input=el('input'),text=el('span',person.name+(person.active===false?' · Archived':''));input.type='checkbox';input.checked=state.selected.has(person.name);input.disabled=state.bootstrap.user.role==='agent';input.onchange=()=>{if(input.checked)state.selected.add(person.name);else state.selected.delete(person.name);dom.selection.textContent=state.selected.size+' selected · Apply to update the evidence.';};label.append(input,text);dom.people.append(label);}
  dom.selection.textContent=state.selected.size+' selected'+(state.includeArchived?' · Archived identities are available for historical review.':'');
 }
 function renderResult(result){
  state.result=result;state.renderComparison=result.comparison;dom.results.replaceChildren();
  if(!result.agents?.length){dom.results.append(el('p','No reporting history matches these identities and dates. Choose a period with synced evidence.','performance-empty'));return;}
  result.agents.forEach((agent,index)=>dom.results.append(agentView(agent,index)));
  const definitions=el('details',undefined,'performance-definitions');definitions.append(el('summary','How these metrics are measured'));const list=el('ul');for(const text of result.definitions||[])list.append(el('li',text));definitions.append(list);if(result.qa_note)definitions.append(el('p',result.qa_note,'performance-note'));dom.results.append(definitions);
 }
 async function refresh(){
  if(state.loading){state.pending=true;return;}
  if(!state.selected.size){dom.status.textContent='Select at least one agent, then apply the view.';dom.status.className='performance-status is-warning';return;}
  state.loading=true;dom.apply.disabled=true;dom.refresh.disabled=true;dom.error.hidden=true;
  const request={from:state.from,to:state.to,comparison:state.comparison,names:[...state.selected].sort()},key=JSON.stringify(request);
  dom.status.className='performance-status';dom.status.textContent='Loading source evidence… Previous results remain visible until the new view is ready.';dom.results.setAttribute('aria-busy','true');
  try{
   const query=new URLSearchParams({...request,names:request.names.join(',')}),result=await pulseFetch('/api/performance?'+query);
   const current=JSON.stringify({from:state.from,to:state.to,comparison:state.comparison,names:[...state.selected].sort()});
   if(current!==key&&state.pending)return;
   renderResult(result);dom.status.textContent=(result.agents?.length||0)+' agent'+(result.agents?.length===1?'':'s')+' · '+dayLabel(result.from)+' – '+dayLabel(result.to)+' · '+(result.comparison==='month'?'Month over month':'Day over day')+' · Dubai dates'+(current!==key?' · Controls changed; apply to update the evidence.':'');
  }catch(error){dom.error.hidden=false;dom.error.textContent=error.message+' Previous results were kept. Refresh after reconnecting or collecting the missing reports.';dom.status.textContent='Performance evidence could not be refreshed.';}
  finally{state.loading=false;dom.apply.disabled=false;dom.refresh.disabled=false;dom.results.removeAttribute('aria-busy');if(state.pending){state.pending=false;queueMicrotask(refresh);}}
 }
 function build(root){
  root.classList.add('performance-workspace');root.replaceChildren();const title=el('div',undefined,'performance-heading');title.append(el(document.querySelector('h1')?'h2':'h1','Agent performance'),el('p','Compare daily and monthly evidence for conversations, calls, shift time and quality. Use the source notes to separate a performance change from a data gap.'));
  const controls=el('section',undefined,'performance-controls');controls.setAttribute('aria-label','Performance view controls');
  const range=el('div',undefined,'performance-range'),mode=el('label','Compare '),select=el('select');for(const [value,label]of [['day','Day over day'],['month','Month over month']]){const option=el('option',label);option.value=value;select.append(option);}select.value=state.comparison;select.onchange=()=>{state.comparison=select.value;dom.selection.textContent='Comparison changed · Apply to update the evidence.';};mode.append(select);
  const fieldset=el('fieldset'),legend=el('legend',state.bootstrap.user.role==='agent'?'Your reporting identity':'Agents to compare');dom.people=el('div',undefined,'performance-people');fieldset.append(legend,dom.people);
  const choices=el('div',undefined,'performance-selection-actions');dom.selection=el('p',undefined,'performance-note');if(state.bootstrap.user.role!=='agent'){
   const archived=el('label',undefined,'performance-archive-choice'),input=el('input');input.type='checkbox';input.onchange=()=>{state.includeArchived=input.checked;if(!input.checked)for(const person of state.people)if(person.active===false)state.selected.delete(person.name);renderPeople();};archived.append(input,document.createTextNode('Include archived history'));
   choices.append(button('Select active agents',()=>{state.selected=new Set(state.people.filter(person=>person.active!==false).map(person=>person.name));renderPeople();}),button('Clear selection',()=>{state.selected.clear();renderPeople();}),archived);
  }
  choices.append(dom.selection);const actions=el('div',undefined,'performance-actions');dom.apply=button('Apply view',refresh,'primary');dom.refresh=button('Refresh evidence',refresh);actions.append(mode,dom.apply,dom.refresh);
  dom.status=el('p','Preparing performance view…','performance-status');dom.status.setAttribute('role','status');dom.error=el('p',undefined,'performance-error');dom.error.setAttribute('role','alert');dom.error.hidden=true;dom.results=el('div',undefined,'performance-results');
  controls.append(range,fieldset,choices,actions,dom.status,dom.error);root.append(title,controls,dom.results);
  state.range=window.PulseDateRange?.create(range,{from:state.from,to:state.to,today:state.bootstrap.today,group:'all',label:'Evidence period',onApply:(from,to)=>{state.from=from;state.to=to;refresh();}});
  if(!state.range)range.append(el('p','The date picker could not be loaded. Reload Pulse to restore period controls.','performance-error'));
  renderPeople();
 }
 async function initialize(){
  const root=document.getElementById('performance');if(!root)return;
  state.bootstrap=await pulseFetch('/api/bootstrap');const user=state.bootstrap.user,query=new URLSearchParams(location.search),last=date(state.bootstrap.today);last.setUTCDate(last.getUTCDate()-1);
  state.to=query.get('to')||iso(last);state.from=query.get('from')||state.to.slice(0,8)+'01';
  if(user.role==='agent'){const name=user.agent||user.name;state.people=[{name,active:true,group:user.group||'qualifiers'}];state.selected=new Set([name]);}
  else{const roster=await pulseFetch('/api/rosters');state.people=roster.agents||[];const first=state.people.find(person=>person.active!==false);if(first)state.selected.add(first.name);}
  build(root);state.started=true;await refresh();
 }
 function start(){if(state.started)return Promise.resolve();if(!state.starting)state.starting=initialize().catch(error=>{const root=document.getElementById('performance');if(root){root.classList.add('performance-workspace');root.replaceChildren(el(document.querySelector('h1')?'h2':'h1','Agent performance'),el('p',error.message,'performance-error'),button('Retry loading performance',()=>{state.starting=null;start();}));}state.starting=null;});return state.starting;}
 window.PulsePerformance={start,refresh};
 window.addEventListener('pulse:source-updated',()=>{if(state.started)dom.status.textContent='Source evidence changed. Refresh this view to compare the latest collected reports.';});
 if(location.pathname==='/performance'){if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();}
})();
