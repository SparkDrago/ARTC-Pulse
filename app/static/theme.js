/* Runs before styles paint; no session or provider data is stored here. */
(()=>{let saved;try{saved=localStorage.getItem('pulse-theme');}catch{}const system=matchMedia('(prefers-color-scheme: dark)');
 const apply=mode=>{document.documentElement.dataset.theme=mode;document.documentElement.style.colorScheme=mode;document.querySelectorAll('[data-theme-toggle]').forEach(b=>{b.setAttribute('aria-pressed',String(mode==='dark'));b.title=mode==='dark'?'Switch to day mode':'Switch to night mode';b.setAttribute('aria-label',b.title);b.querySelector('path')?.setAttribute('d',mode==='dark'?'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Zm0-6v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5':'M20 15.2A8.5 8.5 0 0 1 8.8 4 8.5 8.5 0 1 0 20 15.2Z');b.querySelector('span').textContent=mode==='dark'?'Day mode':'Night mode';});};
 apply(saved==='light'||saved==='dark'?saved:system.matches?'dark':'light');
 window.pulseToggleTheme=()=>{saved=document.documentElement.dataset.theme==='dark'?'light':'dark';try{localStorage.setItem('pulse-theme',saved);}catch{}apply(saved);};
 system.addEventListener('change',e=>{if(!saved)apply(e.matches?'dark':'light');});
 window.addEventListener('storage',e=>{if(e.key==='pulse-theme'){saved=e.newValue;apply(saved==='dark'?'dark':saved==='light'?'light':system.matches?'dark':'light');}});
 window.pulseApplyTheme=()=>apply(document.documentElement.dataset.theme);
})();
