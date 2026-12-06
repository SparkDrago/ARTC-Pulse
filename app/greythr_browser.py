"""Normal vendor sign-in in a disposable server-side browser; no frontend secrets."""
import asyncio,json,os,re,shutil,subprocess,sys,tarfile,tempfile,threading
from pathlib import Path
from urllib.parse import urlsplit
from source_clients import Challenge,SourceError

ORIGIN='https://ibtevolve.me.greythr.com'
HOSTS={'ibtevolve.me.greythr.com','uas.me.greythr.com','auth.me.greythr.com'}
ASSETS=Path(__file__).parent/'browser'
_bootstrap_lock=threading.Lock()


def available():
    return sys.platform=='linux' and os.environ.get('VERCEL')=='1' and (ASSETS/'chromium.br').is_file()


def permitted(url,navigation=False):
    try:
        parsed=urlsplit(url)
        if parsed.port not in (None,443) or parsed.username or parsed.password:return False
    except ValueError:return False
    if parsed.scheme in ('data','blob','about'):return not navigation
    if parsed.scheme!='https':return False
    host=parsed.hostname or ''
    return host in HOSTS or (not navigation and host.endswith('.cdn.greythr.com'))


def configure_fonts(target):
    """Point Fontconfig at the actual extracted tree, not Lambda defaults."""
    from xml.sax.saxutils import escape
    directory=target/'fonts/fonts'
    if not (directory/'Open_Sans/OpenSans-Regular.ttf').is_file():
        raise SourceError('GreytHR cloud browser fonts are incomplete; no login was attempted')
    cache=target/'font-cache';cache.mkdir(mode=0o700 if os.name=='posix' else 0o777,exist_ok=True)
    config=target/'fonts/fonts.conf'
    config.write_text('<?xml version="1.0"?><fontconfig><dir>'+escape(str(directory))+'</dir><cachedir>'+escape(str(cache))+'</cachedir><alias><family>sans-serif</family><prefer><family>Open Sans</family></prefer></alias></fontconfig>',encoding='utf-8')
    return {'FONTCONFIG_PATH':str(config.parent),'FONTCONFIG_FILE':str(config)}


