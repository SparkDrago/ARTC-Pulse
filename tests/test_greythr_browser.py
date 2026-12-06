import asyncio,sys,types,unittest,uuid
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock,MagicMock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from greythr_browser import permitted,cookie_state,authenticate_async,login_outcome,input_diagnostic,configure_fonts
from source_clients import Challenge,SourceError
from greythr import GreytHR


def cookies():
    return [{'name':name,'value':'synthetic-'+name,'domain':'ibtevolve.me.greythr.com','path':'/','secure':True,'httpOnly':name=='access_token','expires':-1} for name in ('access_token','csrf-token')]


class BrowserSecurityTests(unittest.TestCase):
    def test_fontconfig_uses_actual_extracted_font_tree_instead_of_lambda_default(self):
        import xml.etree.ElementTree as ET
        base=Path(__file__).resolve().parents[3]/'work'/('test-font-config-'+uuid.uuid4().hex)
        directory=base/'fonts/fonts/Open_Sans';directory.mkdir(parents=True)
        font=directory/'OpenSans-Regular.ttf';font.write_bytes(b'synthetic-font-presence')
        try:
            env=configure_fonts(base);root=ET.parse(env['FONTCONFIG_FILE']).getroot()
            self.assertEqual(Path(root.findtext('dir')),directory.parent)
            self.assertTrue(Path(root.findtext('cachedir')).is_dir())
            self.assertEqual(Path(env['FONTCONFIG_PATH']),base/'fonts')
            self.assertNotIn('/var/task',Path(env['FONTCONFIG_FILE']).read_text())
        finally:
            (base/'fonts/fonts.conf').unlink(missing_ok=True);font.unlink()
            for path in (directory,directory.parent,base/'fonts',base/'font-cache',base):path.rmdir()

    def test_missing_fonts_stop_before_browser_login(self):
        with self.assertRaises(SourceError):configure_fonts(Path('/synthetic/missing-browser-fonts'))
    def test_public_probe_does_not_inherit_app_secrets_or_return_private_looking_logs(self):
        module=types.SimpleNamespace(__file__='/public/site-packages/playwright/__init__.py')
        response=types.SimpleNamespace(stdout=b'',stderr=b'[err] FATAL: PRIVATE-PASSWORD\n[err] FATAL: synthetic runtime failure\n')
        with patch.dict(sys.modules,{'playwright':module}),patch.dict('os.environ',{'PULSE_TEST_SECRET':'PRIVATE'}),patch('greythr_browser.subprocess.run',return_value=response) as run:
            value=input_diagnostic('/public/chromium',{'PATH':'/public/bin'})
        self.assertEqual(value,'[err] FATAL: synthetic runtime failure')
        self.assertNotIn('PULSE_TEST_SECRET',run.call_args.kwargs['env'])
        self.assertNotIn('PRIVATE',str(run.call_args))
    def test_auth_response_classification_never_returns_vendor_message_or_contacts(self):
        examples=[('Invalid password for PRIVATE-USER','credentials'),('Login outside the assigned domain','tenant-policy'),('There is another session','session-conflict'),('Password expired','password-change'),('Account is locked','account-unavailable'),('Verification code sent to PRIVATE-CONTACT','verification')]
        for message,expected in examples:self.assertEqual(login_outcome({'message':message}),expected)
        self.assertEqual(login_outcome({'redirectUrl':'/uas/portal/auth/mfa','message':'PRIVATE-CONTACT'}),'verification')
        self.assertEqual(login_outcome({'errorState':'DISALLOWED_IPADDRESS','message':'PRIVATE'}),'network-policy')
        self.assertEqual(login_outcome({'errorState':'DEFAULT_LOGIN_FAILURE','message':True}),'credentials')
        self.assertEqual(login_outcome({'loginType':'SERVER_ERROR','message':True}),'vendor-error')
    def test_cross_domain_navigation_and_credential_transmission_are_bounded(self):
        for url in ('https://ibtevolve.me.greythr.com/','https://auth.me.greythr.com/login','https://uas.me.greythr.com/authorize'):
            self.assertTrue(permitted(url,True))
        self.assertTrue(permitted('https://uas.cdn.greythr.com/app.js'))
        for url in ('https://evil.example/','https://ibtevolve.me.greythr.com.evil.example/','http://ibtevolve.me.greythr.com/','https://ibtevolve.me.greythr.com:444/','https://user:password@ibtevolve.me.greythr.com/'):
            self.assertFalse(permitted(url))
        self.assertFalse(permitted('https://uas.cdn.greythr.com/page',True))

    def test_foreign_insecure_or_incomplete_cookie_state_cannot_connect(self):
        value=cookie_state(cookies());self.assertEqual(value['auth_method'],'browser')
        for items in (cookies()[:1],[{**c,'secure':False} for c in cookies()],[{**c,'domain':'evil.example'} for c in cookies()]):
            with self.assertRaises(Challenge):cookie_state(items)
        self.assertTrue(all(c['secure'] for c in value['cookies']))

    def test_saved_browser_session_is_verified_before_replacing_old_session(self):
        state=cookie_state(cookies());state['browser_user_agent']='synthetic-browser'
        client=GreytHR()
        with patch('greythr_browser.available',return_value=True),patch('greythr_browser.authenticate',return_value=state),patch.object(GreytHR,'check') as check:
            client.login('synthetic-user','synthetic-password')
        check.assert_called_once();self.assertEqual(client.state()['auth_method'],'browser')
        self.assertEqual(client.state()['browser_user_agent'],'synthetic-browser')
        self.assertEqual(client.access_token,'synthetic-access_token')


class BrowserLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def run_browser(self,failure=None,serverless=False,auth_status=None,script_error=None,invalid_credentials=False,form_failure=False,selfcheck_failure=False):
        element=MagicMock(fill=AsyncMock(),press_sequentially=AsyncMock(),press=AsyncMock(),click=AsyncMock(),wait_for=AsyncMock(),is_visible=AsyncMock(return_value=invalid_credentials),input_value=AsyncMock(return_value=''))
        async def fill_value(value):element.input_value.return_value='' if selfcheck_failure else value
        element.fill.side_effect=fill_value
        page=MagicMock(set_content=AsyncMock(),goto=AsyncMock(),wait_for_load_state=AsyncMock(),wait_for_url=AsyncMock(),evaluate=AsyncMock(return_value='synthetic-browser'))
        page.get_by_role.return_value=element;page.get_by_label.return_value=element
        page.get_by_text.return_value=element
        page.locator.return_value.wait_for=AsyncMock()
        if form_failure:page.locator.return_value.wait_for.side_effect=TimeoutError
        ordinary=page.locator.return_value
        page.locator.side_effect=lambda selector:element if selector=='#pulse-input-check' else ordinary
        if auth_status is not None or script_error or invalid_credentials:
            page.wait_for_url.side_effect=TimeoutError;page.url='https://ibtevolve.me.greythr.com/uas/portal/auth/login'
            page.locator.return_value.all_text_contents=AsyncMock(return_value=[])
            page.locator.return_value.first.get_attribute=AsyncMock(return_value='ng-valid')
            response_tasks=[]
            def on(event,callback):
                if event=='response' and auth_status is not None:response_tasks.append(asyncio.create_task(callback(types.SimpleNamespace(url='https://ibtevolve.me.greythr.com/uas/v1/initiate-login/PRIVATE-CHALLENGE',status=auth_status))))
                if event=='pageerror' and script_error:callback(RuntimeError(script_error))
            page.on.side_effect=on
            async def timeout(*args,**kwargs):
                for task in response_tasks:await task
                raise TimeoutError
            page.wait_for_url.side_effect=timeout
        if failure:page.goto.side_effect=RuntimeError(failure)
        context=MagicMock(pages=[page],new_page=AsyncMock(return_value=page),route=AsyncMock(),cookies=AsyncMock(return_value=cookies()),close=AsyncMock())
        browser=MagicMock(new_context=AsyncMock(return_value=context),close=AsyncMock())
        launch=AsyncMock(return_value=browser)
        persistent=AsyncMock(return_value=context)
        @asynccontextmanager
        async def factory():yield types.SimpleNamespace(chromium=types.SimpleNamespace(launch=launch,launch_persistent_context=persistent))
        module=types.ModuleType('playwright.async_api');module.async_playwright=factory;module.TimeoutError=TimeoutError
        test_profiles=Path(__file__).resolve().parents[3]/'work';test_profiles.mkdir(exist_ok=True)
        class TestProfile:
            def __init__(self,**kwargs):
                self.name=str(test_profiles/('test-browser-profile-'+uuid.uuid4().hex));Path(self.name).mkdir()
            def cleanup(self):Path(self.name).rmdir()
        with patch.dict(sys.modules,{'playwright.async_api':module}),patch.dict('os.environ',{'PULSE_GREYTHR_SERVERLESS_BROWSER':'1' if serverless else '0'}),patch('greythr_browser.executable',return_value=('/synthetic/chromium',{})),patch('greythr_browser.input_diagnostic',return_value='public probe'),patch('greythr_browser.tempfile.TemporaryDirectory',TestProfile):
            try:return await authenticate_async('synthetic-user','synthetic-password')
            finally:
                context.close.assert_awaited_once()
                if not serverless:browser.close.assert_awaited_once()
                if form_failure:element.click.assert_not_awaited()
                if selfcheck_failure:
                    page.goto.assert_not_awaited();element.fill.assert_awaited_once_with('pulse-input-self-check')
                selected=persistent if serverless else launch
                self.assertEqual(selected.call_args.kwargs['chromium_sandbox'],not serverless)
                if serverless:
                    self.assertFalse(Path(persistent.call_args.args[0]).exists())
                    self.assertNotIn('ignore_https_errors',persistent.call_args.kwargs)
                else:self.assertNotIn('ignore_https_errors',browser.new_context.call_args.kwargs)

    async def test_success_closes_browser_after_collecting_only_verified_state(self):
        value=await self.run_browser();self.assertEqual(value['auth_method'],'browser')

    async def test_explicit_serverless_config_still_closes_browser_and_keeps_tls(self):
        value=await self.run_browser(serverless=True);self.assertEqual(value['auth_method'],'browser')

    async def test_serverless_profile_is_deleted_after_vendor_failure(self):
        with self.assertRaises(SourceError):await self.run_browser(failure='PRIVATE-TOKEN',serverless=True)

    async def test_input_selfcheck_failure_stops_before_any_vendor_page_or_secret(self):
        with self.assertRaises(SourceError) as result:await self.run_browser(selfcheck_failure=True,serverless=True)
        self.assertIn('No credentials were entered or submitted',str(result.exception))

    async def test_private_browser_errors_do_not_reach_connection_status(self):
        with self.assertRaises(SourceError) as result:await self.run_browser('PRIVATE-PASSWORD PRIVATE-TOKEN https://vendor/?secret=PRIVATE')
        self.assertNotIn('PRIVATE',str(result.exception));self.assertIn('sign-in page',str(result.exception))

    async def test_auth_failure_reports_operation_status_without_challenge_identifier(self):
        with self.assertRaises(SourceError) as result:await self.run_browser(auth_status=403)
        self.assertIn('initiate-login returned HTTP 403',str(result.exception));self.assertNotIn('PRIVATE',str(result.exception))

    async def test_page_script_failures_report_a_fixed_class_without_private_text(self):
        with self.assertRaises(SourceError) as result:await self.run_browser(script_error='TypeError PRIVATE-PASSWORD PRIVATE-TOKEN')
        self.assertIn('TypeError',str(result.exception));self.assertNotIn('PRIVATE',str(result.exception))

    async def test_vendor_visible_credential_error_is_actionable_without_page_retention(self):
        with self.assertRaises(Challenge) as result:await self.run_browser(invalid_credentials=True)
        self.assertIn('rejected the saved username or password',str(result.exception))

    async def test_no_post_request_is_not_misreported_as_credential_rejection(self):
        with self.assertRaises(SourceError) as result:await self.run_browser(auth_status=200)
        self.assertIn('did not submit a credential request',str(result.exception))

    async def test_recreated_form_never_submits_credentials_and_closes_browser(self):
        with self.assertRaises(SourceError) as result:await self.run_browser(form_failure=True)
        self.assertIn('entered fields replaced or cleared',str(result.exception))
        self.assertNotIn('synthetic-password',str(result.exception))

    async def test_missing_fields_stop_before_loading_browser_runtime(self):
        with self.assertRaises(Challenge):await authenticate_async('','synthetic-password')

    async def test_multiline_saved_fields_stop_without_transmitting_credentials(self):
        with self.assertRaises(Challenge) as result:await authenticate_async('synthetic-user','synthetic-password\n')
        self.assertIn('unsupported line breaks',str(result.exception))
        self.assertNotIn('synthetic-password',str(result.exception))


if __name__=='__main__':unittest.main()
