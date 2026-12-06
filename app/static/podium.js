let podiumData=null,podiumSelected='',podiumCategory='overall',podiumBadgePeriod='day',podiumSearch='',podiumSignature='',podiumComparisonOpen=false,podiumContestPeriod='day';
const podiumLabels={reliability:'On time & logged in',contribution:'Calls & chats handled',feedback:'Customer ratings',quality:'Quality audits',inbound_score:'Inbound calls',outbound_score:'Outbound calls'};

let podiumBadgeFilter='all',podiumBadgeFamily='all',podiumBadgeHistory=false,podiumEffects=true;
const podiumFamilies={presence:'On time',outbound:'Outbound calls',inbound:'Inbound calls',chat:'Chats',balance:'Calls & chats',score:'Overall score',feedback:'Customer ratings',quality:'Quality',competition:'Cups',career:'Levels',legacy:'Career'};
const podiumTiers={foundation:'Foundation',advanced:'Advanced',mastery:'Mastery',legend:'Landmark'};
try{podiumEffects=localStorage.getItem('pulse-podium-effects')!=='off';}catch(e){}
const podiumIconPaths={
 trophy:['M8 3h8v6a4 4 0 0 1-8 0Z','M8 5H4v2a4 4 0 0 0 4 4m8-6h4v2a4 4 0 0 1-4 4','M12 13v5m-4 3h8m-6-3h4v3'],
 crown:['m3 6 5 4 4-7 4 7 5-4-2 12H5Z','M6 21h12'],
 star:['m12 3 2.8 5.7 6.3.9-4.6 4.5 1.1 6.3-5.6-3-5.6 3 1.1-6.3L3 9.6l6.3-.9Z'],
 heart:['M20 5a5 5 0 0 0-8 1 5 5 0 0 0-8-1C-1 10 7 17 12 21c5-4 13-11 8-16Z'],
 bolt:['m13 2-9 12h7l-1 8 10-12h-7Z'],
 phone:['M7 3H4a2 2 0 0 0-2 2c0 9 8 17 17 17a2 2 0 0 0 2-2v-3l-5-2-2 3a16 16 0 0 1-8-8l3-2Z'],
 chat:['M21 11a9 9 0 0 1-9 9H4l-2 2V11a9 9 0 0 1 19 0Z','M7 9h10M7 13h6'],
 clock:['M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0','M12 6v6l4 2'],
 shield:['m12 2 8 4v6c0 5-8 10-8 10S4 17 4 12V6Z','m8 12 3 3 5-6'],
 bridge:['M3 18h18M5 18V6m14 12V6M5 9c4 5 10 5 14 0M9 13v5m6-5v5'],
 target:['M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0','M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0','M12 10v4m-2-2h4'],
 spark:['m12 2 3 7 7 3-7 3-3 7-3-7-7-3Z'],
 inbound:['M20 4 12 12m0-6v6h6','M9 3H4v17h16v-5'],
 outbound:['m12 12 8-8m-6 0h6v6','M9 3H4v17h16v-5'],
 headset:['M3 13v-1a9 9 0 0 1 18 0v6a3 3 0 0 1-3 3h-4','M3 11h4v8H3Zm14 0h4v8h-4Z','M11 21h3'],
 handshake:['m2 8 4-4 5 2 3-2 8 5-4 9-4 3-7-5-5-8','m8 7 4-1 4 4-3 3-3-2-3 3m5 1 5 4m-9-2 4 3'],
 compass:['M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0','m16 8-3 5-5 3 3-5Z'],
 network:['M9 3h6v6H9Zm-7 13h6v6H2Zm14 0h6v6h-6Z','M12 9v4H5v3m7-3h7v3'],
 beacon:['M12 8v13m-4 0h8M9 8a3 3 0 1 1 6 0','M5 4a10 10 0 0 0 0 10m14-10a10 10 0 0 1 0 10','M7 6a6 6 0 0 0 0 6m10-6a6 6 0 0 1 0 6'],
 flag:['M5 22V3m0 1c5-4 9 4 14 0v10c-5 4-9-4-14 0'],
 route:['M5 18h11a4 4 0 0 0 0-8H8a3 3 0 0 1 0-6h9','m14 1 4 3-4 3','M5 15a3 3 0 1 1 0 6 3 3 0 0 1 0-6'],
 book:['M12 5C9 3 5 3 2 4v15c3-1 7-1 10 1 3-2 7-2 10-1V4c-3-1-7-1-10 1Zm0 0v15','M5 8h4m-4 4h4m6-4h4m-4 4h4'],
 globe:['M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0','M3 12h18M12 3c5 5 5 13 0 18-5-5-5-13 0-18'],
 gem:['m3 8 4-5h10l4 5-9 14Z','M3 8h18M8 8l4 14 4-14m-8 0 4-5 4 5'],
 seed:['M12 21V11M12 15C5 15 3 11 3 6c6 0 9 3 9 9Zm0-4c0-5 3-8 9-8 0 5-3 8-9 8'],
 calendar:['M4 5h16v16H4ZM8 2v6m8-6v6M4 10h16','m8 15 3 3 5-5'],
 anchor:['M12 2a3 3 0 1 1 0 6 3 3 0 0 1 0-6','M12 8v14M7 11h10M3 15v3l9 4 9-4v-3M1 17l2-2 2 2m14 0 2-2 2 2'],
 orbit:['M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0','M22 12a10 5 0 1 1-20 0 10 5 0 0 1 20 0','M12 2a5 10 0 1 1 0 20 5 10 0 0 1 0-20'],
 mountain:['m2 21 7-16 5 10 3-5 5 11Z','m6 11 3 2 3-2M2 21h20'],
 sun:['M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0','M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2'],
 message_check:['M21 10v8H8l-5 4V4h18v2','m9 10 3 3 7-7'],
 layers:['m12 2 10 5-10 5L2 7Zm-9 10 9 5 9-5m-18 5 9 5 9-5'],
 metronome:['m8 3-5 18h18L16 3ZM7 17h10M12 17l5-11m-6-3h2'],
 seal:['m12 2 3 2 4 1 1 4 2 3-2 3-1 4-4 1-3 2-3-2-4-1-1-4-2-3 2-3 1-4 4-1Z','m8 12 3 3 5-6']
};
function podiumIcon(key,cls=''){
 const icon=svg('svg',{viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.7,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true',class:'pulse-game-icon '+cls});
 for(const d of podiumIconPaths[key]||podiumIconPaths.star)icon.append(svg('path',{d}));return icon;
}
function podiumBadgeKey(b){
 if(b.id)return b.id.split(':').at(-1);
 const cups={'Steady hands winner':'reliability','Customer champions winner':'feedback','Service stars winner':'contribution','Inbound cup winner':'inbound_score','Outbound cup winner':'outbound_score','Quality crown winner':'quality'};
 if(cups[b.name])return 'cup_'+cups[b.name];
 return ({'Clockwork':'precision','Chat charmer':'chat_delight','Trusted voice':'trusted','Quality guardian':'quality','Channel bridge':'versatile','Channel duo':'duo','League champion':'champion','Perfect rhythm':'perfect','Service spark':'service','Customer delight':'delight','Sustained delight':'sustained'})[b.name]||'steady';
}
function podiumBadgeIcon(b){
 if(b.icon_key&&podiumIconPaths[b.icon_key])return b.icon_key;
 const key=podiumBadgeKey(b).replace('cup_','');if(b.period==='career')return key.startsWith('level_')?'crown':key.includes('day')?'clock':'trophy';
 return ({champion:'crown',reliability:'clock',steady:'star',precision:'clock',feedback:'heart',delight:'heart',sustained:'heart',trusted:'phone',chat_delight:'chat',duo:'bridge',versatile:'bridge',quality:'shield',contribution:'bolt',service:'spark',perfect:'spark',inbound_score:'inbound',outbound_score:'outbound'})[key]||'trophy';
}
function podiumLatestBadges(a,period){const bs=(a.achievements||[]).filter(b=>b.period===period),latest=bs.map(b=>b.from).sort().at(-1);return bs.filter(b=>b.from===latest);}
function podiumBadgeStatus(b){
 if(b.state==='earned')return 'Earned';
 if(b.state==='incomplete')return 'Pick the whole day, week or month to see this';
 if(b.awaiting_competition)return 'Needs at least 2 people ranked';
 if(b.eligible===false)return 'Get ranked first';
 if(b.value===null||b.value===undefined)return 'No data yet';
 if(b.target_met&&b.state==='in_progress')return 'Target hit · yours when the period ends';
 if(b.period_closed||b.state==='locked')return 'Missed this time · try again';
 return f(b.progress)+'% of the way';
}
function podiumMeasured(b){
 if(!Number.isFinite(b.value))return 'No data yet';
 const k=podiumBadgeKey(b);if(b.unit)return window.PulseDuration?.isDurationUnit(b.unit)?PulseDuration.format(b.value,b.unit)+' / target '+PulseDuration.format(b.target,b.unit):f(b.value)+' '+b.unit+' / target '+f(b.target)+' '+b.unit;if(k==='champion'||k.startsWith('cup_'))return b.value?'You are in the lead':'Not in the lead yet';
 const unit=['steady','precision','quality','perfect'].includes(k)?'%':['delight','trusted','chat_delight','sustained'].includes(k)?'/5':k==='service'?' pts':' per channel';
 return f(b.value,unit==='/5'?2:1)+unit+' / target '+f(b.target,unit==='/5'?1:0)+unit;
}
function podiumCelebrate(card,b){
 if(b.state!=='earned'||!podiumEffects||window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;
 card.classList.remove('badge-reveal');void card.offsetWidth;card.classList.add('badge-reveal');
 const burst=el('div',undefined,'podium-confetti');burst.setAttribute('aria-hidden','true');
 for(let i=0;i<18;i++){const bit=el('i');bit.style.setProperty('--x',(i%6-2.5)*32+'px');bit.style.setProperty('--y',(-45-Math.floor(i/6)*35)+'px');bit.style.setProperty('--r',(i*43)+'deg');bit.style.setProperty('--delay',(i%3)*40+'ms');burst.append(bit);}
 card.append(burst);setTimeout(()=>{burst.remove();card.classList.remove('badge-reveal');},1600);
}
function podiumBadgeCard(b){
 const family=podiumFamilies[b.family]?b.family:'competition',tier=podiumTiers[b.tier]?b.tier:'foundation';
 const card=el('details',undefined,'achievement game-badge '+b.state+' badge-family-'+family+' badge-tier-'+tier),summary=el('summary'),medal=el('span',undefined,'badge-medallion');medal.append(podiumIcon(podiumBadgeIcon(b)));
 const text=el('div'),caption=el('span',undefined,'badge-caption');caption.append(el('span',podiumFamilies[family]),el('span',podiumTiers[tier],'badge-tier-label'));
 text.append(el('strong',b.name),caption,el('span',podiumBadgeStatus(b),'badge-state'),el('small',b.from===b.to?b.from:b.from+' → '+b.to));summary.append(medal,text);card.append(summary);
 const content=el('div',undefined,'badge-explanation');content.append(el('p',b.criterion));
 if(b.value!==undefined){content.append(el('small',podiumMeasured(b)));const progress=el('progress');progress.max=100;progress.value=b.progress||0;progress.setAttribute('aria-label',b.name+' target progress');content.append(progress);if(b.eligible===false)content.append(el('p',(b.evidence_reasons||[]).join(' · ')||'Get ranked for this period first.','quest-evidence'));}
 content.append(el('small','Badges are for bragging rights. They do not add points.'));card.append(content);
 card.addEventListener('toggle',()=>{if(card.open)podiumCelebrate(card,b);});return card;
}
function podiumQuestBoard(a){
 const section=el('section',undefined,'quest-board'),head=el('div',undefined,'quest-heading');head.append(podiumIcon('target'),el('h4','Your next goals'),el('span',({day:'Daily',week:'Weekly',month:'Monthly',career:'Career'})[podiumBadgePeriod]));section.append(head);
 const latest=podiumLatestBadges(a,podiumBadgePeriod),options=latest.filter(b=>b.state!=='earned'&&Number.isFinite(b.value)&&!podiumBadgeKey(b).startsWith('cup_')&&podiumBadgeKey(b)!=='champion');
 options.sort((a,b)=>(b.eligible?1:0)-(a.eligible?1:0)||(a.target_met?1:0)-(b.target_met?1:0)||b.progress-a.progress);
 const next=[],families=new Set();for(const b of options){if(!families.has(b.family)){next.push(b);families.add(b.family);}if(next.length===3)break;}
 for(const b of next){
  const row=el('article',undefined,'quest-card'),title=el('div');title.append(podiumIcon(podiumBadgeIcon(b)),el('strong',b.name));row.append(title,el('span',podiumBadgeStatus(b),'quest-status'),el('p',b.criterion.split(' · ')[0]),el('small',podiumMeasured(b)));
  const meter=el('progress');meter.max=100;meter.value=b.progress||0;meter.setAttribute('aria-label',b.name+' measured target progress');row.append(meter);
  if(b.eligible===false)row.append(el('small','First: '+(b.evidence_reasons||[]).join(' · '),'quest-evidence'));
  if(b.period_closed)row.append(el('small','This period is over. Aim for it next time.'));
  section.append(row);
 }
 if(latest.length)head.after(el('p',latest[0].from===latest[0].to?latest[0].from:latest[0].from+' → '+latest[0].to,'quest-dates'));if(!options.length)section.append(el('p',latest.some(b=>b.state==='earned')?'Great work! You hit your goals. Check your badges below.':'Your goals show up once your reports for these dates are in.'));
 return section;
}
function podiumJourney(a){
 const c=a.career||{xp:0,level:1,title:'Awaiting history',next_xp:1000,progress:0,state:'awaiting_history'},panel=el('div',undefined,'level-journey');
 const chapterHead=el('div',undefined,'career-chapter-heading');chapterHead.append(podiumIcon(c.chapter?.icon_key||'compass'),el('h4','Level '+c.level+' · '+c.title));panel.append(chapterHead);
 const meter=el('progress');meter.max=100;meter.value=c.progress;meter.setAttribute('aria-label','Career progress to next level');panel.append(meter);
 panel.append(el('p',c.level===100?'Level 100 reached. Your verified career XP keeps growing.':f(c.next_xp-c.xp)+' XP to level '+(c.level+1)),el('small','1,000 XP per level'));
 if(c.state==='awaiting_history')panel.append(el('p','Your level history is not loaded yet. This does not affect your score.','quest-evidence'));
 const chapters=c.chapters||[],nextChapter=chapters.find(ch=>ch.level>c.level);
 if(nextChapter){const next=el('div',undefined,'next-career-landmark');next.append(podiumIcon(nextChapter.icon_key),el('div'));next.lastChild.append(el('strong','Next landmark · '+nextChapter.name),el('span','Level '+nextChapter.level+' · '+f(Math.max(0,nextChapter.xp-c.xp))+' XP away'));panel.append(next);}
 const map=el('details',undefined,'career-map');map.append(el('summary','Explore your '+(c.group==='outbound'?'outbound':'qualifier')+' path · 100 levels'));
 for(const ch of chapters){const row=el('section',undefined,'career-chapter'+(c.level>=ch.level?' reached':'')),head=el('div',undefined,'career-chapter-label');head.append(podiumIcon(ch.icon_key),el('strong',ch.name),el('small',ch.level===100?'Level 100':'Levels '+ch.level+'–'+ch.through));row.append(head);const grid=el('div',undefined,'career-level-grid');
  for(let n=ch.level;n<=ch.through;n++){const item=el('span',String(n),(n<=c.level?'reached ':'')+(n===c.level?'current':''));item.title='Level '+n+' · '+ch.name+' · '+f((n-1)*1000)+' career XP';if(n===c.level)item.setAttribute('aria-current','step');grid.append(item);}row.append(grid);map.append(row);}
 map.append(el('p','Level titles are just for fun. They are not job titles.'));panel.append(map);
 panel.append(el('small','You earn XP for each finished work day. Picking different dates does not change your XP.'));return panel;
}
function podiumQuality(a,data){
 const box=el('section',undefined,'quest-board quality-panel'),head=el('div',undefined,'quest-heading');head.append(podiumIcon('shield'),el('h4','Quality audits'));box.append(head);
 if(!a.qa_audits){box.append(el('p',/not connected/i.test(data.quality_message||'')?'Quality audits are not connected yet.':'No quality audits for these dates yet.'));return box;}
 box.append(el('p','Average '+f(a.quality,1)+'% from '+f(a.qa_audits)+(a.qa_audits===1?' audit':' audits')+(data.qa_active?'':' · counts toward your score once everyone has 5 audits')));
 if(a.qa_recent?.length){const recent=el('div',undefined,'quality-recent');for(const r of a.qa_recent)recent.append(el('span',r.date+' · '+f(r.score,0)+'%'));box.append(recent);}
 if(a.qa_focus?.length){box.append(el('strong','Work on'));const list=el('ul');for(const x of a.qa_focus)list.append(el('li',x.item+(x.times>1?' (missed '+x.times+' times)':'')));box.append(list);}
 else box.append(el('p','Nothing missed in these audits. Keep it up!'));
 return box;
}
function initials(name){return name.split(' ').map(x=>x[0]).slice(0,2).join('');}
function podiumAvatar(name,big=false){const a=el('span',initials(name),'podium-avatar'+(big?' large':''));a.setAttribute('aria-hidden','true');return a;}
function podiumValue(a){return podiumCategory==='overall'?a.score:['inbound_score','outbound_score'].includes(podiumCategory)?a.metrics?.[podiumCategory]?.value??null:a.components[podiumCategory]??null;}
function podiumMetricValue(definition,metric){
    if(!Number.isFinite(metric?.value))return definition.key==='qa_mtd'?'No audits yet':'No data yet';
    const unit=definition.unit||'';if(window.PulseDuration?.isDurationUnit(unit))return PulseDuration.format(metric.value,unit);const value=f(metric.value,definition.decimals??0);
    return value+(unit==='%'||unit.startsWith('/')?'':' ')+unit;
}
function podiumMetricTip(definition,metric){
    return [['Your number',podiumMetricValue(definition,metric)],['What it means',definition.plain||definition.description||''],
        ['Based on',metric?.basis||'No data yet'],['Dates',metric?.from&&metric?.to?metric.from+' → '+metric.to:'—']];
}
function podiumStandings(data){
    const ranked=data.agents.filter(a=>a.rank!==null&&Number.isFinite(podiumValue(a))).slice().sort((a,b)=>podiumValue(b)-podiumValue(a));
    return ranked.map((a,i)=>({...a,displayRank:i&&podiumValue(a)===podiumValue(ranked[i-1])?null:i+1})).map((a,i,all)=>({...a,displayRank:a.displayRank??all.slice(0,i).reverse().find(x=>x.displayRank!==null).displayRank}));
}
function seasonButton(text,action,active=false){const b=el('button',text,active?'active':'');b.onclick=action;return b;}
function podiumPeriod(kind){
    const end=dayDate(today);end.setUTCDate(end.getUTCDate()-1);
    if(kind==='month'){const start=today.slice(0,7)+'-01';setPeriod(start,iso(end)<start?start:iso(end));}
    else if(kind==='day'||kind==='eod'){const day=kind==='day'?today:podiumData?.end_of_day?.date||iso(end);setPeriod(day,day);}else {const start=dayDate(today);start.setUTCDate(start.getUTCDate()-((start.getUTCDay()+6)%7)-(kind==='lastweek'?7:0));const finish=new Date(start);finish.setUTCDate(finish.getUTCDate()+6);setPeriod(iso(start),iso(kind==='lastweek'?finish:end<start?start:end));}
}
let podiumTarget='podium-content',podiumDatePicker=null;
function renderPodium(data,force=false,target=podiumTarget){
 if(target!==podiumTarget){document.getElementById(podiumTarget)?.replaceChildren();podiumTarget=target;podiumSignature='';podiumSelected='';}
    if(!data)return;const signature=JSON.stringify([data,!!focusDays]);if(!force&&signature===podiumSignature)return;podiumSignature=signature;podiumData=data;
    if(podiumCategory==='quality'&&!data.qa_active)podiumCategory='overall';
    if(!podiumSelected||!data.agents.some(a=>a.name===podiumSelected))podiumSelected=data.own_agent||data.agents[0]?.name||'';
    const root=$(podiumTarget),restorePeriod=document.activeElement?.dataset?.podiumPeriod,restoreDailyFocus=document.activeElement?.getAttribute('aria-label')==='Daily Podium date',restoreCategoryFocus=document.activeElement?.id==='podium-category';if(chartTarget&&root.contains(chartTarget))hideChartTip();podiumDatePicker?.destroy();podiumDatePicker=null;root.replaceChildren();const arena=el('div',undefined,'podium-arena');arena.classList.toggle('effects-off',!podiumEffects);root.append(arena);
    const head=el('div',undefined,'podium-heading'),title=el('div');title.append(el('span',data.group==='outbound'?'ARTC OUTBOUND LEAGUE':'ARTC QUALIFIER LEAGUE','league-eyebrow'),el('h2',data.group==='outbound'?'Outbound, on the rise.':'Every win has a place.'),el('p','See your score, what to work on next, and the badges you can win.'));head.append(title);
    const seasons=el('div',undefined,'season-controls');seasons.setAttribute('aria-label','Competition period');seasons.append(Object.assign(seasonButton('Today',()=>podiumPeriod('day')),{podiumPeriodKey:'day'}),Object.assign(seasonButton('End of day',()=>podiumPeriod('eod')),{podiumPeriodKey:'eod'}),Object.assign(seasonButton('This month',()=>podiumPeriod('month')),{podiumPeriodKey:'month'}),Object.assign(seasonButton('This week',()=>podiumPeriod('week')),{podiumPeriodKey:'week'}),Object.assign(seasonButton('Last full week',()=>podiumPeriod('lastweek')),{podiumPeriodKey:'lastweek'}));for(const b of seasons.querySelectorAll('button'))b.dataset.podiumPeriod=b.podiumPeriodKey;const effects=seasonButton('Celebrations '+(podiumEffects?'on':'off'),()=>{const y=window.scrollY;podiumEffects=!podiumEffects;try{localStorage.setItem('pulse-podium-effects',podiumEffects?'on':'off');}catch(e){}renderPodium(podiumData,true);window.scrollTo(0,y);document.querySelector('.podium-effects-toggle')?.focus({preventScroll:true});});effects.className='podium-effects-toggle';effects.setAttribute('aria-pressed',podiumEffects);const custom=el('div',undefined,'podium-custom-range');if(window.PulseDateRange)podiumDatePicker=PulseDateRange.create(custom,{from:data.from,to:data.to,today,group:data.group,label:'Custom dates',onApply:setPeriod});seasons.append(custom,effects);head.append(seasons);arena.append(head);
    const caption=el('div',undefined,'league-caption');caption.append(el('span',(data.from===data.to?data.from:data.from+' → '+data.to)),el('span',data.ranked_count+' of '+(data.roster_size||data.agents.length)+' people ranked'));
    if(focusDays){const reset=el('button','Show all selected dates');reset.onclick=()=>{focusDays=null;renderFocus();load();};caption.append(reset);}arena.append(caption);const eod=el('div',undefined,'eod-banner');const result=data.end_of_day;eod.append(podiumIcon('trophy'),el('strong',result?'Final results · '+result.date:data.from===today&&data.to===today?'Today · not final yet':'Final results come after the day ends'),el('span',result?'Winner: '+result.leaders.filter(a=>a.rank===1).map(a=>a.name).join(' · '):'Results are final once the day is over and its reports are in.'));arena.append(eod);const quick=el('section',undefined,'podium-quickstart');quick.setAttribute('aria-label','How to play');for(const [icon,title,note]of [['clock','1. Be on time, stay logged in','Log in for your whole shift. Keep breaks within the allowance and never on break at the same time as a colleague. Leave never counts against you.'],['headset','2. Help customers','Answer calls, close chats and ask customers to rate you. Quality audits count too.'],['trophy','3. Win badges and cups','Hit a goal to earn a badge. Cups go to the top score of the day, week or month. Ties share the win.']]){const item=el('div');item.append(podiumIcon(icon),el('strong',title),el('p',note));quick.append(item);}arena.append(quick);const shortcuts=el('nav',undefined,'podium-shortcuts');shortcuts.setAttribute('aria-label','Podium sections');for(const [label,selector]of [['Rankings','.podium-stage'],['My goals','.quest-board'],['My badges','.achievement-heading'],['Cups','#podium-cups']]){const b=seasonButton(label,()=>{if(data.own_agent&&['.quest-board','.achievement-heading'].includes(selector)&&podiumSelected!==data.own_agent){podiumSelected=data.own_agent;renderPodium(data,true);}document.querySelector(selector)?.scrollIntoView({behavior:podiumEffects&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches?'smooth':'auto',block:'start'});});shortcuts.append(b);}arena.append(shortcuts);
    if(data.competitions?.length){
        const hub=el('section',undefined,'competition-hub'),heading=el('div',undefined,'competition-heading'),text=el('div');text.append(el('span','PLAY FOR YOUR STRENGTHS','league-eyebrow'),el('h3','Cups'));heading.append(text);
        const filters=el('div',undefined,'badge-filter');for(const [period,label]of [['day','Daily cups'],['week','Weekly cups'],['month','Monthly cups']]){const button=seasonButton(label,()=>{const y=window.scrollY;podiumContestPeriod=period;renderPodium(podiumData,true);window.scrollTo(0,y);document.querySelector('[data-contest-period="'+period+'"]')?.focus({preventScroll:true});},podiumContestPeriod===period);button.dataset.contestPeriod=period;filters.append(button);}heading.append(filters);hub.append(heading);
        const windows=data.competitions.filter(c=>c.period===podiumContestPeriod),latest=windows.map(c=>c.from).sort().at(-1),grid=el('div',undefined,'competition-grid');
        for(const c of windows.filter(c=>c.from===latest)){
            const card=el('article',undefined,'competition-card '+c.state),label=el('div',undefined,'competition-label');label.append(podiumIcon(({reliability:'clock',feedback:'heart',contribution:'bolt',inbound_score:'inbound',outbound_score:'outbound',quality:'shield'})[c.key],'competition-icon'),el('h4',c.name));card.append(label,el('small',c.from+' → '+c.to));
            const status=c.state==='settled'?'Winner':c.state==='in_progress'?'Leading so far':c.state==='incomplete'?'Pick the whole period to see this':'Needs at least 2 people ranked';card.append(el('span',status,'competition-state'),el('strong',c.leaders.length?c.leaders.join(' · '):'No one yet','competition-leaders'),el('p',c.entrants+' in the running'+(c.points!==null?' · '+f(c.points,2)+' pts':'')));
            const rules=el('details');rules.append(el('summary','How to win'),el('p',c.criterion));card.append(rules);grid.append(card);
        }hub.append(grid,el('p','Cups are decided when the day, week or month ends. They do not add points.','league-fairness'));arena.append(hub);hub.id='podium-cups';
    }
    const layout=el('div',undefined,'podium-layout'),left=el('div',undefined,'podium-left'),detail=el('aside',undefined,'podium-profile');detail.setAttribute('aria-label','Selected agent achievements');layout.append(left,detail);arena.insertBefore(layout,$('podium-cups')||null);
    const top=el('div',undefined,'podium-stage'),standings=podiumStandings(data);top.setAttribute('aria-label','Top three '+(podiumCategory==='overall'?'overall':podiumLabels[podiumCategory])+' standings');
    const stars=el('span','✦  ✧  ✦','stage-stars');stars.setAttribute('aria-hidden','true');top.append(stars);
    for(const index of [1,0,2]){
        const a=standings[index],column=el('button',undefined,'podium-step place-'+(index+1));column.disabled=!a;
        if(a){column.setAttribute('aria-label',a.name+', rank '+a.displayRank+', '+f(podiumValue(a),2)+' points');column.onclick=()=>selectPodium(a.name);if(index===0)column.append(podiumIcon('crown','winner-crown'));column.append(podiumAvatar(a.name,true),el('strong',a.name),el('small',a.level),el('b',f(podiumValue(a),2)+' pts','step-score'));}
        else column.append(podiumIcon('trophy','empty-star'),el('strong','Open spot'),el('small','No one yet'));
        column.append(el('span',a?String(a.displayRank):'—','step-block'));top.append(column);
    }const stageLabel=el('div',undefined,'stage-title');stageLabel.append(podiumIcon('trophy'),el('span',data.selected_days.length===1?'TODAY\'S TOP 3':'TOP 3'),el('small','Same score = same place'));top.prepend(stageLabel);left.append(top);
    const bar=el('div',undefined,'podium-list-controls'),search=el('input');search.type='search';search.placeholder='Find an agent';search.value=podiumSearch;search.setAttribute('aria-label','Find an agent');
    const category=el('select');category.id='podium-category';category.setAttribute('aria-label','Leaderboard category');for(const [v,t]of [['overall','Overall'],...Object.entries(podiumLabels).filter(([v])=>(v!=='quality'||data.qa_active)&&(!v.endsWith('_score')||data.metric_definitions?.some(d=>d.key===v)))]){const opt=el('option',t);opt.value=v;category.append(opt);}category.value=podiumCategory;
    if(!category.value){podiumCategory='overall';category.value='overall';}
    category.onchange=()=>{podiumCategory=category.value;renderPodium(podiumData,true);};bar.append(search,category);left.append(bar);
    const list=el('div',undefined,'podium-ranking');list.setAttribute('aria-label','Team standings');left.append(list);
    function drawList(){
        list.replaceChildren();const ranked=podiumStandings(data),rankedNames=new Set(ranked.map(a=>a.name)),agents=[...ranked,...data.agents.filter(a=>!rankedNames.has(a.name))];
        for(const a of agents.filter(a=>a.name.toLowerCase().includes(podiumSearch.toLowerCase()))){
            const row=el('button',undefined,'league-row'+(a.name===podiumSelected?' selected':''));row.dataset.agent=a.name;row.setAttribute('aria-pressed',a.name===podiumSelected);row.onclick=()=>selectPodium(a.name);const name=el('span',undefined,'league-name');name.append(el('strong',a.name),el('small',a.state==='On leave'?Number.isFinite(a.leave_days)?'On leave · '+a.leave_days+' dates':'On leave':a.rank===null?a.reasons[0]:!rankedNames.has(a.name)?'No data for this':a.level));
            const value=el('span',undefined,'league-value');value.append(el('b',a.rank===null?(a.state==='Placement'?'Not ranked yet':a.state):!rankedNames.has(a.name)?'—':f(podiumValue(a),2)+' pts'),el('small',a.rank===null?f(a.verified_shifts)+' shifts counted':f(a.xp)+' XP'));row.append(el('span',a.displayRank??'☆','league-rank'),podiumAvatar(a.name),name,value);list.append(row);
        }
        if(!list.children.length)list.append(el('p','No matching agent.','league-empty'));
    }
    search.oninput=()=>{podiumSearch=search.value;drawList();};drawList();
    left.append(el('p','Same rules for everyone. To be ranked for a day: 1 shift, 4 hours and 5 calls or chats. For a week or month: 3 shifts, 16 hours and 20 calls or chats'+(data.group==='outbound'?'.':', plus 10 customer ratings.'),'league-fairness'));
    if(podiumCategory!=='overall')left.append(el('p','Ranked by '+podiumLabels[podiumCategory].toLowerCase()+' only.','league-category-note'));
    if(data.metric_definitions?.length&&!data.restricted){
        const comparison=el('details',undefined,'reference-comparison');comparison.open=podiumComparisonOpen;comparison.append(el('summary','Compare everyone’s numbers'));comparison.addEventListener('toggle',()=>{podiumComparisonOpen=comparison.open;});
        const scroll=el('div',undefined,'reference-table-scroll');scroll.setAttribute('tabindex','0');scroll.setAttribute('aria-label','Reference metrics comparison; scroll horizontally for all metrics');
        const table=el('table',undefined,'reference-table'),header=el('thead'),row=el('tr');const qualifier=el('th','Agent');qualifier.scope='col';row.append(qualifier);
        for(const definition of data.metric_definitions){const th=el('th',definition.label);th.scope='col';th.title=definition.plain||definition.description;row.append(th);}header.append(row);table.append(header);
        const body=el('tbody');for(const agent of data.agents){const tr=el('tr'),name=el('th',agent.name);name.scope='row';tr.append(name);for(const definition of data.metric_definitions){const metric=agent.metrics?.[definition.key],cell=el('td',podiumMetricValue(definition,metric));cell.className=Number.isFinite(metric?.value)?'':'metric-unavailable';cell.title=podiumMetricTip(definition,metric).map(([k,v])=>k+': '+v).join('\n');tr.append(cell);}body.append(tr);}table.append(body);scroll.append(table);comparison.append(scroll,el('p','Hover a number to see what it means.'));left.append(comparison);
    }
    function selectPodium(name){const restoreFocus=document.activeElement?.dataset.agent===name;podiumSelected=name;drawList();drawProfile();if(restoreFocus)Array.from(list.children).find(row=>row.dataset.agent===name)?.focus();}
    function drawProfile(){
        const a=data.agents.find(a=>a.name===podiumSelected);detail.replaceChildren();if(!a)return;
        const hero=el('div',undefined,'profile-hero'),identity=el('div');identity.append(el('small',data.own_agent===a.name?'YOUR CARD':'PLAYER CARD','player-eyebrow'),el('h3',a.name),el('span',a.level,'level-ribbon'));hero.append(podiumAvatar(a.name,true),identity);detail.append(hero);
        const xp=el('div',undefined,'season-xp');xp.append(el('span','Level '+(a.career?.level||1)+' · '+f(a.career?.xp||0)+' XP'),el('b',a.score===null?'Not ranked yet':f(a.score,1)+' / 100'));detail.append(xp);
        const meter=el('progress');meter.max=100;meter.value=a.score??0;meter.setAttribute('aria-label','Selected-period score out of 100');detail.append(meter,podiumJourney(a));
        if(a.private){detail.append(el('p','You can see their rank, score and badges. Their details are private.','portal-private-note'));const cabinet=el('div',undefined,'achievement-cabinet');for(const b of a.achievements.filter(b=>b.state==='earned')){const card=el('div',undefined,'achievement earned');cabinet.append(podiumBadgeCard(b));}detail.append(cabinet);return;}
        if(a.reasons.length){const placement=el('div',undefined,'placement-note');placement.append(el('strong',a.state==='On leave'?'On leave · enjoy your time off':'To get ranked'));if(a.state==='On leave')placement.append(el('p','Leave never lowers your score. You had no shifts in these dates.'));else for(const reason of a.reasons)placement.append(el('p','○ '+reason));detail.append(placement);}
        detail.append(podiumQuestBoard(a));const scoringHelp=el('details',undefined,'score-explainer');scoringHelp.append(el('summary','How your score works'));const how=el('ul');for(const line of ['On time & logged in: be logged in for your whole shift. Going over your break allowance, or being on break at the same time as a colleague, takes time off this score.','Calls & chats handled: answered calls and closed chats for each hour you work.','Customer ratings: your average customer rating.','Quality audits: your Frappe audit scores, once everyone has at least 5 audits.','Talking faster does not give extra points. Badges and cups do not add points.'])how.append(el('li',line));scoringHelp.append(how);detail.append(scoringHelp,el('h4','Your score breakdown'));
        const stats=el('div',undefined,'scorecard-grid');for(const [key,weight]of Object.entries(data.weights)){
            const card=el('div',undefined,'scorecard-item');card.append(el('span',podiumLabels[key]),el('b',f(a.components[key],1)+' / 100'),el('small',weight+'% of your score'));inspectChart(card,podiumLabels[key],[['Points',f(a.components[key],1)+' / 100'],['Share of your score',weight+'%'],['Based on',key==='reliability'?PulseDuration.hours(a.verified_hours)+' of shifts':key==='contribution'?f(a.calls)+' calls + '+f(a.chats)+' chats':key==='feedback'?f(a.ratings)+' ratings':f(a.qa_audits)+' audits']]);stats.append(card);
        }detail.append(stats);
        if(data.metric_definitions?.length){
            const heading=el('div',undefined,'reference-heading');heading.append(el('h4','Your numbers'),el('span','Hover for what each one means'));detail.append(heading);
            const metrics=el('div',undefined,'reference-metric-grid');for(const definition of data.metric_definitions){
                const metric=a.metrics?.[definition.key],available=Number.isFinite(metric?.value),card=el('div',undefined,'reference-metric'+(available?'':' metric-unavailable'));
                card.append(el('span',definition.label,'reference-metric-label'),el('b',podiumMetricValue(definition,metric)));
                const evidence=definition.key==='qa_mtd'&&metric?.from&&metric?.to?'This month so far':Number.isFinite(metric?.samples)?'Based on '+f(metric.samples):definition.key==='qa_mtd'?'No audits yet':'No data yet';
                card.append(el('small',evidence));inspectChart(card,definition.label,podiumMetricTip(definition,metric));metrics.append(card);
            }const reference=el('details',undefined,'score-explainer reference-inspector');reference.append(el('summary','See all your numbers'),heading,metrics,el('p','Over-break and same-time break minutes are taken off your on-time score (each minute only once). AHT is shown for info only, not as a speed target.','reference-metric-note'));detail.append(reference);
        }
        detail.append(podiumQuality(a,data));
        const badgeHead=el('div',undefined,'achievement-heading');badgeHead.append(el('h4','My badges'));const filters=el('div',undefined,'badge-filter');for(const p of ['day','week','month','career']){const button=seasonButton(({day:'Daily',week:'Weekly',month:'Monthly',career:'Career'})[p],()=>{const y=window.scrollY;podiumBadgePeriod=p;drawProfile();window.scrollTo(0,y);detail.querySelector('[data-badge-period="'+p+'"]')?.focus({preventScroll:true});},podiumBadgePeriod===p);button.dataset.badgePeriod=p;filters.append(button);}badgeHead.append(filters);detail.append(badgeHead);const latestBadges=podiumLatestBadges(a,podiumBadgePeriod),unlocked=latestBadges.filter(b=>b.state==='earned').length;const collection=el('div',undefined,'collection-summary');collection.append(podiumIcon('trophy'),el('strong',unlocked+' of '+latestBadges.length+' badges earned · '+({day:'daily',week:'weekly',month:'monthly',career:'career'})[podiumBadgePeriod]),el('small','Tap a badge to see how to earn it.'));detail.append(collection);const stateFilters=el('div',undefined,'badge-filter badge-state-filters');for(const [key,label] of [['all','All badges'],['earned','Earned'],['chasing','Still to chase']]){const button=seasonButton(label,()=>{const y=window.scrollY;podiumBadgeFilter=key;drawProfile();window.scrollTo(0,y);detail.querySelector('[data-badge-filter="'+key+'"]')?.focus({preventScroll:true});},podiumBadgeFilter===key);button.dataset.badgeFilter=key;button.setAttribute('aria-pressed',podiumBadgeFilter===key);stateFilters.append(button);}detail.append(stateFilters);
        const roleNote=el('p',data.group==='outbound'?'Outbound badges: answered calls, being on time and customer ratings.':'Badges for calls, chats, being on time and customer ratings.','achievement-role-note');badgeHead.after(roleNote);
        const tracks=[...new Set(latestBadges.map(b=>b.family).filter(k=>podiumFamilies[k]))];
        if(!tracks.includes(podiumBadgeFamily))podiumBadgeFamily='all';
        const trackLabel=el('label',undefined,'achievement-track-filter');trackLabel.append(el('span','Badge type'));
        const track=el('select');track.id='podium-achievement-track';const all=el('option','All types');all.value='all';track.append(all);
        for(const key of tracks){const option=el('option',podiumFamilies[key]+' · '+latestBadges.filter(b=>b.family===key).length);option.value=key;track.append(option);}
        track.value=podiumBadgeFamily;track.onchange=()=>{const y=window.scrollY;podiumBadgeFamily=track.value;drawProfile();window.scrollTo(0,y);detail.querySelector('#podium-achievement-track')?.focus({preventScroll:true});};trackLabel.append(track);detail.append(trackLabel);
        if(podiumBadgePeriod!=='career'){const history=el('label',undefined,'achievement-history-toggle'),checkbox=el('input');checkbox.type='checkbox';checkbox.id='podium-badge-history';checkbox.checked=podiumBadgeHistory;checkbox.onchange=()=>{const y=window.scrollY;podiumBadgeHistory=checkbox.checked;drawProfile();window.scrollTo(0,y);detail.querySelector('#podium-badge-history')?.focus({preventScroll:true});};history.append(checkbox,el('span','Show older badges too'));detail.append(history);}
        const badges=podiumBadgeHistory?a.achievements.filter(b=>b.period===podiumBadgePeriod):latestBadges,cabinet=el('div',undefined,'achievement-cabinet');
        // Newest period first; milestones and cup wins use the same evidence checks.
        const ordered=badges.slice().sort((x,y)=>y.from.localeCompare(x.from));
        const filtered=ordered.filter(b=>(podiumBadgeFamily==='all'||b.family===podiumBadgeFamily)&&(podiumBadgeFilter==='all'||(podiumBadgeFilter==='earned'?b.state==='earned':b.state!=='earned')));
        let shown=0;const more=el('button','Show more badges');const appendPage=()=>{for(const b of filtered.slice(shown,shown+18))cabinet.append(podiumBadgeCard(b));shown+=18;more.hidden=shown>=filtered.length;more.textContent='Show more badges · '+Math.max(0,filtered.length-shown)+' more';};appendPage();more.onclick=appendPage;detail.append(more);
        if(ordered.length&&!filtered.length)cabinet.append(el('p','Nothing here yet. Try All badges.'));
        if(!ordered.length)cabinet.append(el('p','No badges for these dates yet.'));detail.append(cabinet,more);
        const facts=el('div',undefined,'league-facts');facts.append(el('span',f(a.calls)+' calls answered'),el('span',f(a.chats)+' chats closed'),el('span',f(a.csat,2)+' / 5 from '+f(a.ratings)+' customer ratings'));detail.append(facts);
    }drawProfile();
    const method=el('details',undefined,'podium-method');method.append(el('summary','Full rules (detailed)'));for(const note of data.notes)method.append(el('p',note));if(!data.restricted)method.append(el('p','Peer median credit rate: '+f(data.median_credit_rate,2)+' min/hour · Feedback baseline: '+f(data.feedback_baseline,2)+'/5 · Ambiguous chat handoffs excluded: '+f(data.ambiguous_chats_excluded)));arena.append(method);
    if(restoreCategoryFocus)category.focus({preventScroll:true});if(restorePeriod)root.querySelector('[data-podium-period="'+restorePeriod+'"]')?.focus({preventScroll:true});if(restoreDailyFocus)podiumDatePicker?.open();
}
