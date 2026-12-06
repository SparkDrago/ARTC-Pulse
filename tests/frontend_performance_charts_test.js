const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

// Run the actual chart renderer with a small DOM surface. This checks evidence
// handling and plotted geometry rather than copying the implementation math.
class Node {
 constructor(tag,text=''){this.tagName=tag;this.attributes={};this.children=[];this._text=String(text);this.className='';this.style={};}
 setAttribute(key,value){this.attributes[key]=String(value);}
 getAttribute(key){return Object.hasOwn(this.attributes,key)?this.attributes[key]:null;}
 append(...nodes){for(const node of nodes){this.children.push(typeof node==='string'?new Node('#text',node):node);}}
 appendChild(node){this.append(node);return node;}
 replaceChildren(...nodes){this.children=[];this._text='';this.append(...nodes);}
 get textContent(){return this._text+this.children.map(node=>node.textContent).join('');}
 set textContent(value){this._text=String(value);this.children=[];}
}
const document={
 readyState:'complete',
 createElement:tag=>new Node(tag),
 createElementNS:(_namespace,tag)=>new Node(tag),
 createTextNode:text=>new Node('#text',text),
 getElementById:()=>null,
 addEventListener(){},
};
const context={document,window:{addEventListener(){}},location:{pathname:'/',search:''},console,URLSearchParams};
vm.createContext(context);
const staticDirectory=path.resolve(__dirname,'../app/static');
for(const name of ['duration.js','performance.js'])vm.runInContext(fs.readFileSync(path.join(staticDirectory,name),'utf8'),context,{filename:name});
const charts=context.window.PulsePerformanceCharts;
assert.ok(charts&&typeof charts.trend==='function','The actual Performance chart renderer must be available');
const walk=node=>[node,...node.children.flatMap(walk)];
const attrs=(node,key)=>node.getAttribute(key);
const marks=(chart,key)=>walk(chart).filter(node=>attrs(node,'data-series')===key&&attrs(node,'data-value')!==null);
const make=(day,metrics={},coverage={})=>({period:'2026-10-'+String(day).padStart(2,'0'),from:'2026-10-'+String(day).padStart(2,'0'),days:1,coverage:{voice:{known:1,requested:1},aux:{known:1,requested:1},login:{known:1,requested:1},schedule:{known:1,requested:1},attribution:{known:1,requested:1},...coverage},...metrics});
const finiteGeometry=chart=>{for(const node of walk(chart))for(const value of Object.values(node.attributes))assert.ok(!/NaN|Infinity|undefined/.test(value),'SVG geometry and accessible attributes must stay finite');};

// A confirmed zero exists at the baseline. Missing evidence must not invent a
// zero-height mark, and a missing direction must not remove another direction.
const sparse=charts.trend([
 make(1,{inbound_calls:0,outbound_calls:null,internal_calls:1}),
 make(2,{inbound_calls:3,outbound_calls:2,internal_calls:null}),
 make(3,{inbound_calls:null,outbound_calls:0,internal_calls:0}),
],'calls');
assert.deepEqual(marks(sparse,'inbound_calls').map(node=>Number(attrs(node,'data-value'))),[0,3]);
assert.deepEqual(marks(sparse,'outbound_calls').map(node=>Number(attrs(node,'data-value'))),[2,0]);
assert.deepEqual(marks(sparse,'internal_calls').map(node=>Number(attrs(node,'data-value'))),[1,0]);
assert.ok(walk(sparse).some(node=>node.tagName==='rect'&&attrs(node,'data-series')==='inbound_calls'),'Call volumes use grouped bars');
finiteGeometry(sparse);

// One ambiguous outbound call in the source day must not turn verified inbound
// and internal evidence into partial evidence as well.
const ambiguous=charts.trend([make(1,{inbound_calls:8,outbound_calls:4,internal_calls:1},{attribution:{known:0,requested:1}})],'calls');
assert.equal(attrs(marks(ambiguous,'inbound_calls')[0],'data-coverage'),'complete');
assert.equal(attrs(marks(ambiguous,'internal_calls')[0],'data-coverage'),'complete');
assert.equal(attrs(marks(ambiguous,'outbound_calls')[0],'data-coverage'),'partial');
const another=charts.trend([make(1,{inbound_calls:8,outbound_calls:4,internal_calls:1},{attribution:{known:0,requested:1}})],'calls');
const patternIds=chart=>walk(chart).filter(node=>node.tagName==='pattern').map(node=>attrs(node,'id'));
assert.ok(patternIds(ambiguous).length,'Partial bars need a visible hatch pattern');
assert.equal(new Set([...patternIds(ambiguous),...patternIds(another)]).size,patternIds(ambiguous).length+patternIds(another).length,'Patterns cannot collide across compared agents');
assert.equal(marks(ambiguous,'outbound_calls')[0].style.fill,'url(#'+patternIds(ambiguous)[1]+')','The partial fill must survive ordinary series CSS rules');

