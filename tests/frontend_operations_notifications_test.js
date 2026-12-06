const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const directory=path.resolve(__dirname,'../app/static');
const operations=fs.readFileSync(path.join(directory,'operations.js'),'utf8');
const notifications=fs.readFileSync(path.join(directory,'notifications.js'),'utf8');

const normalization={};vm.createContext(normalization);
vm.runInContext(operations.slice(operations.indexOf('function values('),operations.indexOf('function form(')),normalization);
for(const value of ['', ' ', '1.2', '-1', '2001', 'Infinity'])assert.throws(()=>normalization.values({target:value}));
assert.equal(normalization.values({target:'0'}).target,0);
assert.equal(normalization.values({target:'120'}).target,120);
assert.equal(normalization.values({outbound_target:'2000'}).outbound_target,2000);
assert.equal(normalization.values({eligible:'unknown'}).eligible,null);

const fields={n:(tag,text)=>({tag,text,children:[],append(value){this.children.push(value);}})};vm.createContext(fields);
vm.runInContext(operations.slice(operations.indexOf('function field('),operations.indexOf('function values(')),fields);
for(const type of ['time','date','number'])assert.equal(fields.field('Label',type,'field','').children[0].required,true);
assert.equal(fields.field('Target','number','target','120').children[0].step,'1');

const storage={user:{username:'fixture'},stored:'',localStorage:{getItem(){return storage.stored;}}};vm.createContext(storage);
vm.runInContext("const key=kind=>'pulse-alerts:'+user.username+':'+kind;"+notifications.slice(notifications.indexOf('function saved('),notifications.indexOf('function remember(')),storage);
for(const value of ['{}','null','1','"not an array"','invalid JSON']){storage.stored=value;assert.equal(storage.saved('read').length,0);}
storage.stored='["alert-a",null,2,"alert-b"]';assert.deepEqual(Array.from(storage.saved('read')),['alert-a','alert-b']);

function policy(revision,names){return {revision,agents:names.map(name=>({name})),hours:{start:'08:00',end:'18:00'},duties:{}};}
function fixture(){
 const value={state:policy('old',['Active','Archived later']),started:true,busy:false,refreshing:null,pendingState:null,stale:false,refreshNeeded:false,dirtyForms:new Set(),boot:{csrf:'fixture'},messages:[],renders:[],holds:[],requests:[],document:{hidden:false,body:{dataset:{view:'connections'}},dispatchEvent(){}},window:{dispatchEvent(){}},location:{pathname:'/'},Event:class{},CustomEvent:class{},console};
 value.signature=x=>JSON.stringify([x.revision,x.agents]);value.status=(message,error)=>value.messages.push({message,error});value.render=drafts=>value.renders.push(drafts);value.holdLatest=latest=>{value.pendingState=latest;value.stale=true;value.holds.push(latest);};value.notice=()=>{};value.drafts=()=>[];value.$=()=>({querySelectorAll:()=>[]});value.pulseFetch=async(url,body)=>{value.requests.push({url,body});return value.latest;};value.latest=policy('new',['Active']);vm.createContext(value);
 vm.runInContext(operations.slice(operations.indexOf('async function refresh('),operations.indexOf('async function start(')),value);
 vm.runInContext(operations.slice(operations.indexOf('async function submit('),operations.indexOf('function render(')),value);return value;
}
(async()=>{
 // A roster update cannot silently replace dirty form fields or submit against old choices.
 const dirty=fixture();dirty.dirtyForms.add('hours');await dirty.refresh();assert.equal(dirty.renders.length,0);assert.equal(dirty.stale,true);assert.equal(dirty.pendingState.agents.length,1);assert.equal(dirty.dirtyForms.has('hours'),true);
 await dirty.submit({action:'hours'});assert.equal(dirty.requests.filter(row=>row.body).length,0);
 const clean=fixture();await clean.refresh();assert.equal(clean.renders.length,1);assert.equal(clean.state.revision,'new');
 // Revision/active-roster preflight blocks a stale POST, including unchanged policy revisions.
 const stale=fixture();stale.latest=policy('old',['Active']);await stale.submit({action:'hours'});assert.equal(stale.requests.filter(row=>row.body).length,0);assert.equal(stale.stale,true);
 // A recovery read must not erase the original actionable save failure.
 const failed=fixture();failed.latest=failed.state;failed.pulseFetch=async(url,body)=>{if(body)throw Error('The save was not confirmed.');return failed.state;};await failed.submit({action:'defaults',outbound_target:120});assert.equal(failed.messages.at(-1).message,'The save was not confirmed.');assert.equal(failed.messages.at(-1).error,true);assert.equal(failed.busy,false);
 console.log('Operations target validation, dirty refresh, stale-submit guard, error recovery and notification storage tests passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
