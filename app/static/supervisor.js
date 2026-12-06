let plannerAgent='',plannerOpen=true,fairData=null;
function field(label,type,value=''){const box=el('label',label),input=el('input');input.type=type;input.value=value;box.append(input);return {box,input};}
function choice(label,options,value){const box=el('label',label),input=el('select');for(const [v,text]of options){const o=el('option',text);o.value=v;input.append(o);}input.value=value;box.append(input);return {box,input};}
function renderSupervisor(root,data){
    if(!data)return;
    const section=el('details',undefined,'supervisor-panel');section.open=plannerOpen;section.ontoggle=()=>plannerOpen=section.open;section.append(el('summary','Supervisor planning · '+data.date),el('p','Plan each qualifier’s breaks or override pending leave. These supervisor settings control adherence and Fair Play allocation. All times are Dubai.','note'));
    const team=el('div',undefined,'table-scroll');team.id='supervisor-team';section.append(team);root.append(section);
    table('supervisor-team',[['name','Qualifier'],['shift','Effective shift'],['available','Fair Play'],['breaks_text','Scheduled breaks'],['override_text','Supervisor override']],data.agents.map(r=>({...r,shift:r.schedule?shiftSpan(r.schedule):'Unknown roster',available:r.eligible?'Eligible':'Unavailable',breaks_text:r.breaks.map(b=>b.reason+' '+time12(b.start)+'–'+time12(b.end)).join(' · ')||'No break plan',override_text:r.override?({annual:'Annual leave',sick:'Sick leave',leave:'Other leave',training:'Training',assignment:'Another task',off:'Off day',working:'Working shift'}[r.override.kind]||r.override.kind):'GreytHR'})));
    if(!plannerAgent)plannerAgent=$('schedule-agent').value==='all'?data.agents[0].name:$('schedule-agent').value;
    const agent=choice('Plan for',data.agents.map(r=>[r.name,r.name]),plannerAgent);agent.input.setAttribute('aria-label','Supervisor planning agent');section.append(agent.box);
    const editor=el('div',undefined,'supervisor-editors');section.append(editor);
    function draw(){
        editor.replaceChildren();const r=data.agents.find(r=>r.name===plannerAgent),message=el('p',undefined,'note');message.setAttribute('role','status');
        const breaks=el('section',undefined,'planning-card'),leave=el('section',undefined,'planning-card');editor.append(breaks,leave,message);
        breaks.append(el('h3','Scheduled breaks'),el('p','00:15:00 short break · 00:30:00 lunch/prayer. Saved windows cannot overlap another qualifier’s planned break. Without a plan, duration and later-starter rules apply.','note'));
        const scope=choice('Apply plan',['date','weekday'].map(v=>[v,v==='date'?'This date only':'Every '+dayDate(data.date).toLocaleDateString('en-GB',{weekday:'long',timeZone:'UTC'})]),r.break_scope==='weekday'?'weekday':'date');breaks.append(scope.box);
        const slots=el('div',undefined,'planned-breaks');breaks.append(slots);
        function add(slot={}){
            const row=el('div',undefined,'break-input-row'),reason=choice('Type',[['Break','Short break'],['Lunch','Lunch / long break'],['Friday Prayer','Friday prayer']],slot.reason||'Break'),start=field('Start','time',slot.start!==undefined?clock(slot.start).slice(0,5):''),end=field('End','time',slot.end!==undefined?clock(slot.end).slice(0,5):''),remove=el('button','Remove');
            reason.input.setAttribute('aria-label','Scheduled break type');start.input.setAttribute('aria-label','Scheduled break start');end.input.setAttribute('aria-label','Scheduled break end');
            start.input.onchange=()=>{if(!end.input.value&&start.input.value){const [h,m]=start.input.value.split(':').map(Number),n=h*60+m+(reason.input.value==='Break'?15:30);end.input.value=clock(n).slice(0,5);}};remove.onclick=()=>row.remove();row.append(reason.box,start.box,end.box,remove);row.slotValue=()=>({reason:reason.input.value,start:start.input.value,end:end.input.value});slots.append(row);
        }
        r.breaks.forEach(add);const addButton=el('button','+ Add break'),saveButton=el('button','Save break plan','primary'),clear=el('button','Clear selected plan');addButton.onclick=()=>add();breaks.append(addButton,saveButton,clear);
        async function submit(body){message.textContent='Saving…';try{csrf=(await api('/api/bootstrap')).csrf;await api('/api/supervisor',{date:data.date,name:plannerAgent,revision:data.revision,...body});scheduleDaySignature='';await loadSchedule();loadFairPlay();}catch(e){message.textContent=e.message;message.className='error';}}
        saveButton.onclick=()=>submit({action:'breaks',scope:scope.input.value,breaks:[...slots.children].map(row=>row.slotValue())});clear.onclick=()=>submit({action:'clear_breaks',scope:scope.input.value});
        leave.append(el('h3','Leave / shift override'),el('p','Use this while HR approval is pending, or when someone is away from the queue. Leave, off, training and another task remove the qualifier from Fair Play and adherence for those days (training and another task are not counted as leave). Working restores availability with the hours below. Clearing restores GreytHR. For part-day training, approve the Training AUX instead.','note'));
        const kind=choice('Availability',[['annual','Annual leave'],['sick','Sick leave'],['leave','Other leave'],['training','Training (all day)'],['assignment','On another task (all day)'],['off','Off day'],['working','Working shift']],r.override?.kind||'annual'),from=field('From','date',data.date),to=field('Through','date',data.date),start=field('Shift start','time'),end=field('Shift end','time');
        for(const item of [kind,from,to,start,end])leave.append(item.box);start.input.setAttribute('aria-label','Override shift start');end.input.setAttribute('aria-label','Override shift end');
        const toggle=()=>{start.box.hidden=end.box.hidden=kind.input.value!=='working';};kind.input.onchange=toggle;toggle();
        const override=el('button','Save availability override','primary'),restore=el('button','Restore GreytHR for range');leave.append(override,restore);
        override.onclick=()=>submit({date:from.input.value,to:to.input.value,action:'override',kind:kind.input.value,start:start.input.value,end:end.input.value});restore.onclick=()=>submit({date:from.input.value,to:to.input.value,action:'clear_override'});
    }
    agent.input.onchange=()=>{plannerAgent=agent.input.value;draw();};draw();
    const history=el('details');history.append(el('summary','Recent supervisor changes'));for(const r of data.history.slice().reverse())history.append(el('p',new Date(r.at).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' · '+r.name+' · '+r.action.replaceAll('_',' ')+' · '+r.date+(r.to!==r.date?' → '+r.to:''),'note'));section.append(history);
}
const OPT_OUT_REASONS=['Sick leave','Annual leave','On another task','Training','Other'];
function availabilityPanel(data,config){
    // Opt-in lives with Fair Play so supervisors can react to sick leave or reassignment in one place.
    const box=el('section',undefined,'fp-availability');box.setAttribute('aria-labelledby','fp-availability-title');
    const head=el('div',undefined,'fp-availability-head'),title=el('h4','Who takes leads');title.id='fp-availability-title';head.append(title);box.append(head);
    if(!config){box.append(el('p','Availability controls are unavailable right now. Reload to try again.','error'));return box;}
    const agents=(config.agents||[]).filter(a=>a.active),excluded=new Set(config.settings?.excluded_agents||[]),reasons={...(config.settings?.opt_out_reasons||{})};
    const today={};for(const a of data.context?.agents||[])today[a.name]=a;
    const count=el('span',undefined,'fp-count');head.append(count);
    box.append(el('p','Switch someone off when they are sick, on leave or on another task. Saves instantly and applies from the next Distribute now; their protected leads move to available agents. Live Zoho status is still checked on every run.','note'));
    const status=el('p',undefined,'note');status.setAttribute('role','status');
    const list=el('ul',undefined,'fp-agent-list');
    const updateCount=()=>{const on=agents.filter(a=>a.zoho_user_id&&!excluded.has(a.name)).length;count.textContent=on+' of '+agents.length+' taking leads';};
    let saving=Promise.resolve();
    const save=()=>{saving=saving.then(async()=>{status.textContent='Saving…';list.setAttribute('aria-busy','true');try{csrf=(await api('/api/bootstrap')).csrf;const result=await api('/api/zoho/config',{eligible_agents:agents.filter(a=>a.zoho_user_id&&!excluded.has(a.name)).map(a=>a.name),opt_out_reasons:Object.fromEntries(Object.entries(reasons).filter(([n])=>excluded.has(n)))});status.textContent=result.message;fairData=null;setTimeout(loadFairPlay,400);}catch(e){status.textContent=e.message;status.className='error';fairData=null;setTimeout(loadFairPlay,1500);}finally{list.removeAttribute('aria-busy');}});};
    for(const a of agents){
        const on=!!a.zoho_user_id&&!excluded.has(a.name),row=el('li',undefined,'fp-agent'+(on?'':' off'));
        const sw=document.createElement('input');sw.type='checkbox';sw.setAttribute('role','switch');sw.checked=on;sw.disabled=!a.zoho_user_id;sw.id='fp-agent-'+a.name.replace(/\W+/g,'-');sw.setAttribute('aria-label',a.name+' takes Fair Play leads');
        const label=el('label',undefined,'fp-agent-name');label.htmlFor=sw.id;label.append(el('strong',a.name));
        const t=today[a.name],detail=!a.zoho_user_id?'Needs a Zoho user ID in Accounts':!on?(reasons[a.name]||'Opted out'):t?.availability==='Available'?'Scheduled today':t?.availability||'Availability not collected yet';
        label.append(el('small',detail));
        const reason=document.createElement('select');reason.className='fp-reason';reason.setAttribute('aria-label','Reason '+a.name+' is not taking leads');reason.hidden=on||!a.zoho_user_id;
        for(const r of ['',...OPT_OUT_REASONS]){const o=el('option',r||'Reason (optional)');o.value=r;o.selected=(reasons[a.name]||'')===r;reason.append(o);}
        if(reasons[a.name]&&!OPT_OUT_REASONS.includes(reasons[a.name])){const o=el('option',reasons[a.name]);o.value=reasons[a.name];o.selected=true;reason.append(o);}
        sw.onchange=()=>{if(sw.checked){excluded.delete(a.name);delete reasons[a.name];}else excluded.add(a.name);row.classList.toggle('off',!sw.checked);reason.hidden=sw.checked;label.querySelector('small').textContent=sw.checked?'Back on · saving':'Opted out';updateCount();save();};
        reason.onchange=()=>{if(reason.value)reasons[a.name]=reason.value;else delete reasons[a.name];label.querySelector('small').textContent=reason.value||'Opted out';save();};
        row.append(sw,label,reason);list.append(row);
    }
    updateCount();box.append(list,status);return box;
}
function autoAllocatePanel(){
    // Runs Distribute now every 10 minutes, 08:00–18:00 Dubai, while this page stays open.
    const A=window.PulseAutoAllocate,box=el('section',undefined,'fp-auto');box.setAttribute('aria-labelledby','fp-auto-title');
    const label=el('label',undefined,'fp-auto-switch'),input=el('input');input.type='checkbox';input.setAttribute('role','switch');input.id='fp-auto-toggle';
    const text=el('span');const title=el('strong','Auto-allocate every 10 minutes');title.id='fp-auto-title';text.append(title,el('small','Runs Distribute now from 08:00 to 18:00 Dubai while this page is open on this computer. Skips while paused or busy, and switches itself off after a failure.'));
    label.append(input,text);const status=el('p',undefined,'fp-auto-status');status.setAttribute('role','status');box.append(label,status);
    const tones={done:'ok',error:'error',skip:'muted',info:'muted'};
    const paint=s=>{input.checked=!!s.enabled;box.classList.toggle('on',!!s.enabled);
        const next=s.enabled?(A.inHours()?'Next run '+A.clock(s.nextAt)+' Dubai':'Waiting for 08:00 Dubai'):'Off';
        const last=s.last?'Last: '+A.clock(s.last.at)+' · '+s.last.message:'';
        status.textContent=[next,last].filter(Boolean).join(' · ');status.dataset.tone=tones[s.last?.kind]||'muted';};
    input.onchange=()=>A.set(input.checked);
    const off=A.subscribe(paint);
    // Stop painting once the card re-renders and this panel is gone.
    const watch=setInterval(()=>{if(!box.isConnected){off();clearInterval(watch);}else paint(A.state);},15000);
    return box;
}
async function loadFairPlay(){
    const root=$('fair-play');if(!root)return;
    try{
        const [data,config]=await Promise.all([api('/api/fair-play'),api('/api/zoho/config').catch(()=>null)]);if(JSON.stringify([data,config])===JSON.stringify(fairData))return;fairData=[data,config];
        const cloudManual=data.execution_mode==='cloud-manual';
        root.replaceChildren(el('h3',cloudManual?'Fair Play · online manual mode':'Fair Play · scheduled or manual'),el('p',data.note,'note'));
        const controls=el('div',undefined,'fair-controls'),status=el('b',data.settings.enabled?(data.settings.mode==='manual'?'Manual allocation enabled':'Scheduled allocation enabled'):'Allocation paused'),pause=el('button',data.settings.enabled?'Pause allocation':'Enable allocation');controls.append(status,pause);root.append(controls);
        pause.onclick=async()=>{pause.disabled=true;try{csrf=(await api('/api/bootstrap')).csrf;await api('/api/fair-play/settings',{enabled:!data.settings.enabled});fairData=null;await loadFairPlay();}catch(e){root.append(el('p',e.message,'error'));pause.disabled=false;}};
        root.append(availabilityPanel(data,config));
        const filtersLink=el('a','Lead filters & Citroën routing ↓');filtersLink.href='#lead-filters';filtersLink.className='button';filtersLink.onclick=()=>{const d=$('lead-filters');if(d)d.open=true;};root.append(filtersLink);
        const message=el('p',undefined,'note');message.setAttribute('role','status');root.append(message);
        async function submit(path,body){message.textContent='Saving…';try{csrf=(await api('/api/bootstrap')).csrf;const result=await api(path,body);fairData=null;await loadFairPlay();if(['/api/fair-play/request','/api/fair-play/audit'].includes(path))await load();if(result.warnings?.length)root.append(el('p',result.warnings.join(' · '),'error'));return result;}catch(e){message.textContent=e.message;message.className='error';return null;}}
        const queued=(data.requests||[]).find(r=>['queued','running'].includes(r.state)),distribute=el('button',queued?'Allocation '+queued.state+'…':'Distribute now','primary');distribute.disabled=!data.settings.enabled||!!queued||data.last_run?.state==='running'||!!data.last_run?.requires_audit;root.append(distribute,el('p',data.settings.mode==='scheduled'?'Automatic checks at '+data.schedule_slots.join(' · ')+' Dubai. Each slot executes once; Distribute now permits an extra run.':(cloudManual?'Use Distribute now, or switch on auto-allocate below to run it every 10 minutes while this page is open.':'Automatic distribution is off. Use Distribute now to balance new arrivals.')+(cloudManual?'':' Your saved schedule is '+data.schedule_slots.join(' · ')+' Dubai.'),'note'));
        if(cloudManual&&window.PulseAutoAllocate)root.append(autoAllocatePanel());
        if(cloudManual&&!data.connection_ready){distribute.disabled=true;const link=el('a','Review connections or upload a fresh GreytHR roster export');link.href='/connections#roster-upload';root.append(link);}
        if(data.context.reasons.length)root.append(el('p','Current readiness: '+data.context.reasons.join(' · '),'note'));
        const meter=el('div',undefined,'fp-progress');meter.hidden=true;meter.setAttribute('role','progressbar');meter.setAttribute('aria-label','Fair Play allocation progress');root.append(meter);
        distribute.onclick=async()=>{
            distribute.disabled=true;meter.hidden=false;meter.replaceChildren(el('div',undefined,'fp-progress-bar indeterminate'),el('small','Starting allocation…'));
            // Live progress from the cloud (phase, then owners moved of total).
            const stop=window.PulseOps?PulseOps.subscribe(ops=>{const op=ops.find(o=>o.kind==='/api/fair-play/request');if(!op)return;const p=op.progress||{},known=p.total>0,pct=known?Math.round(100*(p.done||0)/p.total):0;
                const bar=el('div',undefined,'fp-progress-bar'+(known?'':' indeterminate'));const fill=el('i');if(known)fill.style.width=pct+'%';bar.append(fill);
                meter.setAttribute('aria-valuenow',String(pct));meter.replaceChildren(bar,el('small',(op.cancelling?'Stopping safely… ':'')+(p.phase||'Working')+(known?' · '+(p.done||0)+' of '+p.total+' leads ('+pct+'%) · '+Math.max(0,p.total-(p.done||0))+' left':'')));}):null;
            try{const result=await submit('/api/fair-play/request',{});if(!result)distribute.disabled=false;}
            finally{if(stop)stop();meter.hidden=true;}
        };
        for(const job of (data.requests||[]).slice(0,3)){
            const requested=new Date(job.requested_at).toLocaleString('en-GB',{timeZone:'Asia/Dubai',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}),row=el('div',undefined,'allocation-job');row.setAttribute('role','status');row.append(el('strong','Manual allocation · '+job.state+' · '+requested+' Dubai'),el('span',job.message),el('small','Requested '+new Date(job.requested_at).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai'+(job.success_count!==undefined?' · '+job.success_count+' verified update responses':'')));
            if(job.state==='queued'){const cancel=el('button','Cancel queued allocation');cancel.onclick=()=>submit('/api/fair-play/cancel',{id:job.id});row.append(cancel);}root.append(row);
        }
        root.append(el('p',cloudManual?(data.settings.roster_source==='supervisor-export'?'Distribute now uses today’s supervisor-verified export for up to 02:00:00 and always collects a complete live Zoho backlog. Upload a new export when it expires or availability changes.':'Distribute now collects a fresh roster and complete Zoho backlog directly on the website.')+' No local worker or ChatGPT subscription is needed.':'Manual requests normally start within 00:01:00. Codex, the local dashboard and Zoho connection must be available. Every run refreshes the roster and backlog; existing leave and brand rules apply.','note'));
        const c=data.context;root.append(el('p','Today’s eligible qualifiers: '+(c.eligible.join(', ')||'None'),'note'));
        const run=data.last_run,preview=data.preview;
        if(run)root.append(el('p','Last allocation '+run.date+' · '+run.state+' · '+run.changes_count+' planned transfers · '+(run.message||'In progress'),'note'));
        if(cloudManual&&run&&(run.requires_audit||run.state==='running')){const audit=el('button','Audit current owners & release stopped allocation');audit.onclick=()=>submit('/api/fair-play/audit',{date:run.date,request_id:run.request_id||null,slot:run.slot||null});root.append(audit,el('p','This reads current owners and reconciles the stopped run. It never repeats owner updates.','note'));}
        if(preview){if(preview.note)root.append(el('p',preview.note,'note'));root.append(el('h4','Latest plan · '+preview.date+' · '+preview.changes_count+' owner changes · '+preview.state),el('p',f(preview.protected_count)+' protected allocations · '+f(preview.new_count)+' new leads · '+f(preview.availability_changes||0)+' unavailable-owner reallocations · '+f(preview.coverage_changes)+' Citroen continuity changes · '+f(preview.specialization_changes)+' Suzuki role corrections','note'),el('p',preview.citroen+' Citroen → '+(preview.citroen_handler||'See last audit')+' · '+preview.suzuki+' Suzuki · '+preview.unknown_brand+' unrecognized brand left unchanged · '+preview.empty_brand_as_suzuki+' empty Brand treated as Suzuki','note'));const holder=el('div',undefined,'table-scroll');holder.id='fair-table';root.append(holder);table('fair-table',[['name','Qualifier'],['availability','Available & opted in'],['brand_role','Role'],['before','Snapshot'],['after','Planned after'],['protected','Protected'],['suzuki','Suzuki'],['citroen','Citroen']],preview.agents.map(r=>({...r,availability:r.eligible?'Yes':'No'})));}
        else root.append(el('p','A fresh allocation plan will be collected from Zoho before each scheduled or manual run.','note'));
        const specialist=String(data.settings.citroen_specialist||'The Citroën specialist').split(' ')[0];const jaffarRouting=data.settings.jaffar_include_suzuki?specialist+' keeps Citroën coverage and joins Suzuki balancing.':specialist+' stays Citroën-only.';
        root.append(el('p','Suzuki is balanced across available, opted-in qualifiers with minimal transfers. '+jaffarRouting+' The active Citroën cover receives Citroën coverage when '+specialist+' is unavailable. Protected Fair Play backlog moves away from owners who are off, on leave, inactive or opted out. Returning to work does not pull those leads back. Later human handoffs stay protected, subject to the existing Citroën continuity and brand-role corrections. Unknown brands and excluded/sales-owned leads stay untouched.'+(cloudManual?' Connect Zoho and use either direct GreytHR access or a fresh verified roster export.':' Codex and Zoho must be connected for each run.'),'note'));
    }catch(e){root.replaceChildren(el('h3','Fair Play'),el('p',e.message,'error'));}
}
$('plan-today').onclick=async()=>{scheduleMonth=today.slice(0,7);await loadSchedule();showScheduleDay({date:today});};
loadFairPlay();setInterval(()=>{if(!cloudManualMode&&!$('crm').hidden)loadFairPlay();},10000);
window.addEventListener('pulse:fair-play-changed',()=>{fairData=null;loadFairPlay();});