// Sparse daily counts should have unique integer ticks, not repeated rounded
// labels (for example 0, 0, 1, 1, 1). Compare every plotted bar with its chart.
for(const values of [[0],[0,1],[1,2,3]]){
 const chart=charts.trend(values.map((value,i)=>make(i+1,{inbound_calls:value,outbound_calls:null,internal_calls:null})),'calls');
 const plot=walk(chart).find(node=>node.tagName==='svg'),leftTicks=walk(plot).filter(node=>node.tagName==='text'&&attrs(node,'text-anchor')==='end'&&Number(attrs(node,'y'))<260).map(node=>node.textContent).filter(text=>/^\d[\d,]*$/.test(text));
 assert.ok(leftTicks.length>=4,'Counts retain a readable y-axis');
 assert.equal(new Set(leftTicks).size,leftTicks.length,'Count y-axis labels must be distinct');
 assert.ok(leftTicks.every(text=>Number.isInteger(Number(text.replaceAll(',','')))));
 const box=attrs(plot,'viewBox').split(/\s+/).map(Number),height=box[3];
 for(const node of marks(chart,'inbound_calls')){assert.ok(Number(attrs(node,'y'))>=0);assert.ok(Number(attrs(node,'height'))>=0);assert.ok(Number(attrs(node,'y'))+Number(attrs(node,'height'))<=height);}
 finiteGeometry(chart);
}

// A single monthly period should remain a visible, focusable chart. Selection
// of a direction does not change the precise value or expose missing series.
const monthly=charts.trend([{...make(1,{inbound_calls:124,outbound_calls:247,internal_calls:2}),period:'2026-10',from:'2026-10-01',to:'2026-10-27',days:27}],'calls','outbound_calls');
assert.equal(marks(monthly,'outbound_calls').length,1);
assert.equal(marks(monthly,'inbound_calls').length,0);
const focus=marks(monthly,'outbound_calls')[0];
assert.equal(attrs(focus,'tabindex'),'0');
assert.ok(attrs(focus,'aria-label').includes('247'));
assert.equal(typeof focus.onfocus,'function');focus.onfocus();
assert.ok(monthly.textContent.includes('247'));
finiteGeometry(monthly);

// Long ranges get real horizontal chart space rather than compressing hundreds
// of dates into unreadable bars. Intrinsic dimensions retain the SVG ratio.
const longRows=Array.from({length:90},(_,i)=>{const day=new Date(Date.UTC(2026,7,1+i)).toISOString().slice(0,10);return {...make(1,{inbound_calls:i%20,outbound_calls:null,internal_calls:null}),period:day,from:day};});
const longChart=charts.trend(longRows,'calls'),longPlot=walk(longChart).find(node=>node.tagName==='svg');
assert.ok(Number(attrs(longPlot,'width'))>=longRows.length*20);
assert.equal(Number(attrs(longPlot,'height')),300);
assert.ok(parseFloat(longPlot.style.minWidth)>=Number(attrs(longPlot,'width')));
assert.equal(marks(longChart,'inbound_calls').length,90);
finiteGeometry(longChart);

// Always keeping the final date must not crowd the previous scheduled label.
// A 27-day month originally placed 25 Oct and 27 Oct almost on top of each other.
for(const count of [27,90])for(const metric of ['calls','adherence']){
 const rows=Array.from({length:count},(_,i)=>{const day=new Date(Date.UTC(2026,7,1+i)).toISOString().slice(0,10);return {...make(1,{inbound_calls:i%20,outbound_calls:null,internal_calls:null,adherence_pct:90,adjusted_adherence_pct:85}),period:day,from:day};});
 const chart=charts.trend(rows,metric);
 const labels=walk(chart).filter(node=>node.tagName==='text'&&String(attrs(node,'class')||'').split(/\s+/).includes('x'));
 assert.ok(labels.length>=2,'The x-axis keeps the range endpoints');
 for(let i=1;i<labels.length;i++)assert.ok(Number(attrs(labels[i],'x'))-Number(attrs(labels[i-1],'x'))>=60,'Adjacent x-axis labels need readable separation, including the final date');
 assert.equal(labels[0].textContent,rows[0].period.slice(5));
 assert.equal(labels.at(-1).textContent,rows.at(-1).period.slice(5));
}