def executable():
    """Inflate integrity-pinned public assets only, outside the signed-in profile."""
    import playwright
    node=Path(playwright.__file__).parent/'driver/node'
    target=Path(tempfile.gettempdir())/'pulse-chromium-153'
    with _bootstrap_lock:
        if not (target/'.ready').is_file():
            target.mkdir(mode=0o700,exist_ok=True)
            try:
                subprocess.run([str(node),str(ASSETS/'inflate.cjs'),str(ASSETS),str(target)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=45)
                for name,folder in (('al2023','al2023'),('fonts','fonts'),('swiftshader','.')):
                    with tarfile.open(target/(name+'.tar')) as archive:
                        if sum(m.size for m in archive.getmembers())>150_000_000:raise ValueError('Browser library size limit')
                        archive.extractall(target/folder,filter='data')
                    (target/(name+'.tar')).unlink()
                (target/'chromium').chmod(0o700);(target/'.ready').write_text('153.0.0')
            except Exception:
                if target.parent==Path(tempfile.gettempdir()):shutil.rmtree(target,ignore_errors=True)
                raise SourceError('GreytHR cloud browser could not initialize its verified runtime') from None
        fonts=configure_fonts(target)
    # The browser does not need Pulse's database/encryption/provider secrets.
    environment={k:os.environ[k] for k in ('PATH','LANG','LC_ALL','TZ','TMPDIR','LD_LIBRARY_PATH') if k in os.environ}
    environment['HOME']=str(target)
    environment['LD_LIBRARY_PATH']=str(target/'al2023/lib')+(':'+environment['LD_LIBRARY_PATH'] if environment.get('LD_LIBRARY_PATH') else '')
    environment.update(fonts)
    return str(target/'chromium'),environment


def cookie_state(values):
    result=[]
    for item in values:
        domain=item.get('domain','')
        if domain.lstrip('.') not in HOSTS or not item.get('secure') or item.get('path','').startswith('//'):continue
        expires=item.get('expires',-1)
        result.append(dict(version=0,name=item['name'],value=item['value'],port=None,port_specified=False,
            domain=domain,domain_specified=domain.startswith('.'),domain_initial_dot=domain.startswith('.'),
            path=item.get('path','/'),path_specified=True,secure=True,expires=int(expires) if expires>0 else None,
            discard=expires<=0,comment=None,comment_url=None,rest={'HttpOnly':None} if item.get('httpOnly') else {},rfc2109=False))
    token=next((c['value'] for c in result if c['name']=='access_token' and c['domain'].lstrip('.')=='ibtevolve.me.greythr.com'),'')
    csrf=next((c['value'] for c in result if c['name']=='csrf-token' and c['domain'].lstrip('.')=='ibtevolve.me.greythr.com'),'')
    if not token or not csrf:raise Challenge('login','GreytHR browser sign-in did not establish a verified roster session; previous roster kept')
    return {'cookies':result,'access_token':token,'auth_method':'browser'}


def login_outcome(payload):
    """Classify vendor auth messages without retaining names, contacts or text."""
    if not isinstance(payload,dict):return None
    error=payload.get('errorState')
    known={'DEFAULT_LOGIN_FAILURE':'credentials','DISALLOWED_IPADDRESS':'network-policy',
        'DISALLOWED_EMPLOYEE_LOGIN':'tenant-policy','PASSWORD_EXPIRED':'password-change',
        'ACCOUNT_DISABLED':'account-unavailable','INTERNAL_SERVER_ERROR':'vendor-error','OTP_FAILURE':'verification'}
    if isinstance(error,str) and error in known:return known[error]
    if payload.get('loginType')=='SERVER_ERROR':return 'vendor-error'
    message=payload.get('message');text=message.casefold() if isinstance(message,str) else ''
    redirect=payload.get('redirectUrl');path=urlsplit(redirect).path if isinstance(redirect,str) else ''
    if '/mfa' in path or any(t in text for t in ('one time password','verification code','two-factor')):return 'verification'
    if any(t in text for t in ('outside','domain','origin')):return 'tenant-policy'
    if any(t in text for t in ('already logged','another session','existing session','session limit')):return 'session-conflict'
    if 'password' in text and any(t in text for t in ('expired','change','reset')):return 'password-change'
    if any(t in text for t in ('locked','disabled','inactive')):return 'account-unavailable'
    if any(t in text for t in ('invalid','incorrect','not match','not found','not valid','wrong','not exist')):return 'credentials'
    if redirect:return 'redirect'
    if text:return 'rejected'
    return None


def input_diagnostic(binary,environment):
    """One public-only subprocess probe; it receives no credentials or app env."""
    import playwright
    code=r'''
import asyncio,sys,tempfile
from playwright.async_api import async_playwright
async def probe():
    async with async_playwright() as driver:
        with tempfile.TemporaryDirectory(prefix='pulse-public-browser-probe-') as profile:
            context=None
            try:
                context=await driver.chromium.launch_persistent_context(profile,executable_path=sys.argv[1],headless=True,chromium_sandbox=False,args=['--disable-dev-shm-usage','--disable-gpu','--single-process','--no-zygote','--in-process-gpu','--disable-webgl'],timeout=15000)
                page=context.pages[0]
                await page.set_content('<input id="probe">',timeout=5000)
                await page.locator('#probe').fill('public-synthetic-input',timeout=5000)
                print('public probe input retained: '+str(await page.locator('#probe').input_value()=='public-synthetic-input'))
            finally:
                if context:await context.close()
try:asyncio.run(asyncio.wait_for(probe(),timeout=25))
except Exception as error:print(type(error).__name__+': '+str(error),file=sys.stderr)
'''
    try:
        env={**environment,'DEBUG':'pw:browser','PYTHONPATH':str(Path(playwright.__file__).resolve().parents[1])}
        result=subprocess.run([sys.executable,'-c',code,binary],env=env,capture_output=True,timeout=35)
    except Exception:return 'public browser probe did not complete'
    lines=(result.stderr+result.stdout).decode('utf-8','replace').splitlines()
    technical=[line for line in lines if any(term in line.lower() for term in ('fatal','prctl','shared librar','undefined symbol','zygote','process did exit','signal='))
        and not re.search(r'password|token|cookie|secret|https?:|launching>',line,re.I)]
    return technical[0][-400:] if technical else 'public browser probe supplied no native crash detail'


async def authenticate_async(username,password):
    if not isinstance(username,str) or not username.strip() or not isinstance(password,str) or not password:
        raise Challenge('login','Enter both working GreytHR login fields in Connections; previous roster kept')
    if any(c in username+password for c in ('\r','\n','\t','\x00')):
        raise Challenge('login','The saved GreytHR login contains unsupported line breaks or control characters. Re-enter both working fields in Connections; previous roster kept')
    from playwright.async_api import async_playwright,TimeoutError as BrowserTimeout
    binary,environment=executable();phase='startup';browser=None;context=None;profile=None
    login_status=None;blocked_host=None;auth_statuses={};script_errors=[];outcome=None;login_submitted=False;login_reply='not received'
    try:
        async with async_playwright() as driver:
            try:
                # Off by default. Enable only after explicit supervisor approval
                # to rely on Vercel's isolation for this disposable browser.
                serverless=os.environ.get('PULSE_GREYTHR_SERVERLESS_BROWSER')=='1'
                arguments=['--disable-dev-shm-usage','--disable-gpu']
                if serverless:arguments+=['--single-process','--no-zygote','--in-process-gpu','--disable-webgl']
                options=dict(executable_path=binary,headless=True,chromium_sandbox=not serverless,args=arguments,env=environment,timeout=30000)
                if serverless:
                    # Single-process serverless Chromium cannot reliably host
                    # a second/incognito context. This profile belongs only to
                    # this disposable browser process and is always deleted.
                    profile=tempfile.TemporaryDirectory(prefix='pulse-greythr-')
                    if os.name=='posix':Path(profile.name).chmod(0o700)
                    context=await driver.chromium.launch_persistent_context(profile.name,**options,
                        timezone_id='Asia/Dubai',accept_downloads=False,service_workers='block')
                else:
                    browser=await driver.chromium.launch(**options)
                    context=await browser.new_context(timezone_id='Asia/Dubai',accept_downloads=False,service_workers='block')
                async def route(request_route):
                    nonlocal blocked_host,login_submitted
                    request=request_route.request
                    if urlsplit(request.url).path.rstrip('/')=='/uas/v1/login' and request.method=='POST':login_submitted=True
                    if permitted(request.url,navigation=request.is_navigation_request()):await request_route.continue_()
                    else:
                        if request.is_navigation_request() or request.resource_type in ('xhr','fetch'):
                            host=urlsplit(request.url).hostname or ''
                            blocked_host=host if re.fullmatch(r'[a-z0-9.-]+\.greythr\.com',host) else 'unapproved host'
                        await request_route.abort()
                await context.route('**/*',route)
                page=context.pages[0] if serverless and context.pages else await context.new_page()
                page.set_default_timeout(20000);phase='input self-check'
                async def response_status(response):
                    nonlocal login_status,outcome,login_reply
                    parsed=urlsplit(response.url)
                    if parsed.hostname in HOSTS:
                        if parsed.path.rstrip('/')=='/uas/v1/login' and response.request.method=='POST':
                            login_status=response.status
                            try:
                                payload=await response.json();outcome=login_outcome(payload)
                                login_reply='JSON object' if isinstance(payload,dict) else 'non-object JSON'
                            except Exception:login_reply='unreadable response'
                        for operation in ('session-config','initiate-login','login-page','login','token-request'):
                            if parsed.path.startswith('/uas/v1/') and operation in parsed.path.split('/'):auth_statuses[operation]=response.status
                page.on('response',response_status)
                def script_error(error):
                    text=str(error).casefold()
                    kind='password encryption' if any(t in text for t in ('rsa','oaep','encrypt','too long','getrandomvalues')) else next((t for t in ('TypeError','ReferenceError','SecurityError','SyntaxError') if t.casefold() in text),'script error')
                    script_errors.append(kind)
                page.on('pageerror',script_error)
                # Verify the packaged browser's input support using synthetic
                # markup before loading any vendor page or entering a secret.
                await page.set_content('<input id="pulse-input-check" aria-label="Input self-check">')
                probe=page.locator('#pulse-input-check')
                await probe.fill('pulse-input-self-check')
                if await probe.input_value()!='pulse-input-self-check':
                    raise SourceError('GreytHR cloud browser failed its input self-check. No credentials were entered or submitted; previous roster kept')
                phase='sign-in page'
                await page.goto(ORIGIN+'/',wait_until='domcontentloaded',timeout=40000)
                await page.get_by_role('textbox',name='Login ID',exact=True).wait_for()
                # The first visible form can precede the asynchronous tenant /
                # login-challenge initialization. Let that navigation settle
                # before entering either field, rather than losing both values.
                try:await page.wait_for_load_state('networkidle',timeout=15000)
                except BrowserTimeout:pass
                for entry_attempt in range(2):
                    fields=((page.get_by_role('textbox',name='Login ID',exact=True),username),(page.get_by_label('Password',exact=True),password))
                    for index,(field,value) in enumerate(fields):
                        label='Login ID' if index==0 else 'Password'
                        await field.fill(value)
                        if await field.input_value()!=value:
                            raise SourceError('GreytHR could not retain '+label+' during browser field entry. No credential request was submitted; previous roster kept')
                        await field.press('Tab')
                        if await field.input_value()!=value:
                            raise SourceError('GreytHR cleared '+label+' when leaving its field. No credential request was submitted; previous roster kept')
                    # Never click Login until Angular has accepted both fields.
                    try:await page.locator('form.ng-valid').wait_for(timeout=5000)
                    except BrowserTimeout:
                        if entry_attempt==0:
                            try:await page.wait_for_load_state('networkidle',timeout=10000)
                            except BrowserTimeout:pass
                            continue
                        retained=[await field.input_value()==value for field,value in fields]
                        detail='entered fields retained' if all(retained) else 'entered fields replaced or cleared'
                        raise SourceError('GreytHR did not initialize its sign-in form ('+detail+'). No credential request was submitted; previous roster kept') from None
                    else:break
                phase='normal sign-in';await page.get_by_role('button',name='Login',exact=True).click()
                try:
                    await page.wait_for_url(re.compile(r'^https://ibtevolve\.me\.greythr\.com/(?:v[23](?:/|$)|$)'),timeout=45000,wait_until='domcontentloaded')
                except BrowserTimeout:
                    parsed=urlsplit(page.url)
                    if blocked_host:raise SourceError('GreytHR browser sign-in redirected to '+blocked_host+'; the connection stopped before following it') from None
                    if login_status and login_status>=400:raise Challenge('login',f'GreytHR browser credential verification returned HTTP {login_status}; previous roster kept') from None
                    # The vendor renders its ordinary credential error above
                    # the form, outside error-container. Read that exact visible
                    # signal without saving page content or entered fields.
                    if await page.get_by_text('Invalid User ID or Password. Please try again.',exact=True).is_visible():outcome='credentials'
                    rejected={
                        'credentials':'GreytHR rejected the saved username or password. Update both GreytHR fields in Connections; previous roster kept',
                        'tenant-policy':'GreytHR rejected the saved login for this tenant/domain. Verify the account belongs to the configured GreytHR tenant; previous roster kept',
                        'network-policy':'GreytHR blocks sign-in from this network/IP. Its administrator must allow the cloud connection; previous roster kept',
                        'vendor-error':'GreytHR reported an internal sign-in error. Check normal GreytHR access before reconnecting; previous roster kept',
                        'session-conflict':'GreytHR reported an existing-session limit. Review the active GreytHR sessions before reconnecting; previous roster kept',
                        'password-change':'GreytHR requires a password change. Complete it on GreytHR, then update the saved connection; previous roster kept',
                        'account-unavailable':'GreytHR reported that the saved account is locked, disabled or inactive. Verify account access on GreytHR; previous roster kept',
                        'verification':'GreytHR requires interactive verification for the new cloud-browser session; previous roster kept',
                        'rejected':'GreytHR returned a sign-in rejection in its login response; previous roster kept'}
                    if outcome in rejected:raise Challenge('login',rejected[outcome]) from None
                    if '/mfa' in parsed.path:raise Challenge('login','GreytHR requires interactive verification for the new cloud-browser session; previous roster kept') from None
                    errors=await page.locator('error-container').all_text_contents()
                    text=' '.join(errors).casefold()
                    if any(term in text for term in ('invalid','incorrect','not match','locked','disabled')):
                        raise Challenge('login','GreytHR did not accept the saved browser login. Re-enter the working GreytHR credentials in Connections; previous roster kept') from None
                    if any(term in text for term in ('something went wrong','try again','unable','failed')):
                        raise SourceError('GreytHR displayed a sign-in error in its own page. Previous roster kept.') from None
                    stage='login form' if '/auth/login' in parsed.path else 'OAuth return' if '/auth/' in parsed.path else 'tenant page'
                    failed=next(((op,status) for op,status in auth_statuses.items() if status>=400),None)
                    if failed:raise SourceError('GreytHR browser '+failed[0]+' returned HTTP '+str(failed[1])+'; previous roster kept') from None
                    if script_errors:raise SourceError('GreytHR login page stopped with a '+script_errors[0]+' failure before completing authentication; previous roster kept') from None
                    if not login_submitted:raise SourceError('GreytHR login form did not submit a credential request. No credential rejection was confirmed; previous roster kept') from None
                    form_class=await page.locator('form').first.get_attribute('class')
                    form_state='invalid form' if 'ng-invalid' in (form_class or '') else 'form ready'
                    diagnostic=(', '.join(op+' '+str(status) for op,status in auth_statuses.items()) or 'no authentication response')+'; credential reply '+login_reply
                    raise Challenge('login','GreytHR sign-in stopped at the '+stage+' ('+form_state+'; '+diagnostic+'); previous roster kept') from None
                phase='roster initialization'
                await page.goto(ORIGIN+'/v3/portal/ess/attendance/shift-roster',wait_until='domcontentloaded',timeout=35000)
                await page.get_by_role('heading',name='Shift Roster',exact=True).wait_for(timeout=25000)
                for attempt in range(20):
                    values=await context.cookies(ORIGIN+'/v3/api/attendance/shift/roster/data')
                    try:state=cookie_state(values)
                    except Challenge:
                        if attempt==19:raise
                        await asyncio.sleep(0.5)
                    else:return {**state,'browser_user_agent':await page.evaluate('navigator.userAgent')}
            finally:
                try:
                    if context:await asyncio.wait_for(context.close(),timeout=5)
                finally:
                    try:
                        if browser:await asyncio.wait_for(browser.close(),timeout=5)
                    finally:
                        if profile:profile.cleanup()
    except (Challenge,SourceError):raise
    except Exception as error:
        # Browser errors can echo URLs, tokens, form content or vendor responses.
        # Expose only the fixed phase. Never enable tracing, screenshots or HAR.
        if phase=='input self-check':
            text=str(error).casefold()
            kind='browser closed' if any(t in text for t in ('target closed','has been closed','page crashed')) else 'timeout' if 'timeout' in text else type(error).__name__
            native=re.findall(r'\[err\]\s+([^\r\n]+)',str(error))
            native=[line for line in native if any(t in line.lower() for t in ('fatal','prctl','shared librar','undefined symbol','zygote','signal')) and not re.search(r'password|token|cookie|secret|https?:',line,re.I)]
            if native:kind+='; '+native[0][:300]
            elif os.environ.get('PULSE_GREYTHR_SERVERLESS_BROWSER')=='1':kind+='; '+input_diagnostic(binary,environment)
            raise SourceError('GreytHR cloud browser input self-check failed ('+kind+'). No credentials were entered or submitted; previous roster kept') from None
        if phase=='startup' and any(t in str(error).lower() for t in ('no usable sandbox','running as root without --no-sandbox','failed to move to new namespace','operation not permitted')):
            raise SourceError('GreytHR cloud browser cannot start its process sandbox on this host. No login was attempted; previous roster kept.') from None
        if phase=='startup':
            # Startup precedes navigation/form entry. Retain a bounded native
            # runtime failure, but exclude URLs and any secret-looking fields.
            errors=re.findall(r'\[err\]\s+([^\r\n]+)',str(error))
            errors=[line for line in errors if any(t in line.lower() for t in ('fatal','prctl','shared librar','undefined symbol','zygote')) and not re.search(r'password|token|cookie|secret|https?:',line,re.I)]
            if errors:raise SourceError('GreytHR cloud browser startup failed: '+errors[0][:300]+'. No login was attempted; previous roster kept.') from None
        raise SourceError('GreytHR cloud browser stopped during '+phase+'. Previous roster kept.') from None


def authenticate(username,password):
    if not available():raise SourceError('GreytHR cloud browser is unavailable in this runtime')
    try:return asyncio.run(asyncio.wait_for(authenticate_async(username,password),timeout=150))
    except asyncio.TimeoutError:raise SourceError('GreytHR cloud browser timed out; previous roster kept') from None
    except (Challenge,SourceError):raise
    except Exception:raise SourceError('GreytHR cloud browser runtime is unavailable; previous roster kept') from None
