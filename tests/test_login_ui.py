"""Execute the login controller: temporary accounts must reveal password setup."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'app/static/login.js'
NODE = shutil.which('node') or str(Path(os.environ.get('USERPROFILE', '')) /
    '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe')

HARNESS = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const scenario=process.argv[1],code=fs.readFileSync(process.argv[2],'utf8');
const elements={},listeners={},calls=[];
const element=id=>elements[id]||(elements[id]={hidden:id==='password-form',value:'',
 textContent:'',disabled:false,focus(){this.focused=true},replaceChildren(){},append(){}});
const location={hash:scenario==='direct'?'#password':'',pathname:'/login',hostname:'pulse.test',
 assign(url){this.assigned=url}};
const user={must_change:scenario!=='existing',role:scenario==='supervisor'?'supervisor':'agent'};
const context={document:{getElementById:element,createElement:element},location,
 window:{addEventListener(name,fn){listeners[name]=fn}},
 history:{replaceState(_state,_title,url){location.hash=url.includes('#')?'#'+url.split('#')[1]:''}},
 pulseFetch:async(path,body,token)=>{calls.push({path,body,token});
  if(path==='/api/auth/setup')return {needed:false};
  if(path==='/api/auth/login'){
   if(scenario==='invalid')throw Error('Invalid username or password');
   return {user};
  }
  if(path==='/api/auth/me')return {user,csrf:'synthetic-csrf'};
  if(path==='/api/auth/password'){
   assert.equal(token,'synthetic-csrf');assert.equal(body.current,'synthetic-temporary');
   return {saved:true};
  }
  throw Error('Unexpected API route');
 }};
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 vm.runInNewContext(code,context);await tick();
 if(scenario==='hash'){location.hash='#password';listeners.hashchange();await tick();}
 else if(scenario!=='direct'){
  element('username').value='synthetic-user';element('password').value='synthetic-temporary';
  await element('login-form').onsubmit({preventDefault(){}});
 }
 if(scenario==='existing')assert.equal(location.assigned,'/');
 else if(scenario==='invalid'){
  assert.equal(element('password-form').hidden,true);
  assert.equal(element('login-error').textContent,'Invalid username or password');
 }else{
  assert.equal(element('password-form').hidden,false,'First login must show password setup without a page reload');
  assert.equal(element('login-form').hidden,true);
  assert.equal(location.hash,'#password');
  element('current-password').value='synthetic-temporary';
  element('new-password').value=element('repeat-password').value='synthetic-personal';
  await element('password-form').onsubmit({preventDefault(){},submitter:{}});
  assert.equal(location.assigned,'/login');
  assert.ok(calls.some(c=>c.path==='/api/auth/password'));
 }
 console.log(JSON.stringify({scenario,passed:true,production_writes:0}));
})().catch(error=>{console.error(error.message);process.exitCode=1});
'''


@unittest.skipUnless(Path(NODE).exists(), 'Node.js is required for login UI regression tests')
class LoginUiTests(unittest.TestCase):
    def check_scenario(self, scenario):
        result = subprocess.run([NODE, '-e', HARNESS, scenario, str(SCRIPT)],
            capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['passed'])

    def test_agent_first_login_shows_password_form_and_can_submit(self):
        self.check_scenario('agent')

    def test_supervisor_first_login_shows_password_form_and_can_submit(self):
        self.check_scenario('supervisor')

    def test_direct_password_link_keeps_working(self):
        self.check_scenario('direct')

    def test_same_document_password_link_switches_form(self):
        self.check_scenario('hash')

    def test_existing_account_opens_dashboard(self):
        self.check_scenario('existing')

    def test_invalid_credentials_show_error_without_password_setup(self):
        self.check_scenario('invalid')


if __name__ == '__main__':
    unittest.main()
