let loginSetup=false,localSetupKey='',passwordCsrf='';const loginEl=id=>document.getElementById(id);
function loginError(e){loginEl('login-error').hidden=false;loginEl('login-error').textContent=e.message;}
async function showPasswordForm(){
 const b=await pulseFetch('/api/auth/me');passwordCsrf=b.csrf;
 loginEl('password').value='';loginEl('login-error').hidden=true;
 loginEl('login-form').hidden=true;loginEl('password-form').hidden=false;
 loginEl('login-title').textContent='Make it your own.';
 loginEl('login-note').textContent=b.user?.must_change
  ?'Enter your temporary password, then choose a personal password of at least 12 characters.'
  :'Enter your current password, then choose a new password of at least 12 characters.';
 loginEl('account-help').textContent='After changing your password, sign in again with the new one.';
 loginEl('current-password').focus();
}
window.addEventListener('hashchange',()=>{
 if(location.hash==='#password'&&!loginSetup)showPasswordForm().catch(loginError);
});
(async()=>{try{const s=await pulseFetch('/api/auth/setup');loginSetup=s.needed;if(location.hash==='#password'&&!loginSetup){await showPasswordForm();return;}if(loginSetup&&!['localhost','127.0.0.1'].includes(location.hostname)&&location.pathname!=='/setup'){loginEl('login-form').hidden=true;loginEl('login-title').textContent='Activate your team’s Pulse.';loginEl('login-note').textContent='Complete the first supervisor login from the local Pulse Hosting screen. It will connect your worker automatically.';loginEl('account-help').replaceChildren();const a=document.createElement('a');a.href='http://127.0.0.1:8766/hosting';a.textContent='Open local Pulse Hosting →';a.className='primary setup-link';loginEl('account-help').append(a);return;}if(loginSetup){loginEl('login-title').textContent='Set up your supervisor.';loginEl('login-note').textContent='Create the first supervisor account, then invite your seven qualifiers.';loginEl('setup-key-label').hidden=false;loginEl('password').minLength=12;loginEl('password').autocomplete='new-password';loginEl('login-submit').textContent='Create supervisor account';loginEl('account-help').textContent='Hosted setup uses the private key you configured in Vercel. It can be used only before the first account exists.';if(['localhost','127.0.0.1'].includes(location.hostname)){const b=await pulseFetch('/api/bootstrap');if(b.mode==='local'){localSetupKey=b.csrf;loginEl('setup-key-label').hidden=true;loginEl('account-help').textContent='This trusted local setup will enable sign-in for all local dashboard views.';}}}}catch(e){loginError(e);}})();
loginEl('login-form').onsubmit=async e=>{e.preventDefault();const b=loginEl('login-submit');b.disabled=true;loginEl('login-error').hidden=true;try{const body={username:loginEl('username').value,password:loginEl('password').value};if(loginSetup){await pulseFetch('/api/auth/setup',{...body,key:localSetupKey||loginEl('setup-key').value});loginSetup=false;}const r=await pulseFetch('/api/auth/login',body);loginEl('password').value='';if(r.user.must_change){
 // A hash-only redirect does not reload login.js. Switch the form immediately.
 await showPasswordForm();history.replaceState(null,'','/login#password');
}else location.assign('/');}catch(e){loginError(e);}finally{b.disabled=false;}};
loginEl('password-form').onsubmit=async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;try{if(loginEl('new-password').value!==loginEl('repeat-password').value)throw Error('New passwords do not match');await pulseFetch('/api/auth/password',{current:loginEl('current-password').value,password:loginEl('new-password').value},passwordCsrf);location.assign('/login');}catch(e){loginError(e);}finally{b.disabled=false;}};
