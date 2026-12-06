const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const directory=path.resolve(__dirname,'../app/static');
const context={window:{addEventListener(){}},console};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(directory,'duration.js'),'utf8'),context);
const d=context.window.PulseDuration;
assert.equal(d.seconds(0),'00:00:00');
assert.equal(d.seconds(59.6),'00:01:00');
assert.equal(d.minutes(3.18),'00:03:11');
assert.equal(d.minutes(1330.05),'22:10:03');
assert.equal(d.hours(36.5),'36:30:00');
assert.equal(d.seconds(-61),'-00:01:01');
for(const value of [null,undefined,'',NaN,Infinity])assert.equal(d.seconds(value),'—');
assert.equal(d.format(4,'calls/hour'),'—');
assert.equal(d.isDurationUnit('min/hour'),false);

vm.runInContext(fs.readFileSync(path.join(directory,'date-range.js'),'utf8'),context);
const ranges=context.window.PulseDateRange;
assert.equal(ranges.evidence('2026-10-01').known,false);
ranges.setCatalog({dates:[{date:'2026-10-01',voice:true,aux:true,login_logout:true,chat:false},{date:'2026-10-03',chat:true}]});
assert.equal(ranges.evidence('2026-10-01','outbound').partial,false);
assert.equal(ranges.evidence('2026-10-01','qualifiers').partial,true);
assert.equal(ranges.evidence('2026-10-02').available,false);
assert.equal(ranges.evidence('2026-10-03','outbound').available,false);
assert.equal(ranges.evidence('2026-10-03','qualifiers').available,true);

const daily=fs.readFileSync(path.join(directory,'daily.js'),'utf8');
vm.runInContext(daily.slice(daily.indexOf('function shapePreservingPath('),daily.indexOf('function appendTrendSegment(')),context);
const curve=context.window.PulseChartMath.shapePreservingPath;
assert.equal(curve([]),'');
assert.equal(curve([[3,8]]),'M3,8');
// Inspect actual cubic samples, including alternating extrema and flat segments.
for(const values of [[0,100,0,100,0],[4,4,4,4],[1,2,80,81,100],[100,99,20,10,0]]){
 const points=values.map((v,i)=>[i*10,v]),segments=curve(points).split(' C').slice(1);
 assert.equal(segments.length,points.length-1);
 segments.forEach((segment,i)=>{const n=segment.split(',').map(Number),lo=Math.min(values[i],values[i+1]),hi=Math.max(values[i],values[i+1]);for(let j=0;j<=100;j++){const t=j/100,q=1-t,y=q*q*q*values[i]+3*q*q*t*n[1]+3*q*t*t*n[3]+t*t*t*n[5];assert.ok(y>=lo-1e-9&&y<=hi+1e-9,'Curve overshot a measured segment');}});
}
// Missing/null points are segmented by the chart renderers, rather than interpolated.
assert.ok(daily.includes("else if(!hour){appendTrendSegment(root,line,'#26342d',true);line=[];}"));
vm.runInContext(daily.slice(daily.indexOf('function operationsHourRows('),daily.indexOf('function chatTrend(')),context);
const rows=vm.runInContext("operationsHourRows({hourly:Array.from({length:24},(_,hour)=>({hour})),operations_hours:{start:'08:00',end:'18:00'}})",context);
assert.deepEqual(Array.from(rows,row=>row.hour),[8,9,10,11,12,13,14,15,16,17]);
const partial=vm.runInContext("operationsHourRows({hourly:Array.from({length:24},(_,hour)=>({hour})),operations_hours:{start:'08:30',end:'17:30'}})",context);
assert.deepEqual(Array.from(partial,row=>row.hour),[8,9,10,11,12,13,14,15,16,17]);

vm.runInContext(daily.slice(daily.indexOf('function groupAuxActivity('),daily.indexOf('function scopedSummary(')),context);
const totals=context.window.PulseAuxTotals.group([
 {name:'Agent A',label:'Outbound Call',recorded_seconds:61,source_rows:1},
 {name:'Agent B',label:'Outbound Call',recorded_seconds:180,source_rows:2},
 {name:'Agent A',label:'Outbound Call',recorded_seconds:59,source_rows:1},
 {name:'Unselected',label:'Outbound Call',recorded_seconds:9999,source_rows:1},
],['Agent A','Agent B','No evidence']);
assert.equal(totals[0].activities[0].duration_seconds,120);
assert.equal(totals[1].activities[0].duration_seconds,180);
assert.equal(totals[0].activities[0].rows,2);
assert.equal(totals[2].activities.length,0);
console.log('Elapsed duration, source coverage, bounded chart curves, operating hours and per-agent AUX tests passed.');
