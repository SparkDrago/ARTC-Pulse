let cloudManualMode=false;let csrf='',loading=false,pendingLoad=false,periodStart='',periodEnd='',focusDays=null,rangeMonth='',rangeAnchor=null,scheduleMonth='',scheduleData=null,selectedScheduleDay=null,today='',lastData=null;const $=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';
const f=(x,d=0)=>x===null||x===undefined?'—':Number(x).toLocaleString(undefined,{maximumFractionDigits:d});
const duration=(value,unit='seconds')=>PulseDuration.format(value,unit);
const durationColumns={aqwt:'seconds',aht_minutes:'minutes',recorded_hours:'hours',planned_hours:'hours',break_minutes:'minutes',unapproved_minutes:'minutes',state_duration:'seconds'};
async function api(path,body){return pulseFetch(path,body,csrf);}
function el(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function svg(tag,attrs,text){const e=document.createElementNS(NS,tag);for(const [k,v]of Object.entries(attrs))e.setAttribute(k,v);if(text!==undefined)e.textContent=text;return e;}
let chartTarget=null;
function hideChartTip(){const tip=$('chart-tooltip');tip.hidden=true;chartTarget=null;}
function inspectChart(target,title,values){
    target.classList.add('chart-inspect');target.setAttribute('tabindex','0');
    target.setAttribute('aria-label',title+' · '+values.map(([k,v])=>k+': '+v).join(' · '));
    target.setAttribute('aria-describedby','chart-tooltip');
    const position=event=>{
        const tip=$('chart-tooltip'),box=target.getBoundingClientRect();
        const x=event?.clientX??box.left+box.width/2,y=event?.clientY??box.top+box.height/2;
        const bounds=tip.getBoundingClientRect(),pad=12;
        tip.style.left=Math.max(pad,Math.min(x+16,window.innerWidth-bounds.width-pad))+'px';
        tip.style.top=Math.max(pad,Math.min(y+16,window.innerHeight-bounds.height-pad))+'px';
    };
    const show=event=>{
        chartTarget=target;const tip=$('chart-tooltip');
        tip.replaceChildren(el('strong',title),...values.map(([label,value])=>{const row=el('div',undefined,'tip-row');row.append(el('span',label),el('b',value));return row;}));
        tip.hidden=false;position(event);
    };
    target.addEventListener('pointerenter',show);
    target.addEventListener('pointermove',event=>{if(chartTarget===target)position(event);});
    target.addEventListener('pointerleave',()=>{if(chartTarget===target&&document.activeElement!==target)hideChartTip();});
    target.addEventListener('focus',()=>show());
    target.addEventListener('blur',()=>{if(chartTarget===target)hideChartTip();});
    target.addEventListener('click',()=>show());
    return target;
}
document.addEventListener('keydown',event=>{if(event.key==='Escape')hideChartTip();});
document.addEventListener('pointerdown',event=>{if(!event.target.closest('.chart-inspect'))hideChartTip();});
window.addEventListener('scroll',hideChartTip,true);window.addEventListener('resize',hideChartTip);
const vc=[['offered','Offered'],['answered','Answered'],['suzuki','Suzuki'],['citroen','Citroen'],['callbacks','Requested callback'],['abandoned','Abandoned'],['suzuki_abandoned','Suzuki abandoned'],['citroen_abandoned','Citroen abandoned'],['answered_in_sla','Answered <00:00:30'],['fcr','FCR %',1],['csat','CSAT /5',2],['sla_pct','SLA %',1],['answered_rate','Answer %',1],['abandoned_pct','Abandon %',1],['suzuki_pct','Suzuki %',1],['citroen_pct','Citroen %',1],['aqwt','Avg queue time'],['aht_minutes','Avg handle time'],['outbound','Outbound'],['outbound_answered','Outbound answered'],['internal','Internal'],['internal_answered','Internal answered'],['transactions','Transactions'],['recovered','Recovered ≤24h'],['not_recovered','Not recovered ≤24h'],['recovery_pending','Awaiting recovery evidence'],['recovery_pct','Recovery % · resolved',1],['csat_responses','CSAT responses'],['fcr_responses','FCR responses']];
const cc=[['total','Total offered'],['suzuki','Suzuki closed'],['citroen','Citroen closed'],['closed','Closed'],['csat','CSAT /5',2],['missed','Missed'],['sla_pct','SLA %',1],['sla_samples','SLA samples'],['csat_responses','CSAT responses']];
function table(id,cols,rows,drill=false){const t=el('table'),head=el('thead'),hr=el('tr');cols.forEach(c=>hr.append(el('th',c[1])));head.append(hr);t.append(head);const body=el('tbody');for(const r of rows){const tr=el('tr');for(const [key,label,dec]of cols){const td=el('td');if(key==='date'&&drill){const a=el('button',r.date,'date-link');a.onclick=()=>selectDay(r.date);td.append(a);}else td.textContent=Object.hasOwn(durationColumns,key)?duration(r[key],durationColumns[key]):typeof r[key]==='number'?f(r[key],dec||0):(r[key]??'—');tr.append(td);}body.append(tr);}t.append(body);const holder=$(id),left=holder.scrollLeft,top=holder.scrollTop;holder.replaceChildren(t);holder.scrollLeft=left;holder.scrollTop=top;}
function cards(id,items){$(id).replaceChildren(...items.map(([label,val,note])=>{const e=el('section',undefined,'card metric');e.append(el('span',label),el('strong',val),el('small',note));return e;}));}
const chartSignatures=new Map();
function chartChanged(id,data){
    const signature=JSON.stringify(data);
    if(chartSignatures.get(id)===signature)return false;
    if(chartTarget&&$(id).contains(chartTarget))hideChartTip();
    chartSignatures.set(id,signature);return true;
}
function bars(id,data,denominator=null,basis='displayed categories',centre='Total',limit=5){
    // Donut + legend. Parts in fixed pastel colour order (8 hues, then soft greys); beyond `limit` folds into "Other".
    const entries=Object.entries(data||{}).filter(([,n])=>n>0).sort((a,b)=>b[1]-a[1]);
    const shown=entries.reduce((sum,[,n])=>sum+n,0),total=Math.max(denominator??shown,shown);
    if(!chartChanged(id,[data,total,basis,limit]))return;
    const root=el('div',undefined,'donut-chart');
    if(!entries.length||!total){root.append(el('p','No collected records for this period.','note'));$(id).replaceChildren(root);return;}
    const parts=entries.slice(0,limit).map(([name,n],i)=>({name,n,slot:i<8?'s'+(i+1):'g'+(i%2+1)}));
    const rest=total-parts.reduce((sum,p)=>sum+p.n,0);if(rest>0)parts.push({name:entries.length>limit?'Other ('+(entries.length-limit)+')':'Other',n:rest,slot:'other'});
    const size=168,r=62,w=22,c=2*Math.PI*r,gap=parts.length>1?2:0;
    const chart=svg('svg',{viewBox:`0 0 ${size} ${size}`,class:'donut-svg',role:'img','aria-label':parts.map(p=>p.name+' '+f(p.n)+' ('+f(p.n/total*100,0)+'%)').join(', ')});
    chart.append(svg('circle',{cx:size/2,cy:size/2,r,fill:'none',class:'donut-track','stroke-width':w}));
    let offset=0;
    for(const p of parts){
        const len=p.n/total*c,arc=svg('circle',{cx:size/2,cy:size/2,r,fill:'none',class:'donut-slice slot-'+p.slot,'stroke-width':w,
            'stroke-dasharray':`${Math.max(.01,len-gap)} ${c}`,'stroke-dashoffset':-offset,transform:`rotate(-90 ${size/2} ${size/2})`});
        offset+=len;p.arc=arc;chart.append(arc);
    }
    const label=svg('text',{x:size/2,y:size/2-2,'text-anchor':'middle',class:'donut-total'});label.textContent=f(total);
    const sub=svg('text',{x:size/2,y:size/2+16,'text-anchor':'middle',class:'donut-caption'});sub.textContent=centre;chart.append(label,sub);
    const legend=el('ul',undefined,'donut-legend');
    for(const p of parts){
        const share=f(p.n/total*100,p.n/total<.1?1:0)+'%',row=el('li');const sw=el('span',undefined,'donut-swatch slot-'+p.slot);sw.setAttribute('aria-hidden','true');
        const nm=el('span',p.name,'donut-name');nm.title=p.name;row.append(sw,nm,el('b',f(p.n)),el('small',share));legend.append(row);
        const tip=[['Count',f(p.n)],['Share of '+basis,share],['Out of',f(total)]];
        inspectChart(p.arc,p.name,tip);inspectChart(row,p.name,tip);
        const on=()=>{root.classList.add('has-focus');p.arc.classList.add('is-focus');row.classList.add('is-focus');},off=()=>{root.classList.remove('has-focus');p.arc.classList.remove('is-focus');row.classList.remove('is-focus');};
        for(const t of [p.arc,row]){t.addEventListener('mouseenter',on);t.addEventListener('mouseleave',off);}
    }
    root.append(chart,legend);$(id).replaceChildren(root);
}
function shapePreservingPath(points){
    if(!points.length)return '';if(points.length===1)return 'M'+points[0].join(',');
    const slopes=points.slice(1).map((p,i)=>(p[1]-points[i][1])/(p[0]-points[i][0])),tangents=points.map((p,i)=>i===0?slopes[0]:i===points.length-1?slopes[slopes.length-1]:slopes[i-1]*slopes[i]<=0?0:2/(1/slopes[i-1]+1/slopes[i]));
    for(let i=0;i<slopes.length;i++){if(slopes[i]===0){tangents[i]=tangents[i+1]=0;continue;}const a=tangents[i]/slopes[i],b=tangents[i+1]/slopes[i],length=Math.hypot(a,b);if(length>3){const factor=3/length;tangents[i]=factor*a*slopes[i];tangents[i+1]=factor*b*slopes[i];}}
    let path='M'+points[0].join(',');for(let i=1;i<points.length;i++){const width=(points[i][0]-points[i-1][0])/3;path+=' C'+[points[i-1][0]+width,points[i-1][1]+width*tangents[i-1],points[i][0]-width,points[i][1]-width*tangents[i],...points[i]].join(',');}return path;
}
window.PulseChartMath={shapePreservingPath};
function appendTrendSegment(root,points,color,dashed=false){if(points.length>1)root.append(svg('path',{d:shapePreservingPath(points),fill:'none',stroke:color==='#26342d'?'var(--pulse-text)':color==='#34745c'?'var(--pulse-success, #34745c)':color,'stroke-width':2,'stroke-linecap':'round','stroke-linejoin':'round',...(dashed?{'stroke-dasharray':'3 4'}:{})}));}
function operationsHourRows(data){const hours=data.operations_hours||{start:'08:00',end:'18:00'},minute=value=>{const [h,m]=value.split(':').map(Number);return h*60+m;},start=hours.start_minute??minute(hours.start),end=hours.end_minute??minute(hours.end);return (data.hourly||[]).filter(row=>row.hour*60<end&&(row.hour+1)*60>start);}
function niceMax(v){const raw=Math.max(1,v)/4,p=Math.pow(10,Math.floor(Math.log10(raw))),step=[1,1.5,2,2.5,3,4,5,6,8,10].map(m=>m*p).find(m=>m>=raw);return Math.max(4,step*4);}
function vizBar(x,y,w,h,fill){
    // Thin bar, 4px rounded data end, square on the baseline.
    const r=Math.min(4,w/2,h);if(h<=0)return svg('rect',{x,y:y-1,width:w,height:1,fill,class:'viz-bar'});
    return svg('path',{d:`M${x},${y+h}V${y+r}Q${x},${y} ${x+r},${y}H${x+w-r}Q${x+w},${y} ${x+w},${y+r}V${y+h}Z`,fill,class:'viz-bar'});
}
function vizLegend(items){const list=el('ul',undefined,'viz-legend');for(const [label,color]of items){const li=el('li'),sw=el('i');sw.style.background=color;sw.setAttribute('aria-hidden','true');li.append(sw,document.createTextNode(label));list.append(li);}return list;}
function chatTrend(id,days,sla=false){
    if(!chartChanged(id,[days,sla]))return;
    const W=660,H=250,L=40,R=15,T=15,B=40,h=H-T-B,w=W-L-R,step=w/Math.max(1,days.length);
    const root=svg('svg',{viewBox:`0 0 ${W} ${H}`,role:'group','aria-label':sla?'Daily chat SLA percent':'Daily closed and missed chats'});
    const max=sla?100:niceMax(Math.max(0,...days.flatMap(r=>r.chat?[r.chat.closed,r.chat.missed]:[])));
    for(let j=0;j<=4;j++){const y=T+h-j*h/4;root.append(svg('line',{x1:L,y1:y,x2:W-R,y2:y,stroke:'var(--pulse-border)'}),svg('text',{x:L-7,y:y+4,'text-anchor':'end',class:'chart-label'},f(max*j/4)+(sla?'%':'')));}
    let points=[];const hits=[];
    days.forEach((r,i)=>{
        const x=L+(i+.5)*step,c=r.chat;
        if(c&&(!sla||Number.isFinite(c.sla_pct))){
            if(sla){const y=T+h-Math.max(0,Math.min(100,c.sla_pct))/max*h;points.push([x,y]);root.append(svg('circle',{cx:x,cy:y,r:4,fill:'var(--viz-1)',stroke:'var(--pulse-surface)','stroke-width':2}));}
            else{const bw=Math.max(2,Math.min(18,step*.3)),gap=2,x0=x-bw-gap/2;['closed','missed'].forEach((k,j)=>{const bh=c[k]/max*h;root.append(vizBar(x0+j*(bw+gap),T+h-bh,bw,bh,j?'var(--viz-8)':'var(--viz-3)'));});}
        }else{
            appendTrendSegment(root,points,'var(--viz-1)');points=[];
            root.append(svg('text',{x,y:T+h/2,'text-anchor':'middle',class:'chart-label'},'—'));
        }
        const values=c?[
            ['Closed · closure date',f(c.closed)],['Missed · start date',f(c.missed)],['Suzuki / Citroen closed',f(c.suzuki)+' / '+f(c.citroen)],
            ['Response ≤00:03:00',f(c.sla_pct,1)+'%'],['Measured responses',f(c.sla_samples)+' / '+f(c.sla_eligible_closed)+' closed'],
            ['CSAT',f(c.csat,2)+' / 5 · '+f(c.csat_responses)+' ratings']
        ]:[['Collection','Report missing']];
        hits.push(inspectChart(svg('rect',{x:x-step/2,y:T,width:step,height:h,fill:'#296e51','fill-opacity':0,class:'chart-hit'}),r.date+' · WhatsApp',values));
        if(days.length<16||i%Math.ceil(days.length/12)===0)root.append(svg('text',{x,y:H-15,'text-anchor':'middle',class:'chart-label'},r.date.slice(5)));
    });
    appendTrendSegment(root,points,'var(--viz-1)');
    root.append(...hits);$(id).replaceChildren(vizLegend(sla?[['Chats answered within 3 minutes (%)','var(--viz-1)']]:[['Closed','var(--viz-3)'],['Missed','var(--viz-8)']]),root);
}
function renderCrm(crm){const ok=crm?.state==='available';$('crm-note').textContent=ok?'Zoho snapshot '+new Date(crm.as_of).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai · '+(crm.stale?'Refresh overdue; these are the last verified counts.':'Latest verified counts.'):'Zoho counts have not been collected.';const criteria=crm?.criteria||{},pending=criteria.pending||{},overdue=criteria.overdue||{};const attempt=pending.empty_field||pending.attempt_field||'No_Answer',dateField=pending.after_field||'Created_Date',after=pending.after_value||'18 July 2026';const short=t=>!t?'':t.length>70?t.slice(0,67)+'…':t;cards('crm-kpis',[['Pending leads',f(crm?.totals?.pending),short(pending.summary)||attempt+' empty · saved filters'],['Overdue leads',f(crm?.totals?.overdue),short(overdue.summary)||attempt+' populated · pending excluded']]);table('crm-table',[['name','Qualifier'],['pending','Pending'],['overdue','Overdue']],crm?.agents||[]);const inactive=$('crm-inactive');inactive.replaceChildren();if(crm?.inactive_owners?.length){inactive.append(el('h3','Archived-owner backlog needs attention'),el('p','Disabled agents are excluded from current qualifier totals. Fair Play still checks qualifying leads under unavailable owners so it can move them to active agents.','note'));for(const r of crm.inactive_owners)inactive.append(el('p',r.name+': '+f(r.pending)+' pending · '+f(r.overdue)+' overdue'));}const labels={'Send Quote':'Quote','Invoicing and Delivery':'Invoiced','Not Qualified':'Not Qualified / Close Lead','Junk Lead':'Junk Lead / Lost Lead'};for(const k of ['pending','overdue']){const rule=criteria[k]||{};if(rule.summary){$('crm-'+k+'-rule').textContent=(k==='pending'?'Pending: ':'Overdue: ')+rule.summary+'.';continue;}const values=rule.excluded_status_query_values||[],filterRows=rule.extra||[];const attemptField=k==='pending'?(rule.empty_field||rule.attempt_field||attempt):(rule.nonempty_field||rule.attempt_field||attempt);$('crm-'+k+'-rule').textContent=(k==='pending'?'Pending: ':'Overdue: ')+attemptField+(k==='pending'?' empty':' populated')+' · '+dateField+' after '+after+' · status excludes '+values.map(s=>labels[s]||s).join(', ')+(filterRows.length?' · '+filterRows.length+' additional condition'+(filterRows.length===1?'':'s'):'')+'.';}}
function trend(id,rows,hour=false){
    if(!chartChanged(id,[rows,hour]))return;
    const W=660,H=260,L=38,R=hour?12:40,T=12,B=42,plotW=W-L-R,plotH=H-T-B;
    const root=svg('svg',{viewBox:`0 0 ${W} ${H}`,role:'group','aria-label':hour?'Calls by hour':'Daily calls and abandonment rate'});
    const max=niceMax(Math.max(0,...rows.flatMap(r=>r.v?[r.v.offered,r.v.answered,r.v.abandoned]:[])));
    const rateMax=Math.max(5,Math.ceil(Math.max(0,...rows.map(r=>r.v?.abandoned_pct||0))/5)*5);
    const step=plotW/Math.max(rows.length,1),colors=['var(--viz-1)','var(--viz-3)','var(--viz-8)'];
    for(let i=0;i<=4;i++){const y=T+plotH-i/4*plotH;root.append(svg('line',{x1:L,y1:y,x2:W-R,y2:y,stroke:'var(--pulse-border)'}),svg('text',{x:L-6,y:y+4,'text-anchor':'end',class:'chart-label'},f(max*i/4)));}
    let line=[];const hits=[],lineDots=[];
    rows.forEach((r,i)=>{
        const x=L+i*step,v=r.v;
        if(v){
            const keys=hour?['offered','answered','abandoned']:['offered','answered'],gap=2,bw=Math.max(2,Math.min(16,(step*.7-gap*(keys.length-1))/keys.length)),x0=x+step/2-(bw*keys.length+gap*(keys.length-1))/2;
            keys.forEach((k,j)=>{const h=(v[k]||0)/max*plotH;root.append(vizBar(x0+j*(bw+gap),T+plotH-h,bw,h,colors[j]));});
            if(!hour&&Number.isFinite(v.abandoned_pct)){const y=T+plotH-Math.max(0,Math.min(rateMax,v.abandoned_pct))/rateMax*plotH;line.push([x+step/2,y]);lineDots.push([x+step/2,y]);}else if(!hour){appendTrendSegment(root,line,'var(--viz-8)');line=[];}
        }else{
            if(!hour){appendTrendSegment(root,line,'var(--viz-8)');line=[];}
            root.append(svg('text',{x:x+step/2,y:T+plotH/2,'text-anchor':'middle',class:'chart-label'},'—'));
        }
        const values=v?[
            ['Offered',f(v.offered)],['Answered',f(v.answered)+' · '+f(v.answered_rate,1)+'%'],
            ['Abandoned',f(v.abandoned)+' · '+f(v.abandoned_pct,1)+'%'],['Queue <00:00:30',f(v.sla_pct,1)+'% of offered'],
            ['Avg queue',duration(v.aqwt)],['Avg handle',duration(v.aht_minutes,'minutes')],['Recovered ≤24h',f(v.recovered)+' · '+f(v.recovery_pct,1)+'% of resolved'],
            ['Recovery awaiting evidence',f(v.recovery_pending)],['CSAT',f(v.csat,2)+' / 5 · '+f(v.csat_responses)+' ratings']
        ]:[['Collection','Report missing']];
        hits.push(inspectChart(svg('rect',{x,y:T,width:step,height:plotH,fill:'#296e51','fill-opacity':0,class:'chart-hit'}),r.title||r.label,values));
        if(rows.length<16||i%Math.ceil(rows.length/12)===0)root.append(svg('text',{x:x+step/2,y:H-18,'text-anchor':'middle',class:'chart-label'},r.label));
    });
    if(!hour){appendTrendSegment(root,line,'var(--viz-8)');for(const [cx,cy]of lineDots)root.append(svg('circle',{cx,cy,r:4,fill:'var(--viz-8)',stroke:'var(--pulse-surface)','stroke-width':2}));
        root.append(svg('text',{x:W-3,y:T+10,'text-anchor':'end',class:'chart-label'},f(rateMax)+'%'),svg('text',{x:W-3,y:T+plotH,'text-anchor':'end',class:'chart-label'},'0%'));}
    root.append(...hits);$(id).replaceChildren(vizLegend(hour?[['Offered',colors[0]],['Answered',colors[1]],['Abandoned',colors[2]]]:[['Offered',colors[0]],['Answered',colors[1]],['Abandoned % (line, right scale)',colors[2]]]),root);
}
function analyticsPath(){return '/api/analytics?from='+periodStart+'&to='+periodEnd+(focusDays?'&days='+[...focusDays].sort().join(','):'');}
async function load(){if(loading){pendingLoad=true;return;}loading=true;const requested=analyticsPath();try{const [d,s]=await Promise.all([api(requested),api('/api/connections')]);if(requested!==analyticsPath()){pendingLoad=true;return;}if(crmLatest)d.crm=crmLatest;lastData=d;renderFocus();$('error').hidden=true;let hosted=document.getElementById('hosted-sync');if(d.hosted){if(!hosted){hosted=el('p',undefined,'hosted-banner');hosted.id='hosted-sync';$('status').after(hosted);}const online=d.hosted.worker&&Date.now()/1000-d.hosted.worker.last_seen<90;hosted.textContent=d.hosted.mode==='cloud-manual'?'Reports update when you sync them in Connections.':'Report synced '+new Date(d.hosted.updated_at*1000).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai · '+(online?'Worker online':'Worker offline · New actions wait for reconnection');}if(hosted){hosted.classList.toggle('has-warning',!!d.cloud_warning);if(d.cloud_warning)hosted.textContent=d.cloud_warning;}const active=Object.entries(s.sources).filter(([p,v])=>v.busy);$('refresh').disabled=active.length>0;$('status').textContent=active.length?active.map(([p,v])=>({brightpattern:'BrightPattern',twixor:'Twixor',greythr:'GreytHR',frappe:'Frappe quality'}[p]||p)+': '+(v.progress||'Connecting')).join(' · '):(()=>{const names={brightpattern:'BrightPattern',twixor:'Twixor',greythr:'GreytHR',frappe:'Frappe quality'},off=Object.entries(s.sources).filter(([p,v])=>v.state!=='connected').map(([p])=>names[p]||p);return (s.schedule.enabled?'Daily collection at '+s.schedule.time+' Dubai. ':'')+(off.length?'Needs sign-in in Connections: '+off.join(', ')+'.':'All report sources are connected.');})();$('coverage').replaceChildren(el('span',`${d.voice_days}/${d.requested_days} voice days collected`),el('span',`${d.chat_days}/${d.requested_days} chat days collected`),el('span','Days without reports are left out, not counted as zero'));
renderedViews.clear();renderReportView(activeView);
$('definitions').replaceChildren(...d.definitions.map(x=>el('li',x)));table('coverage-table',[['date','Date'],['voice','Call Detail'],['chat','Twixor'],['aux','AUX'],['login_logout','Login/Logout'],['report_error','Source errors']],d.coverage.map(r=>({...r,report_error:Object.entries(r.report_errors||{}).map(([k,v])=>k+': '+v).join(' · ')})).map(r=>Object.fromEntries(Object.entries(r).map(([k,v])=>[k,typeof v==='boolean'?(v?'Collected':'Missing'):v]))));
}catch(e){$('error').hidden=false;$('error').textContent=e.message;}finally{loading=false;if(pendingLoad){pendingLoad=false;queueMicrotask(load);}}}
let activeView='analytics',renderedViews=new Set();
function renderReportView(name){
 if(!lastData||renderedViews.has(name))return;const d=lastData;renderedViews.add(name);
 if(name==='analytics'){const v=d.voice,c=d.chat;$('recovery-note').textContent=v?'24-hour recovery: '+f(v.recovered)+' recovered · '+f(v.not_recovered)+' not recovered · '+f(v.recovery_pending)+' awaiting evidence. Recovery '+f(v.recovery_pct,1)+'% of '+f(v.recovery_resolved)+' resolved abandoned calls; pending windows excluded.':'Recovery is unavailable without voice reports.';cards('voice-kpis',[['Offered calls',f(v?.offered),'Inbound · core hours'],['Answered',f(v?.answered),f(v?.answered_rate,1)+'% answer rate'],['SLA',f(v?.sla_pct,1)+'%','Queue under 00:00:30'],['Abandoned',f(v?.abandoned),f(v?.abandoned_pct,1)+'% of offered'],['AHT',duration(v?.aht_minutes,'minutes'),'Average talk + hold + ACW'],['CSAT',f(v?.csat,2),f(v?.csat_responses)+' survey responses'],['FCR',f(v?.fcr,1)+'%',f(v?.fcr_responses)+' survey responses'],['Outbound',f(v?.outbound),f(v?.outbound_answered)+' answered']]);
trend('daily-chart',d.days.map(r=>({label:r.date.slice(5),title:r.date+' · Voice',v:r.voice})));trend('hour-chart',operationsHourRows(d).map(r=>({label:String(r.hour).padStart(2,'0'),title:String(r.hour).padStart(2,'0')+':00–'+String(r.hour).padStart(2,'0')+':59 Dubai · selected dates',v:d.voice?r:null})),true);bars('types',d.types,v?.transactions,'all transactions','calls');bars('ivr',d.ivr,v?.offered,'all offered calls','offered');bars('dispositions',d.dispositions,d.types.Inbound,'all inbound calls','inbound',Infinity);table('voice-table',[['date','Day'],...vc],d.days.map(r=>({date:r.date,...r.voice})),true);
cards('chat-kpis',[['Closed chats',f(c?.closed),'By closure date'],['Customer SLA',f(c?.sla_pct,1)+'%','≤00:03:00 · '+f(c?.sla_samples)+' measured responses'],['CSAT',f(c?.csat,2),f(c?.csat_responses)+' ratings'],['Missed',f(c?.missed),'Pickup interval >0 · start within 08:00–18:00']]);table('chat-table',[['date','Day'],...cc],d.days.map(r=>({date:r.date,...r.chat})),true);
 chatTrend('chat-volume-chart',d.days);chatTrend('chat-sla-chart',d.days,true);}
 if(name==='crm'){renderQualification(d.qualification_calls);renderCrm(d.crm);}
 if(name==='podium'&&typeof renderPodium==='function')renderPodium(d.podium,false,'podium-content');
 if(name==='team'){$('team-note').textContent='Active qualifier roster. Recorded hours cover '+d.aux_days+'/'+d.requested_days+' collected AUX dates. Scheduled hours cover the roster dates shown below; unresolved leave adjustments are excluded. '+f(d.unattributed_calls)+' channel calls have no qualifier login and cannot be assigned to this team. Login adherence covers verified roster dates only; Not Ready time counts as logged in.';table('agent-table',[['name','Qualifier'],['calls','Attributed calls'],['chats','Closed chats'],['recorded_hours','Recorded time'],['planned_hours','Known scheduled time'],['schedule_days','Roster days'],['planned_unknown_days','Unresolved leave days'],['leave_days','Leave dates'],['off_days','Off dates'],['adherence_pct','Login adherence %',1],['adherence_days','Verified shift days'],['late_days','Late dates']],d.agents.map(a=>({...a,calls:d.voice_days?a.calls:null,chats:d.chat_days?a.chats:null,recorded_hours:d.coverage.some(x=>x.aux)?a.recorded_seconds/3600:null,planned_hours:a.schedule_days?a.planned_minutes/60:null,leave_days:a.schedule_days?a.leave_days:null,off_days:a.schedule_days?a.off_days:null})));
}
 if(name==='live')renderLive(d.live);if(name==='outbound')window.PulseOutbound?.load();
 $('sharing-preview').textContent=d.sharing_preview||'Report preview is being prepared.';window.PulseSharing?.updateCrm(d.crm);
}
const iso=d=>d.toISOString().slice(0,10), dayDate=s=>new Date(s+'T12:00:00Z');
function monthLabel(m){return dayDate(m+'-01').toLocaleDateString('en-GB',{month:'long',year:'numeric',timeZone:'UTC'});}
function moveMonth(m,n){const d=dayDate(m+'-01');d.setUTCMonth(d.getUTCMonth()+n);return iso(d).slice(0,7);}
function allDates(a,b){const days=[];for(let d=dayDate(a);iso(d)<=b;d.setUTCDate(d.getUTCDate()+1))days.push(iso(d));return days;}
function calendarDays(month){const d=dayDate(month+'-01'),last=dayDate(moveMonth(month,1)+'-01');last.setUTCDate(0);const count=Math.ceil((d.getUTCDay()+last.getUTCDate())/7)*7;d.setUTCDate(d.getUTCDate()-d.getUTCDay());return Array.from({length:count},()=>{const s=iso(d);d.setUTCDate(d.getUTCDate()+1);return s;});}
function weekdayHeader(root){for(const name of ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'])root.append(el('span',name,'weekday'));}
function updateRange(){ $('range-field').textContent=dayDate(periodStart).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})+' – '+dayDate(periodEnd).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})+' ▾';}
function setPeriod(a,b){if(!/^\d{4}-\d{2}-\d{2}$/.test(a)||!/^\d{4}-\d{2}-\d{2}$/.test(b))return;if(a>b)[a,b]=[b,a];if(allDates(a,b).length>366){$('range-hint').textContent='Choose up to 366 days.';return;}periodStart=a;periodEnd=b;focusDays=null;rangeAnchor=null;scheduleMonth=a.slice(0,7);scheduleData=null;updateRange();closeRange();renderFocus();load();}
function closeRange(){ $('range-popup').hidden=true;$('range-field').setAttribute('aria-expanded','false');rangeAnchor=null;}
function drawRange(){ $('range-month').textContent=monthLabel(rangeMonth);const root=$('range-calendar');root.replaceChildren();weekdayHeader(root);for(const day of calendarDays(rangeMonth)){const selected=rangeAnchor?day===rangeAnchor:day>=periodStart&&day<=periodEnd;const b=el('button',String(Number(day.slice(-2))),'calendar-day'+(day.slice(0,7)!==rangeMonth?' muted':'')+(selected?' selected':'')+(day===today?' today':''));const evidence=window.PulseDateRange?.evidence(day)||{known:false,available:true};b.disabled=day>today||(evidence.known&&!evidence.available);b.classList.toggle('partial',!!evidence.partial);b.title=evidence.label||'Coverage not verified';b.setAttribute('aria-label','Choose '+day+' · '+(evidence.label||'Coverage not verified'));b.setAttribute('aria-pressed',selected);b.onclick=()=>{if(rangeAnchor)setPeriod(rangeAnchor,day);else{rangeAnchor=day;$('range-hint').textContent='Start: '+day+'. Now choose the end date.';drawRange();}};root.append(b);}}
function selectDay(day){if($('multi-day').checked){if(!focusDays)focusDays=new Set();if(focusDays.has(day))focusDays.delete(day);else focusDays.add(day);if(!focusDays.size)focusDays=null;}else focusDays=new Set([day]);renderFocus();load();}
function renderFocus(){if(!periodStart)return;$('reset-focus').hidden=!focusDays;$('focus-title').textContent=focusDays?([...focusDays].length===1?'Day focus · '+[...focusDays][0]:focusDays.size+' selected days'):'Full period overview';const root=$('focus-calendar');root.replaceChildren();const covered=new Map((lastData?.coverage||[]).map(r=>[r.date,r]));let month=periodStart.slice(0,7),months=0;while(month<=periodEnd.slice(0,7)){const box=el('div',undefined,'focus-month');box.append(el('strong',monthLabel(month)));const grid=el('div',undefined,'calendar-picker');weekdayHeader(grid);for(const day of calendarDays(month)){const inMonth=day.slice(0,7)===month,enabled=inMonth&&day>=periodStart&&day<=periodEnd;const b=el('button',inMonth?String(Number(day.slice(-2))):'','calendar-day'+(enabled?'':' muted')+(focusDays?.has(day)?' selected':'')+(day===today?' today':''));b.disabled=!enabled;b.setAttribute('aria-label','Focus '+day);b.setAttribute('aria-pressed',!!focusDays?.has(day));if(enabled){const c=covered.get(day),evidence=window.PulseDateRange?.evidence(day)||{known:false,available:true};if(evidence.known&&!evidence.available){b.disabled=true;b.classList.add('no-data');}b.title=day+(c?' · Voice '+(c.voice?'collected':'missing')+' · Chat '+(c.chat?'collected':'missing'):'');b.onclick=()=>selectDay(day);}grid.append(b);}box.append(grid);root.append(box);month=moveMonth(month,1);months++;}root.classList.toggle('many-months',months>3);}
function switchView(name){hideChartTip();if(name==='podium')renderedViews.delete('podium');if(!['analytics','crm','team','shifts','live','podium','outbound','connections','performance'].includes(name))name='analytics';for(const panel of document.querySelectorAll('.view-panel'))panel.hidden=panel.id!==(name==='analytics'?'analytics-panel':name==='outbound'?'outbound-panel':name==='connections'?'connections-panel':name);activeView=name;document.body.dataset.view=name;window.dispatchEvent(new Event('pulse:view'));for(const tab of document.querySelectorAll('[role=tab][data-view]')){const selected=tab.dataset.view===name;tab.setAttribute('aria-selected',selected);tab.tabIndex=selected?0:-1;tab.id='tab-'+tab.dataset.view;const panel=$(tab.getAttribute('aria-controls'));if(panel){panel.setAttribute('aria-labelledby',tab.id);panel.tabIndex=0;}}renderReportView(name);if(name==='outbound')window.PulseOutbound?.load();if(name==='connections'){if(cloudManualMode)window.PulseConnections?.start();else location.assign('/connections');}if(name==='live')window.PulseWhatsApp?.start();if(name==='performance')window.PulsePerformance?.start();if(name==='crm'){loadFairPlay();refreshCrmSnapshot();}$('focus-area').hidden=!['analytics','team'].includes(name);if(name==='shifts')loadSchedule();}
function clock(m){if(m===null||m===undefined)return '—';return String(Math.floor(m/60)%24).padStart(2,'0')+':'+String(Math.round(m%60)).padStart(2,'0')+(m>=1440?' +1d':'');}
function shiftWindow(s){return s.intervals.map(([a,b])=>clock(a)+'–'+clock(b)).join(' / ')||'—';}
let scheduleDayData=null,scheduleDayRequest=0,selectedActivity=null,scheduleDaySignature='',showOutsideShift=false,timelineHour=120;
function time12(m){if(m===null||m===undefined)return '—';const whole=Math.round(m),h=Math.floor(whole/60)%24,mm=whole%60;return (h%12||12)+(mm?':'+String(mm).padStart(2,'0'):'')+(h<12?'AM':'PM')+(whole>=1440?' +1d':'');}
function shiftSpan(s){const v=s.intervals||[];return v.length?time12(v[0][0])+' – '+time12(v[v.length-1][1]):s.leave_recorded?(s.leave_code||'Leave'):['OffDay','RestDay','Holiday'].includes(s.day_type)?'Off':'No shift available';}
let selectedScheduleAgents=null;try{const saved=JSON.parse(sessionStorage.getItem('pulse-schedule-agents'));if(Array.isArray(saved)&&saved.every(n=>typeof n==='string'))selectedScheduleAgents=new Set(saved);}catch{}
function scheduleNames(){return (scheduleData?.agents||[]).filter(n=>selectedScheduleAgents===null||selectedScheduleAgents.has(n));}
function chooseScheduleAgents(names){selectedScheduleAgents=new Set(names);try{sessionStorage.setItem('pulse-schedule-agents',JSON.stringify(names));}catch{}$('schedule-agent').value=names.length===1?names[0]:'all';paintScheduleSelection();renderSchedule();scheduleDaySignature='';if(scheduleDayData)renderScheduleDay();}
function paintScheduleSelection(){const root=$('agent-checkboxes');if(!root)return;const names=scheduleNames();root.replaceChildren();for(const name of scheduleData?.agents||[]){const label=el('label',undefined,'agent-check'),input=el('input');input.type='checkbox';input.checked=names.includes(name);input.onchange=()=>{const next=new Set(scheduleNames());if(input.checked)next.add(name);else next.delete(name);chooseScheduleAgents([...next]);};label.append(input,document.createTextNode(name));root.append(label);}$('schedule-selection-count').textContent=names.length+' of '+(scheduleData?.agents.length||0)+' agents selected'+(names.length>1?' · comparing side by side':'');}
$('schedule-select-all').onclick=()=>chooseScheduleAgents(scheduleData?.agents||[]);
$('schedule-clear').onclick=()=>chooseScheduleAgents([]);
function scheduleRowState(s){return s?.leave_recorded?'leave':s&&['OffDay','RestDay','Holiday'].includes(s.day_type)?'off':s?.adjusted_adherence_pct!==null&&s?.adjusted_adherence_pct!==undefined?(s.adjusted_adherence_pct>=99.5?'good':'warn'):'unknown';}
function renderSchedule(){
    if(!scheduleData)return;
    $('schedule-month').textContent=monthLabel(scheduleMonth);
    $('schedule-note').textContent=scheduleData.state==='available'?'GreytHR roster · Synced '+new Date(scheduleData.collected_at).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai. Click a day for the activity timeline and supervisor review.':'No roster collected for this month. Collected AUX activity can still be inspected; adherence is unscored.';
    const names=scheduleNames(),all=names.length>1,root=$('roster-calendar');root.replaceChildren();if(!names.length){root.append(el('p','Select one or more agents above to view their schedule.','selection-empty'));return;}root.classList.toggle('team-roster',all);weekdayHeader(root);
    for(const day of calendarDays(scheduleMonth)){
        const inMonth=day.slice(0,7)===scheduleMonth,rows=scheduleData.days.filter(r=>r.date===day&&names.includes(r.name));
        const s=rows[0],cell=el('button',undefined,'roster-day '+(!inMonth?'outside':all?'team-cell':scheduleRowState(s))+(day===today?' today':'')+(day===selectedScheduleDay?' selected-roster':''));
        cell.dataset.dateLabel=dayDate(day).toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short',timeZone:'UTC'});cell.disabled=!inMonth;cell.setAttribute('aria-label','Inspect '+day+(all?' · Comparing '+names.join(', '):s?' · '+s.name+' · '+shiftSpan(s):' · '+names[0]));
        cell.append(el('span',String(Number(day.slice(-2))),'roster-date'));
        if(inMonth&&all){for(const name of names){const r=rows.find(x=>x.name===name),line=el('span',undefined,'team-roster-line '+scheduleRowState(r));line.append(el('b',name.split(' ')[0]),el('small',r?shiftSpan(r):'No roster'));cell.append(line);}}
        else if(inMonth){cell.append(el('b',s?shiftSpan(s)+(s.supervisor_override?' · Override':''):'No roster'));if(s){const score=s.adjusted_adherence_pct;cell.append(el('span',s.attendance_state==='Upcoming'?'Upcoming':s.attendance_state.startsWith('Today')?'Today · collecting':score!==null&&score!==undefined?f(score,0)+'% adjusted adherence':s.attendance_state,'roster-evidence'));}}
        if(inMonth)cell.onclick=()=>showScheduleDay({date:day});root.append(cell);
    }
}
async function loadSchedule(refreshDay=true){
    try{const month=scheduleMonth,data=await api('/api/schedules?month='+month);if(month!==scheduleMonth)return;scheduleData=data;
        const select=$('schedule-agent'),name=select.value||'all';if(JSON.stringify(data.agents)!==select.dataset.roster){select.replaceChildren();select.dataset.roster=JSON.stringify(data.agents);const opt=el('option','All reporting agents · '+data.agents.length);opt.value='all';select.append(opt);for(const a of data.agents){const o=el('option',a);o.value=a;select.append(o);}select.value=data.agents.includes(name)||name==='all'?name:data.agents[0];}
        paintScheduleSelection();renderSchedule();if(selectedScheduleDay&&refreshDay)await loadScheduleDay(false);
    }catch(e){$('schedule-note').textContent=e.message;}
}
function showScheduleDay(s){selectedScheduleDay=s.date;selectedActivity=null;scheduleDayData=null;scheduleDaySignature='';renderSchedule();loadScheduleDay(true);}
async function loadScheduleDay(visible=true){
    if(!selectedScheduleDay||auxSaving)return;const request=++scheduleDayRequest,day=selectedScheduleDay;
    if(visible)$('schedule-detail').replaceChildren(el('h3','Day activity · '+day),el('p','Loading collected AUX activities…','note'));
    try{const data=await api('/api/schedules/day?date='+day);if(request!==scheduleDayRequest||selectedScheduleDay!==day)return;
        scheduleDayData=data;const signature=JSON.stringify([data,scheduleNames(),showOutsideShift]);
        if(signature!==scheduleDaySignature){scheduleDaySignature=signature;renderScheduleDay();if(visible)$('schedule-detail').scrollIntoView({block:'start'});}
    }catch(e){if(request===scheduleDayRequest)$('schedule-detail').replaceChildren(el('p',e.message,'error'));}
}
function dayVisibleEvents(){
    const names=scheduleNames(),plans=new Map(scheduleDayData.agents.map(a=>[a.name,a.intervals]));
    return scheduleDayData.events.filter(e=>names.includes(e.name)&&(showOutsideShift||e.within_shift||!plans.get(e.name)?.length)&&auxEventVisible(e));
}
function reviewButtons(id,decision,overlap=false){
    const group=el('div',undefined,'review-actions');
    for(const [value,label]of [['approved',overlap?'Approve overlap':'Approve exception'],['unauthorized','Mark unauthorized'],['clear','Clear decision']]){
        if(value==='clear'&&decision==='unreviewed'||value===decision)continue;
        const button=el('button',label,value==='approved'?'approve-action':'');button.onclick=()=>applyAuxReviews([id],value);group.append(button);
    }return group;
}
function inspectActivity(event,scroll=false){
    selectedActivity=event.id;const root=$('activity-inspector');if(!root)return;root.replaceChildren(el('h4',event.name),el('h3',event.label),el('p',time12(event.start)+' – '+time12(event.end)),el('p','Reported duration '+duration(event.recorded_seconds)+' · '+event.source_rows+' source '+(event.source_rows===1?'row':'rows')),el('p',event.status,'activity-status '+(event.flagged_minutes>0?'flagged':'')));
    if(event.limit_minutes!==null&&event.limit_minutes!==undefined)root.append(el('p','Allowance '+duration(event.limit_minutes,'minutes')+' per continuous activity','note'));
    if(event.issues.length){const list=el('ul');event.issues.forEach(i=>list.append(el('li',i)));root.append(list);}
    if(event.reviewed_at)root.append(el('p','Supervisor decision saved '+new Date(event.reviewed_at).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai','note'));
    if(event.reviewable)root.append(reviewButtons(event.id,event.decision));
    if(['Inbound Call','Outbound Call'].includes(event.activity))renderCallNumber(root,event);
    root.append(el('p','Supervisor decisions are saved to this Pulse workspace. Ready and call tracks may overlap. Source timestamps have minute precision; reported durations retain seconds.','note'));const back=el('button','Back to timeline');back.onclick=()=>root.closest('.schedule-detail').querySelector('.timeline-controls').scrollIntoView({block:'start'});root.append(back);if(scroll)root.scrollIntoView({block:'nearest'});
}
function groupAuxActivity(events,names){return names.map(name=>{const activity=new Map(),agentEvents=events.filter(e=>e.name===name);for(const event of agentEvents){const row=activity.get(event.label)||{label:event.label,rows:0,duration_seconds:0};row.rows+=event.source_rows;row.duration_seconds+=event.recorded_seconds;activity.set(event.label,row);}return {name,intervals:agentEvents.length,rows:agentEvents.reduce((n,e)=>n+e.source_rows,0),activities:[...activity.values()]};});}
window.PulseAuxTotals={group:groupAuxActivity};
function scopedSummary(rows){const valid=rows.filter(r=>r.adjusted_adherence_pct!==null),planned=valid.reduce((n,r)=>n+r.planned_minutes,0),covered=valid.reduce((n,r)=>n+r.adherence_minutes,0),bad=valid.reduce((n,r)=>n+r.unapproved_minutes,0);return {login:planned?covered/planned*100:null,adjusted:planned?(covered-bad)/planned*100:null,bad:valid.length?bad:null};}
function renderScheduleDay(){
    if(!scheduleDayData)return;const position=auxViewState();syncAuxSelection();hideAuxHover();hideChartTip();const data=scheduleDayData,names=scheduleNames(),rows=data.agents.filter(r=>names.includes(r.name)),events=dayVisibleEvents(),overlaps=data.overlaps.filter(w=>w.names.some(n=>names.includes(n))),root=$('schedule-detail');
    if(!names.length){root.replaceChildren(el('p','Select agents above to compare this day’s adherence and activity.','selection-empty'));return;}const activityOpen=root.querySelector('#activity-log')?.open||false,totalsOpen=root.querySelector('#activity-totals')?.parentElement.open||false;root.replaceChildren();
    const nav=el('div',undefined,'day-navigation'),previous=el('button','‹ Previous day'),next=el('button','Next day ›');previous.onclick=()=>moveScheduleDay(-1);next.onclick=()=>moveScheduleDay(1);nav.append(previous,el('h3',dayDate(data.date).toLocaleDateString('en-GB',{weekday:'long',day:'numeric',month:'long',year:'numeric',timeZone:'UTC'})+' · '+(names.length>1?'All reporting agents · '+names.length:names[0])),next);root.append(nav);
    root.append(el('p','Dubai time · '+(data.state==='available'?'Collected AUX activity':'AUX report missing')+' · '+(data.historical?'Completed day':'Current/upcoming date: scores unavailable'),'note'));
    if(typeof renderSupervisor==='function')renderSupervisor(root,data.supervisor);
    const summary=scopedSummary(rows),metrics=el('div',undefined,'metrics day-metrics');metrics.id='shift-day-kpis';root.append(metrics);
    cards('shift-day-kpis',[['Login coverage',f(summary.login,1)+(summary.login===null?'':'%'),'Verified presence during planned work'],['Adjusted adherence',f(summary.adjusted,1)+(summary.adjusted===null?'':'%'),'Unapproved time deducted'],['Unapproved time',duration(summary.bad,'minutes'),'Counted once within logged-in scheduled time'],['Awaiting your approval',data.state==='available'?f(rows.reduce((n,r)=>n+(r.pending_approvals||0),0)):'—','Personal · Chats · Training · Coaching']]);
    const tableHolder=el('div',undefined,'table-scroll day-summary');tableHolder.id='shift-day-table';root.append(tableHolder);
    table('shift-day-table',[['name','Qualifier'],['planned_shift','Planned shift'],['actual_login','Actual login'],['adherence_pct','Login coverage %',1],['adjusted_adherence_pct','Adjusted adherence %',1],['compliance_pct','Compliance %',1],['call_activities','AUX call activities'],['break_minutes','Break time'],['pending_approvals','Needs approval'],['unapproved_minutes','Unapproved time']],rows.map(r=>({...r,planned_shift:shiftSpan(r),actual_login:clock(r.actual_first)+' → '+clock(r.actual_last)})));
    const tools=el('div',undefined,'timeline-controls'),outside=el('label',undefined,'check-label'),check=el('input');check.type='checkbox';check.checked=showOutsideShift;check.onchange=()=>{showOutsideShift=check.checked;renderScheduleDay();};outside.append(check,document.createTextNode('Include activity outside the shift'));
    const viewLabel=el('p',names.length+' selected · change checkboxes above','schedule-comparison-note');const scaleLabel=el('label','Scale'),scale=el('select');scale.setAttribute('aria-label','Timeline scale');for(const [v,label]of [[72,'Compact'],[120,'Normal'],[240,'Detailed']]){const option=el('option',label);option.value=String(v);scale.append(option);}scale.value=String(timelineHour);scale.onchange=()=>{timelineHour=Number(scale.value);renderScheduleDay();};scaleLabel.append(scale);tools.append(el('h3','Shift activity timeline'),viewLabel,scaleLabel,outside);root.append(tools);
    const legend=el('div',undefined,'calendar-legend timeline-legend');for(const [cls,label]of [['ready','Ready'],['call','Calls'],['break','Break / lunch / prayer / personal'],['aux','Other AUX'],['flagged','Unapproved / rule exception']])legend.append(el('span',label,cls));root.append(legend,auxToolbar(),el('p','Hover or focus an AUX for quick authorization. Use Select AUXs to drag a selection. Call numbers appear in supervisor activity details.','note'));
    const layout=el('div',undefined,'timeline-layout'),scroll=el('div',undefined,'timeline-scroll'),inspector=el('aside',undefined,'activity-inspector');inspector.id='activity-inspector';inspector.append(el('h3','Activity details'),el('p','Select a block or an activity row to inspect it and review exceptions.','note'));layout.classList.toggle('team-timeline',rows.length>1);layout.append(scroll,inspector);root.append(layout);drawShiftTimeline(scroll,rows,events);
    const overlapBox=el('section',undefined,'overlap-review');overlapBox.append(el('h3','Break overlap review'),el('p','Only one qualifier may be on break at once. Personal counts as a break; Chats, Training and Coaching require approval separately. Without a break schedule, overlap penalties affect the later starter. Equal-minute starts need supervisor review. A valid scheduled break is automatically authorized.','note'));
    if(!overlaps.length)overlapBox.append(el('p',data.state==='available'?'No overlapping breaks observed within known scheduled windows.':'Break overlap checks await the AUX report.','note'));
    else for(const w of overlaps){const row=el('div',undefined,'overlap-row '+(w.decision==='approved'?'approved':'flagged'));row.append(el('strong',time12(w.start)+' – '+time12(w.end)+' · '+duration(w.minutes,'minutes')),el('span',w.names.join(' + ')),el('small',w.decision==='approved'?'Supervisor-approved overlap':'Unapproved overlap · '+w.names.length+' qualifiers'),reviewButtons(w.id,w.decision,true));overlapBox.append(row);}root.append(overlapBox);
    const totalsBox=el('details'),totalsHolder=el('div',undefined,'agent-activity-totals');totalsHolder.id='activity-totals';totalsBox.open=totalsOpen;totalsBox.append(el('summary','AUX activity totals · by agent'),el('p','Each agent’s reported durations are separate. Calls and Ready records can overlap; activity totals must not be added together. Duration format: hh:mm:ss.','note'),totalsHolder);root.append(totalsBox);
    groupAuxActivity(events,names).forEach((group,index)=>{const section=el('section',undefined,'agent-activity-group'),heading=el('h4',group.name),holder=el('div',undefined,'table-scroll');holder.id='agent-activity-totals-'+index;section.append(heading,el('p',group.intervals+' visible intervals · '+group.rows+' source rows','note'),holder);totalsHolder.append(section);if(group.activities.length)table(holder.id,[['label','Activity'],['rows','Source rows'],['reported_duration','Reported duration']],group.activities.map(row=>({...row,reported_duration:duration(row.duration_seconds)})));else holder.append(el('p',data.state==='available'?'No activity intervals in this view.':'AUX evidence has not been collected for this date.','selection-empty'));});
    const log=el('details');log.id='activity-log';log.open=activityOpen||window.matchMedia('(max-width:600px)').matches;log.append(el('summary','All AUX activities · '+events.length+' intervals'));const logHolder=el('div',undefined,'table-scroll activity-log');log.append(logHolder);const t=el('table'),thead=el('thead'),head=el('tr');for(const h of ['Agent','Start','End','Activity','Reported duration','Review status'])head.append(el('th',h));thead.append(head);t.append(thead);const tbody=el('tbody');for(const e of events){const tr=el('tr');tr.append(el('td',e.name),el('td',time12(e.start)),el('td',time12(e.end)));const td=el('td'),b=el('button',e.label,'date-link');b.setAttribute('aria-label',e.name+' · '+e.label+' · '+time12(e.start)+' · '+e.status);b.onclick=()=>inspectActivity(e,true);td.append(b);tr.append(td,el('td',duration(e.recorded_seconds)),el('td',e.status));tbody.append(tr);}t.append(tbody);logHolder.append(t);root.append(log);
    const notes=el('details'),list=el('ul');notes.append(el('summary','Scoring rules and source precision'),list);data.notes.forEach(n=>list.append(el('li',n)));root.append(notes);
    if(selectedActivity){const e=events.find(e=>e.id===selectedActivity);if(e)inspectActivity(e);else selectedActivity=null;}
    restoreAuxView(position);paintAuxSelection();
}
function drawShiftTimeline(root,rows,events){
    const points=rows.flatMap(r=>(r.intervals||[]).flat()).concat(events.flatMap(e=>[e.start,e.end]));
    const start=Math.max(0,Math.floor(Math.min(...points,480)/60)*60),end=Math.min(2880,Math.ceil(Math.max(...points,1080)/60)*60),hour=timelineHour,height=(end-start)/60*hour;
    const grid=el('div',undefined,'shift-time-grid'),minimum=rows.length>1?125:180;grid.style.gridTemplateColumns='54px repeat('+rows.length+',minmax('+minimum+'px,1fr))';grid.style.minWidth=(54+rows.length*minimum)+'px';grid.style.setProperty('--hour-height',hour+'px');
    const axis=el('div',undefined,'timeline-axis'),axisHeader=el('div','Dubai','timeline-column-head'),axisBody=el('div',undefined,'timeline-axis-body');axisBody.style.height=height+'px';for(let m=start;m<=end;m+=60){const tick=el('span',time12(m));tick.style.top=(m-start)/60*hour+'px';axisBody.append(tick);}axis.append(axisHeader,axisBody);grid.append(axis);
    for(const row of rows){
        const column=el('div',undefined,'timeline-agent'),header=el('div',undefined,'timeline-column-head'),name=el('button',row.name,'timeline-agent-name');name.onclick=()=>chooseScheduleAgents([row.name]);header.append(name,el('small',shiftSpan(row)),el('div','AUX states                       Calls','track-labels'));
        const body=el('div',undefined,'timeline-body');body.style.height=height+'px';
        for(const [a,b]of row.intervals||[]){const planned=el('div',undefined,'planned-block');planned.style.top=(Math.max(a,start)-start)/60*hour+'px';planned.style.height=(Math.min(b,end)-Math.max(a,start))/60*hour+'px';planned.title='Planned '+time12(a)+' – '+time12(b);body.append(planned);}
        for(const callTrack of [false,true]){
            const selected=events.filter(e=>e.name===row.name&&(e.kind==='call')===callTrack),occupied=[];
            for(const e of selected){let parts=[[e.start,e.end]];if(!showOutsideShift&&row.intervals?.length){parts=parts.flatMap(([a,b])=>row.intervals.map(([x,y])=>[Math.max(a,x),Math.min(b,y)]).filter(([a,b])=>b>a||(a===b&&a===e.start&&e.end===e.start)));}
                for(const [a,b]of parts){if(b<start||a>end)continue;let lane=occupied.findIndex(v=>v<=a);if(lane<0)lane=occupied.length;occupied[lane]=Math.max(a+1,b);const block=el('button',undefined,'activity-block '+(callTrack?'call':e.activity==='Ready'?'ready':e.kind==='break'?'break':'aux')+(e.flagged_minutes>0?' flagged':'')+(e.decision==='approved'?' approved':''));block.style.top=(Math.max(a,start)-start)/60*hour+'px';block.style.height=Math.max(6,(Math.min(b,end)-Math.max(a,start))/60*hour)+'px';block.style.left=(callTrack?68:3)+(lane%3)*(callTrack?8:9)+'%';block.style.width=(callTrack?29:62)-Math.min(lane,2)*(callTrack?8:9)+'%';
                    const h=(b-a)/60*hour;if(h>=22)block.append(el('b',e.label));if(h>=42)block.append(el('small',time12(a)+' – '+time12(b)));
                    inspectChart(block,e.name+' · '+e.label,[['Start / end',time12(e.start)+' – '+time12(e.end)],['Reported duration',duration(e.recorded_seconds)],['Within scheduled windows',duration(e.shift_minutes,'minutes')],['Review',e.status],['Flagged scheduled time',duration(e.flagged_minutes,'minutes')]]);bindAuxBlock(block,e);body.append(block);
                }
            }
        }column.append(header,body);grid.append(column);
    }root.append(grid);bindAuxDrag(root);paintAuxSelection();
}
async function moveScheduleDay(n){const d=dayDate(selectedScheduleDay);d.setUTCDate(d.getUTCDate()+n);selectedScheduleDay=iso(d);selectedActivity=null;scheduleDaySignature='';if(selectedScheduleDay.slice(0,7)!==scheduleMonth){scheduleMonth=selectedScheduleDay.slice(0,7);scheduleData=null;await loadSchedule();}else{renderSchedule();await loadScheduleDay(true);}}
$('schedule-agent').onchange=()=>chooseScheduleAgents($('schedule-agent').value==='all'?scheduleData?.agents||[]:[$('schedule-agent').value]);
$('schedule-prev').onclick=()=>{scheduleMonth=moveMonth(scheduleMonth,-1);selectedScheduleDay=null;scheduleDayData=null;$('schedule-detail').replaceChildren();loadSchedule();};
$('schedule-next').onclick=()=>{scheduleMonth=moveMonth(scheduleMonth,1);selectedScheduleDay=null;scheduleDayData=null;$('schedule-detail').replaceChildren();loadSchedule();};

$('range-field').onclick=()=>{if(!$('range-popup').hidden){closeRange();return;}rangeMonth=periodStart.slice(0,7);rangeAnchor=null;$('range-hint').textContent='Choose a start date, then an end date.';$('range-popup').hidden=false;$('range-field').setAttribute('aria-expanded','true');drawRange();};
$('range-prev').onclick=()=>{rangeMonth=moveMonth(rangeMonth,-1);drawRange();};$('range-next').onclick=()=>{rangeMonth=moveMonth(rangeMonth,1);drawRange();};$('range-close').onclick=closeRange;
$('range-mtd').onclick=()=>{const d=dayDate(today);d.setUTCDate(d.getUTCDate()-1);const end=iso(d);setPeriod(end.slice(0,8)+'01',end);};
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeRange();});document.addEventListener('click',e=>{if(!e.composedPath().some(n=>n.classList?.contains('range-wrap')))closeRange();});
$('reset-focus').onclick=()=>{focusDays=null;renderFocus();load();};$('multi-day').onchange=()=>{};
document.querySelector('.tabs').addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)||!event.target.matches('[role=tab]'))return;const tabs=[...document.querySelectorAll('[role=tab][data-view]')],i=tabs.indexOf(event.target),next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(i+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;event.preventDefault();tabs[next].click();tabs[next].focus({preventScroll:true});});
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>{history.replaceState(null,'','#'+b.dataset.view);switchView(b.dataset.view);window.scrollTo(0,0);});window.addEventListener('hashchange',()=>switchView(location.hash.slice(1)));
$('refresh').onclick=async()=>{if(cloudManualMode){history.replaceState(null,'','?from='+periodStart+'&to='+periodEnd+'#connections');switchView('connections');return;}try{csrf=(await api('/api/bootstrap')).csrf;const s=await api('/api/connections');for(const[p,v]of Object.entries(s.sources))if(v.saved&&!v.busy)await api('/api/connections',{provider:p,action:'collect',from:periodStart,to:periodEnd});scheduleData=null;await load();}catch(e){$('error').hidden=false;$('error').textContent=e.message;}};
(async()=>{if(document.readyState==='loading')await new Promise(resolve=>document.addEventListener('DOMContentLoaded',resolve,{once:true}));const b=await api('/api/bootstrap');csrf=b.csrf;today=b.today;cloudManualMode=b.mode==='cloud-manual';if(cloudManualMode){$('refresh').textContent='Collect reports';const button=el('button','Refresh live now','primary');button.onclick=async()=>{button.disabled=true;button.textContent='Refreshing queues…';$('live-state').textContent='Checking voice and chat providers…';try{const result=await api('/api/live',{});renderLive(result.live);}catch(e){$('error').hidden=false;$('error').textContent=e.message;}finally{button.disabled=false;button.textContent='Refresh live now';}};$('live-note').before(button);}const d=dayDate(today);d.setUTCDate(d.getUTCDate()-1);periodEnd=iso(d);periodStart=periodEnd.slice(0,8)+'01';scheduleMonth=periodStart.slice(0,7);updateRange();window.PulseDateRange?.load().then(()=>{if(!$('range-popup').hidden)drawRange();renderFocus();});switchView(location.hash.slice(1));await load();if(!cloudManualMode)setInterval(()=>{load();if(!$('shifts').hidden)loadSchedule();},10000);})().catch(e=>{$('error').hidden=false;$('error').textContent=e.message;});