// Missing evidence interrupts a rate trend; it must not be bridged by a line.
const gaps=charts.trend([
 make(1,{adherence_pct:80,adjusted_adherence_pct:75}),
 make(2,{adherence_pct:null,adjusted_adherence_pct:null}),
 make(3,{adherence_pct:95,adjusted_adherence_pct:92}),
],'adherence');
const dataPaths=walk(gaps).filter(node=>node.tagName==='path'&&String(attrs(node,'class')||'').includes('performance-line'));
assert.equal(dataPaths.length,0,'Separated single observations cannot become a continuous trend');
assert.equal(marks(gaps,'adherence_pct').length,2);
const above=charts.trend([make(1,{adherence_pct:100,adjusted_adherence_pct:null}),make(2,{adherence_pct:125,adjusted_adherence_pct:null})],'adherence');
const aboveMarks=marks(above,'adherence_pct');
assert.ok(Number(attrs(aboveMarks[1],'cy'))<Number(attrs(aboveMarks[0],'cy')),'An observed rate above 100 must not be silently clipped to 100');
finiteGeometry(above);
const missing=charts.trend([make(1,{voice_csat:null,chat_csat:null})],'feedback');
assert.ok(missing.textContent.includes('No verified values'));
assert.equal(walk(missing).filter(node=>node.tagName==='svg').length,0);

// A target comparison must use the same dated duties on both sides. Incidental
// outbound calls on ordinary qualifier days cannot inflate the actual column.
assert.equal(typeof charts.dutyPeriods,'function','Target periods must be prepared from daily duty evidence');
const dutyDay=(day,values={},coverage={})=>({
 date:'2026-10-'+String(day).padStart(2,'0'),
 outbound_shift_calls:50,outbound_target:null,duty:null,target_state:'not_assigned',
 coverage:{voice:true,aux:true,login:true,schedule:true,attribution:true,...coverage},
 ...values,
});
const assigned=(day,actual=40,target=120,coverage={})=>dutyDay(day,{
 outbound_shift_calls:actual,outbound_target:target,duty:{target},target_state:'shortfall',
},coverage);
const october={period:'2026-10',from:'2026-10-01',to:'2026-10-31',days:31,
 outbound_shift_calls:9999,outbound_target:9999,coverage:{}};
const ordinary=Array.from({length:10},(_,i)=>dutyDay(i+1));
const noDuty=charts.dutyPeriods([october],ordinary)[0];
assert.equal(noDuty.duty_chart,true);
assert.equal(noDuty.duty_assigned_dates,0);
assert.equal(noDuty.duty_dates,0);
assert.equal(noDuty.outbound_shift_calls,null,'No duty does not mean zero calls');
assert.equal(noDuty.outbound_target,null,'No duty does not mean a zero target');
const noDutyChart=charts.trend([noDuty],'targets');
assert.ok(noDutyChart.textContent.includes('No outbound duty'));
assert.equal(walk(noDutyChart).filter(node=>node.tagName==='svg').length,0);
const rawNoDuty=charts.trend(ordinary,'targets');
assert.ok(rawNoDuty.textContent.includes('No outbound duty'),'Raw daily rows also need the duty-specific empty state');
assert.equal(marks(rawNoDuty,'outbound_shift_calls').length,0);

const coverDays=ordinary.map((row,i)=>i===3?assigned(4,37):row);
const cover=charts.dutyPeriods([october],coverDays)[0];
assert.equal(cover.duty_assigned_dates,1);
assert.equal(cover.duty_dates,1);
assert.equal(cover.outbound_shift_calls,37,'Nine ordinary outbound days must not enter the duty actual');
assert.equal(cover.outbound_target,120,'Monthly target uses only assigned working dates');
assert.equal(cover.coverage.voice.requested,1,'Duty coverage must not use the entire reporting period as denominator');
const coverChart=charts.trend([cover],'targets');
assert.equal(marks(coverChart,'outbound_shift_calls').length,1);
assert.equal(marks(coverChart,'outbound_target').length,1);
assert.ok([...marks(coverChart,'outbound_shift_calls'),...marks(coverChart,'outbound_target')].every(node=>node.tagName==='rect'),'Both duty series use comparable bars rather than disconnected dots');
finiteGeometry(coverChart);

