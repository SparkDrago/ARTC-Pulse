/* Durations are always elapsed time. Clock times and rates keep their own units. */
(()=>{
 'use strict';
 const units={s:1,sec:1,second:1,seconds:1,min:60,minute:60,minutes:60,h:3600,hr:3600,hour:3600,hours:3600};
 function format(value,unit='seconds'){
  if(value===null||value===undefined||value===''||!Object.hasOwn(units,unit)||!Number.isFinite(Number(value)))return '—';
  const signed=Number(value)*units[unit],total=Math.round(Math.abs(signed));
  return (signed<0&&total?'-':'')+String(Math.floor(total/3600)).padStart(2,'0')+':'+String(Math.floor(total/60)%60).padStart(2,'0')+':'+String(total%60).padStart(2,'0');
 }
 function isDurationUnit(unit){return Object.hasOwn(units,unit);}
 window.PulseDuration=Object.freeze({format,seconds:value=>format(value,'seconds'),minutes:value=>format(value,'minutes'),hours:value=>format(value,'hours'),isDurationUnit});
})();