function renderQualification(q){$('qualification-note').textContent=q?.note||'Zoho lead activity has not been collected.';if(q?.state==='available')$('qualification-note').textContent+=' Snapshot '+new Date(q.as_of).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai · '+q.covered_days+'/'+q.requested_days+' focused dates covered.';cards('qualification-kpis',[['Possible qualification calls',f(q?.matched_calls),'Number + qualifier + lead edit within 15 min'],['Matched leads',f(q?.matched_leads),'Unambiguous lead records'],['Attributed outbound',f(q?.attributed_outbound),f(q?.outbound_calls)+' collected outbound attempts'],['Latest lead edits',f(q?.lead_edits),'Latest edit only; not complete action history']]);table('qualification-table',[['name','Qualifier'],['matched_calls','Possible linked outbound']],q?.agents||[]);}

function renderLive(value){
 const live=value||{state:'not_connected'},bp=live.brightpattern||{},root=$('live-content');
 const servicesOpen=!!root.querySelector('details')?.open;
 $('live-state').textContent='Voice: '+(bp.state||'not connected').replaceAll('_',' ')+' · Chats: '+(live.state||'not connected').replaceAll('_',' ');
 $('live-note').textContent=live.manual?'Current queues and agent states · independent of report dates. Refresh opens a short connection to each provider, saves the snapshot and closes it.':'Current queues and agent states · independent of report dates.';
 root.replaceChildren();
 function provider(title,message,stamp){const section=el('section',undefined,'live-provider');section.append(el('h3',title),el('p',message,'live-status'));if(stamp)section.append(el('p','Snapshot: '+new Date(stamp).toLocaleString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai','note'));root.append(section);return section;}
 function metrics(section,source,definitions){const grid=el('div',undefined,'coverage');for(const [key,label]of definitions)grid.append(el('span',label+': '+f(source?.[key])));section.append(grid);}
 const voice=provider('Voxtron / BrightPattern',bp.message||'Connect BrightPattern, then choose Refresh live now.',bp.received_at);
 if(bp.team)metrics(voice,bp.team,[['agents_logged','Logged in'],['agents_ready','Ready for a call'],['agents_busy','Busy'],['agents_not_ready','Not ready'],['in_calls_handled_per_day','Inbound handled today']]);
 if(bp.totals)metrics(voice,bp.totals,[['in_calls_waiting','Calls waiting'],['in_calls_active_on_agents','Active calls'],['in_calls_in_ivr','In IVR'],['in_callbacks_waiting','Callbacks waiting']]);
 if(bp.agents?.length){voice.append(el('p','Named rows follow the current reporting rosters. Queue totals cover the ARTC team.','note'));const holder=el('div',undefined,'table-scroll');holder.id='live-agents';voice.append(holder);const stateLabels={READY:'Ready',NOT_READY:'Not ready',BUSY:'Busy',LOGGED_OUT:'Logged out',AFTER_CALL_WORK:'After-call work'};table('live-agents',[['name','Agent'],['state','Current state'],['state_duration','Time in state'],['in_voice_handled_per_day','Inbound today'],['out_voice_handled_per_day','Outbound today']],bp.agents.map(a=>({...a,state:stateLabels[a.state]||a.state.replaceAll('_',' ')})));}
 if(bp.services?.length){const details=el('details'),holder=el('div',undefined,'table-scroll');holder.id='live-services';details.open=servicesOpen;details.append(el('summary','Inspect '+bp.services.length+' service queues'),holder);voice.append(details);table('live-services',[['name','Service'],['in_calls_waiting','Waiting'],['in_calls_active_on_agents','Active'],['in_calls_in_ivr','In IVR'],['in_calls_handled_per_day','Handled today'],['out_calls_placed_per_day','Outbound today'],['service_level','SLA %']],bp.services);}

 if(!['snapshot','live'].includes(bp.state)){const link=el('a','Review BrightPattern connection');link.href='/#connections';voice.append(link);}

}

let crmRefreshing=false,crmRefreshAt=0,crmLatest=null;
async function refreshCrmSnapshot(force=false){if(!cloudManualMode||crmRefreshing||(!force&&Date.now()-crmRefreshAt<15000))return;crmRefreshing=true;const status=$('crm-refresh-state'),button=$('crm-refresh');button.disabled=true;status.textContent='Refreshing pending and overdue counts from Zoho…';try{const r=await api('/api/crm/refresh',{});crmLatest=r.crm;if(lastData)lastData.crm=r.crm;renderCrm(r.crm);window.PulseSharing?.updateCrm(r.crm);crmRefreshAt=Date.now();status.textContent='Current Zoho snapshot · refreshed '+new Date().toLocaleTimeString('en-GB',{timeZone:'Asia/Dubai'})+' Dubai';await loadFairPlay();}catch(e){status.textContent='CRM refresh failed: '+e.message+' Previous snapshot retained.';}finally{crmRefreshing=false;button.disabled=false;}}
$('crm-refresh').onclick=()=>refreshCrmSnapshot(true);

window.addEventListener('pulse:source-updated',()=>{scheduleData=null;renderedViews.clear();crmLatest=null;crmRefreshAt=0;if(activeView==='outbound')PulseOutbound.load();load();if(activeView==='crm'){loadFairPlay();refreshCrmSnapshot(true);}});

let rosterMarker=localStorage.getItem('pulse-roster-revision');function rosterChanged(){const current=localStorage.getItem('pulse-roster-revision');if(current!==rosterMarker){rosterMarker=current;scheduleData=null;renderedViews.clear();crmLatest=null;load();loadFairPlay();if(activeView==='outbound')PulseOutbound.load();}}window.addEventListener('storage',e=>{if(e.key==='pulse-roster-revision')rosterChanged();});document.addEventListener('visibilitychange',()=>{if(!document.hidden)rosterChanged();});

function openReportRange(){rangeMonth=periodStart.slice(0,7);rangeAnchor=null;$('range-hint').textContent='Choose a start and end date. Grey dates have no synced reports; gaps remain visible.';$('range-popup').hidden=false;$('range-field').setAttribute('aria-expanded','true');drawRange();$('range-field').scrollIntoView({block:'nearest'});$('range-prev').focus({preventScroll:true});}