// Confirmed off/leave is outside the target denominator. An unresolved shift
// stays inside it as missing evidence; it must never become a 0-call failure.
const off=dutyDay(5,{duty:{target:120},target_state:'not_working',outbound_shift_calls:88,outbound_target:120});
const unresolved=assigned(6,null,null,{voice:false,aux:false,login:false,schedule:false,attribution:false});
unresolved.target_state='awaiting_evidence';
const mixed=charts.dutyPeriods([october],[assigned(4,37),off,unresolved])[0];
assert.equal(mixed.duty_assigned_dates,3);
assert.equal(mixed.duty_nonworking_dates,1);
assert.equal(mixed.duty_dates,2);
assert.equal(mixed.outbound_shift_calls,37);
assert.equal(mixed.outbound_target,120);
assert.equal(mixed.coverage.schedule.known,1);
assert.equal(mixed.coverage.schedule.requested,2);
const mixedChart=charts.trend([mixed],'targets');
assert.equal(attrs(marks(mixedChart,'outbound_shift_calls')[0],'data-coverage'),'partial');
assert.equal(attrs(marks(mixedChart,'outbound_target')[0],'data-coverage'),'partial');
finiteGeometry(mixedChart);
const unresolvedOnly=charts.dutyPeriods([october],[unresolved])[0];
assert.equal(unresolvedOnly.outbound_shift_calls,null);
assert.equal(unresolvedOnly.outbound_target,null);
assert.equal(marks(charts.trend([unresolvedOnly],'targets'),'outbound_shift_calls').length,0);
const offOnly=charts.dutyPeriods([october],[off])[0];
assert.equal(offOnly.duty_assigned_dates,1);
assert.equal(offOnly.duty_dates,0);
assert.equal(offOnly.duty_nonworking_dates,1);
assert.equal(offOnly.outbound_shift_calls,null);
assert.equal(offOnly.outbound_target,null);
const offChart=charts.trend([offOnly],'targets');
assert.ok(/off|leave|non.working/i.test(offChart.textContent),'All assigned dates off/leave must be explained');
assert.equal(walk(offChart).filter(node=>node.tagName==='svg').length,0);

// Partial observed calls can be shown without pretending that the target itself
// is unknown. A reviewed zero target is valid and remains a focusable value.
const partial=charts.dutyPeriods([october],[assigned(4,41),assigned(5,30,120,{login:false})])[0];
assert.equal(partial.outbound_shift_calls,71);
assert.equal(partial.outbound_target,240);
const partialChart=charts.trend([partial],'targets');
assert.equal(attrs(marks(partialChart,'outbound_shift_calls')[0],'data-coverage'),'partial');
assert.equal(attrs(marks(partialChart,'outbound_target')[0],'data-coverage'),'complete');
const zeroDuty=charts.dutyPeriods([october],[assigned(4,0,0)])[0];
assert.equal(zeroDuty.outbound_shift_calls,0);
assert.equal(zeroDuty.outbound_target,0);
const zeroChart=charts.trend([zeroDuty],'targets');
assert.equal(attrs(marks(zeroChart,'outbound_target')[0],'data-value'),'0');
assert.equal(attrs(marks(zeroChart,'outbound_shift_calls')[0],'data-value'),'0');
assert.equal(attrs(marks(zeroChart,'outbound_target')[0],'tabindex'),'0');
finiteGeometry(zeroChart);

// Month comparisons keep each month's own duty dates and never borrow a known
// value from another month or from the pre-aggregated generic call totals.
const november={...october,period:'2026-11',from:'2026-11-01',to:'2026-11-30',days:30};
const novemberDuty={...assigned(1,63,90),date:'2026-11-01'};
const monthDuties=charts.dutyPeriods([october,november],[assigned(4,37),novemberDuty]);
assert.equal(monthDuties.length,2);
assert.equal(monthDuties[0].outbound_shift_calls,37);
assert.equal(monthDuties[0].outbound_target,120);
assert.equal(monthDuties[1].outbound_shift_calls,63);
assert.equal(monthDuties[1].outbound_target,90);
console.log('Performance charts: missing/zero evidence, independent coverage, grouped bars, count axes, unique patterns, monthly focus, trend gaps and dated duty target scope passed.');
