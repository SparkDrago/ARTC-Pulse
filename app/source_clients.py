"""Read-only vendor clients using verified TLS and authenticated sessions."""
import base64
import http.cookiejar
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
DUBAI = timezone(timedelta(hours=4))
STRING = 'java.lang.String/2004016611'


class SourceError(Exception):
    pass


class ReportExecutionError(SourceError):
    pass


class ProtocolChanged(SourceError):
    """The vendor deployed a new GWT client; serialization policies must be refreshed."""


class Cancelled(SourceError):
    pass


class Challenge(SourceError):
    def __init__(self, kind, message, data=None):
        super().__init__(message)
        self.kind, self.data = kind, data or {}


def day_bounds(day):
    start = datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=DUBAI)
    return start, start + timedelta(days=1)


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc or not newurl.startswith('https://'):
            raise SourceError('The source redirected to a different sign-in host; connection needs review')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HTTP:
    def __init__(self, origin, saved=None):
        self.origin = origin
        self.cookies = http.cookiejar.CookieJar()
        for c in (saved or {}).get('cookies', []):
            self.cookies.set_cookie(http.cookiejar.Cookie(**c))
        context = ssl.create_default_context(cafile=str(BASE / 'certs/public-roots.pem'))
        self.opener = urllib.request.build_opener(SameHostRedirect(),
            urllib.request.HTTPSHandler(context=context), urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, path, data=None, headers=None):
        if getattr(self, 'cancel_event', None) is not None and self.cancel_event.is_set():
            raise Cancelled('Collection cancelled. Saved reports and credentials were kept.')
        if not path.startswith('/') or path.startswith('//'):
            raise SourceError('Invalid source path')
        h = {'User-Agent': 'ARTC-local-report-collector/1.0', 'Referer': self.origin + '/', **(headers or {})}
        req = urllib.request.Request(self.origin + path, data=data, headers=h)
        try:
            with self.opener.open(req, timeout=20) as r:
                body = r.read(50_000_001)
                if len(body) > 50_000_000:
                    raise SourceError('Source export exceeds the 50 MB limit')
                return body, dict(r.headers)
        except urllib.error.HTTPError as e:
            status = e.code
            try:hint = e.read(2000) if status in (500, 599) else b''
            except Exception:hint = b''
            e.close()
            # GWT answers an unknown serialization policy with 599 / "not assignable
            # to IsSerializable". That is protocol drift, never a credential problem.
            if status in (500, 599) and (b'IsSerializable' in hint or b'IncompatibleRemoteService' in hint or b'SerializationPolicy' in hint):
                raise ProtocolChanged('BrightPattern updated its web protocol') from None
            if status in (401, 403):
                raise Challenge('login', 'The source session needs sign-in') from None
            raise SourceError(f'Source returned HTTP {status}') from None
        except (urllib.error.URLError, TimeoutError):
            raise SourceError('Could not securely reach the source. Retry the connection.') from None

    def json(self, path, form=None, headers=None):
        h = dict(headers or {})
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            h['Content-Type'] = 'application/x-www-form-urlencoded'
        b, _ = self.request(path, data, h)
        try:
            return json.loads(b)
        except (ValueError, UnicodeDecodeError):
            raise SourceError('Source did not return the expected JSON response') from None

    def cookie_state(self):
        keys = ('version','name','value','port','port_specified','domain','domain_specified',
                'domain_initial_dot','path','path_specified','secure','expires','discard','comment','comment_url')
        return [dict({k: getattr(c, k) for k in keys}, rest=c._rest, rfc2109=c.rfc2109) for c in self.cookies]


class Twixor(HTTP):
    def __init__(self, saved=None):
        super().__init__('https://twixor.karix.ae', saved)
        self.token = (saved or {}).get('token', '')
        self.challenge = (saved or {}).get('challenge', {})

    def state(self):
        return {'cookies': self.cookie_state(), 'token': self.token, 'challenge': self.challenge}

    def captcha(self):
        r = self.json('/account/captcha/generate?requestFrom=login')
        d = r.get('data') or {}
        self.challenge['captchaId'] = d.get('captchaId', '')
        return {'captcha': d.get('captcha', '')}

    def login(self, username, password, captcha='', otp='', replace_session=False):
        if otp:
            if not self.challenge.get('id'):
                raise SourceError('Sign in before submitting a verification code')
            r = self.json('/account/enterprise/login/twoFactorAuth/verifyCode',
                {'securityCode': otp, 'authType': self.challenge.get('type', 'totp'), 'id': self.challenge['id']})
        else:
            config = self.json('/assets/app-config.json')['environment']
            encrypted = password
            if config.get('encryption'):
                from cryptography.hazmat.primitives.serialization import load_der_public_key
                from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
                key = load_der_public_key(base64.b64decode(config['publicKey']))
                encrypted = base64.b64encode(key.encrypt(password.encode(), PKCS1v15())).decode()
            r = self.json('/account/enterprise/login/twoFactorAuth', {'email': username,
                'password': encrypted, 'captcha': captcha, 'captchaId': self.challenge.get('captchaId', ''),
                'removeExistingSession': str(replace_session).lower(), 'routePath': '', 'appId': 'MOC'})
        if not r.get('status'):
            message = r.get('message') or {}
            code = message.get('code') if isinstance(message, dict) else None
            if code == 41:
                raise Challenge('replace_session', 'Twixor requires ending an existing session. Use the replacement checkbox if you want to proceed.')
            if code == 2:
                raise Challenge('captcha', 'Enter the verification image shown below', self.captcha())
            raise SourceError('Twixor rejected sign-in. Check the credentials or required verification.')
        result = r.get('response') or {}
        if not result.get('token'):
            self.challenge.update({'id': result.get('id'), 'type': result.get('type', 'totp')})
            raise Challenge('otp', 'Twixor requires a verification code')
        self.token = result['token']
        self.challenge = {}
        self.check()

    def check(self):
        if not self.token:
            raise Challenge('login', 'Enter your Twixor credentials')
        r = self.json('/e/enterprise/download/getId', headers={'authentication-token': self.token})
        if not r.get('status') or not (r.get('data') or {}).get('accessId'):
            raise Challenge('login', 'Twixor session needs sign-in')
        return r['data']['accessId']

    def download(self, day, state, through=None):
        if state not in (3, 4):
            raise SourceError('Unsupported chat report')
        start, _ = day_bounds(day)
        _, end = day_bounds(through or day)
        if not 0<(end-start).days<=366:raise SourceError('Choose an ordered Twixor range of up to 366 days')
        utc = lambda d: d.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', '')
        query = {'perPage': 10, 'state': state, 'startDate': utc(start),
                 'endDate': utc(end - timedelta(milliseconds=1)), 'channelType': -1,
                 'clientOffset': -240, 'x-access-id': self.check()}
        if state == 3:
            query.update(departmentsRequired='true', tagsRequired='true')
        body, _ = self.request('/e/enterprise/chat/history/file?' + urllib.parse.urlencode(query),
                              headers={'authentication-token': self.token})
        if not body.startswith(b'PK'):
            raise SourceError('Twixor returned a response instead of an XLSX export')
        return body


def rpc(method, policy, interface, args=(), token=None):
    strings = []
    def idx(value):
        if value is None:
            return 0
        if value not in strings:
            strings.append(value)
        return strings.index(value) + 1
    base = 'https://artc.voxvantage.com/admin/tenantmgmt/'
    stream = [idx(base), idx(policy)]
    if token:
        stream += [idx('com.google.gwt.user.client.rpc.XsrfToken/4254043109'), idx(token)]
    stream += [idx(interface), idx(method), len(args)]
    stream += [idx(t) for t, v in args]
    stream += [idx(v) if t == STRING else int(v) for t, v in args]
    escape = lambda s: s.replace('\\','\\\\').replace('|','\\!').replace('\x00','\\0')
    return ('|'.join(map(str, [7, 2 if token else 0, len(strings)] + [escape(s) for s in strings] + stream)) + '|').encode()


def rpc_strings(body):
    text = body.decode('utf-8')
    if text.startswith('//EX'):
        if 'IncompatibleRemoteServiceException/' in text:
            raise ProtocolChanged('BrightPattern updated its web protocol. Pulse needs the current reporting adapter; reconnecting alone will not fix this.')
        if 'InvalidSessionError/' in text or 'LoginError/' in text or 'RpcTokenException/' in text:
            raise Challenge('login', 'BrightPattern sign-in was rejected or the session expired')
        if 'ReportExecutionError/' in text:
            raise ReportExecutionError('BrightPattern returned ReportExecutionError when fetching the report result. The server supplied no further detail.')
        raise SourceError('BrightPattern rejected the report request; its report definition or protocol needs review')
    if not text.startswith('//OK'):
        raise SourceError('Unexpected BrightPattern response')
    try:
        result = json.loads(text[4:])
    except ValueError:
        raise SourceError('Unsupported BrightPattern RPC response') from None
    return next((v for v in reversed(result) if isinstance(v, list)), [])


GWT_HEX = re.compile(r'[0-9A-F]{32}')
# Verified live against the tenant's admin client (build 5.36.4.12) on 11 Nov 2026:
# LoginService policy changed; QMReport policy unchanged. Newer builds are
# discovered automatically from the provider's own public client files.
BP_PROTOCOL = {'build': '5.36.4.12', 'permutation': 'B9BF4962B4502D2033061DC039ABF6CC',
               'login': '6C40168585970779AE6E0CC604BAFF5A', 'report': '710D721C262002122F68C18C4E0C6B54'}


def gwt_policies(script):
    """Map GWT service paths to serialization policy names in a compiled permutation."""
    text = script.replace("\\'", "'")
    calls = re.findall(r"\.call\(this,\w+\(\),('[^']{1,80}'|[\w$]{1,8}),'([0-9A-F]{32})',[\w$]+\)", text)
    names = {}
    def resolve(token):
        if token.startswith("'"):return token[1:-1]
        if token not in names:
            found = re.search(r"(?:^|[,;{\s])" + re.escape(token) + r"='([^']{1,80})'", text)
            names[token] = found.group(1) if found else None
        return names[token]
    result = {}
    for token, policy in calls:
        path = resolve(token)
        if path:result.setdefault(path, set()).add(policy)
    return result


class BrightPattern(HTTP):
    LOGIN_IFACE = 'com.brightpattern.webcfg.auth.client.presenter.LoginService'
    REPORT_IFACE = 'com.brightpattern.webcfg.sharedui.client.iface.QMReport'
    MODULE = '/admin/tenantmgmt/'

    def __init__(self, saved=None):
        super().__init__('https://artc.voxvantage.com', saved)
        stored = (saved or {}).get('protocol')
        valid = isinstance(stored, dict) and all(isinstance(stored.get(k), str) and GWT_HEX.fullmatch(stored[k]) for k in ('permutation', 'login', 'report'))
        self.protocol = dict(stored) if valid else dict(BP_PROTOCOL)
        self.discovered = False

    LOGIN_POLICY = property(lambda self: self.protocol['login'])
    REPORT_POLICY = property(lambda self: self.protocol['report'])
    PERMUTATION = property(lambda self: self.protocol['permutation'])

    def state(self):
        return {'cookies': self.cookie_state(), 'protocol': self.protocol}

    def token(self):
        return next((c.value for c in self.cookies if c.name == 'X-BP-SESSION-ID'), None)

    def discover(self, page=None):
        """Read current RPC policies from the provider's public admin client (no credentials sent)."""
        self.discovered = True
        page = page if page is not None else self.request('/admin/')[0]
        found = re.search(rb'tenantmgmt/tenantmgmt\.nocache\.js\?build=([0-9.]{3,20})', page)
        build = found.group(1).decode() if found else None
        loader = self.request(self.MODULE + 'tenantmgmt.nocache.js' + ('?build=' + build if build else ''))[0].decode('utf-8', 'replace')
        permutations = list(dict.fromkeys(GWT_HEX.findall(loader)))[:6]
        for permutation in permutations:
            try:script = self.request(self.MODULE + permutation + '.cache.js')[0].decode('utf-8', 'replace')
            except SourceError:continue
            services = gwt_policies(script)
            login, report = services.get('login', set()), services.get('service/qmReport', set())
            if len(login) == 1 and len(report) == 1:
                self.protocol = {'build': build or 'unknown', 'permutation': permutation, 'login': login.pop(), 'report': report.pop()}
                return self.protocol
        raise SourceError('BrightPattern updated its web protocol and Pulse could not read the new reporting client. Saved reports were kept; the adapter needs review.')

    def call(self, method, args=(), login=False, payload=None):
        def send():
            body = payload or rpc(method, self.LOGIN_POLICY if login else self.REPORT_POLICY,
                self.LOGIN_IFACE if login else self.REPORT_IFACE, args, self.token())
            raw = self.request(self.MODULE + ('login' if login else 'service/qmReport'), body,
                {'Content-Type': 'text/x-gwt-rpc; charset=UTF-8',
                 'Origin': self.origin, 'X-GWT-Module-Base': self.origin + self.MODULE,
                 'X-GWT-Permutation': self.PERMUTATION})[0]
            if raw.startswith(b'//EX') and b'IncompatibleRemoteServiceException/' in raw:raise ProtocolChanged('BrightPattern updated its web protocol')
            return raw
        try:
            return send()
        except ProtocolChanged:
            # A rejected policy means the server executed nothing, so one retry
            # with freshly discovered policies cannot duplicate a report job.
            if self.discovered:raise
            old = (self.LOGIN_POLICY, self.REPORT_POLICY)
            self.discover()
            if payload:
                for before, after in zip(old, (self.LOGIN_POLICY, self.REPORT_POLICY)):payload = payload.replace(before.encode(), after.encode())
            return send()

    def login(self, username, password, tenant='artc.voxvantage.com', **kwargs):
        page = self.request('/admin/')[0]
        build = re.search(rb'nocache\.js\?build=([0-9.]{3,20})', page)
        # A new provider build is detected before credentials are sent.
        if build and build.group(1).decode() != self.protocol.get('build'):self.discover(page)
        result = self.call('login', [(STRING, tenant), (STRING, username.lower()),
            (STRING, password), (STRING, 'en_US'), ('Z', False)], login=True)
        values = rpc_strings(result)
        # Deployed serializer: UserLoginData ends with UserDetails then
        # userProperties. UserDetails' final field is K (session token).
        # GWT streams are reversed, so the token reference is raw[1].
        raw = json.loads(result.decode()[4:])
        if values and 'UserLoginData/' in values[0] and isinstance(raw[1], int) and 0 < raw[1] <= len(values):
            token = values[raw[1] - 1]
            if re.fullmatch(r'[A-Fa-f0-9-]{36}', token):
                self.cookies.set_cookie(http.cookiejar.Cookie(0, 'X-BP-SESSION-ID', token,
                    None, False, 'artc.voxvantage.com', False, False, '/', True, True,
                    None, True, None, None, {}, False))
        self.check()

    def check(self):
        if not self.token():
            raise Challenge('login', 'Enter your BrightPattern credentials')
        result = self.call('isAuthenticated', login=True)
        values = rpc_strings(result)
        if not any('UserLoginData/' in v for v in values if isinstance(v,str)):
            raise Challenge('login', 'BrightPattern session needs sign-in')
        # The provider's AgentServer serializer uses host + sslPort. Never guess
        # hosts or send the reporting session to an arbitrary supplied URL.
        self.agent_server=None
        for value in values:
            if not isinstance(value,str) or not value.startswith('{'):continue
            try:server=json.loads(value)
            except ValueError:continue
            if isinstance(server,dict) and isinstance(server.get('agentServer'),dict):server=server['agentServer']
            if not isinstance(server,dict):continue
            host=server.get('host');port=server.get('sslPort')
            if isinstance(host,str) and re.fullmatch(r'[a-zA-Z0-9-]+\.voxvantage\.com',host) and type(port) is int and port in (443,8445):
                self.agent_server='wss://'+host+':'+str(port)+'/'
        return True

    def app_version(self):
        build=self.protocol.get('build','')
        return build if re.fullmatch(r'\d+\.\d+\.\d+\.\d+',build) else BP_PROTOCOL['build']

    def queue_login(self,username,password):
        """Normal Agent Desktop proxy sign-in; reporting XSRF is not a queue token."""
        client=HTTP(self.origin)
        body=urllib.parse.urlencode({'domain':'artc.voxvantage.com','username':username,'password':password,'appType':'Agent Desktop','appVersion':self.app_version()}).encode()
        raw,_=client.request('/agentdesktop/auth/proxy/login',body,{'Content-Type':'application/x-www-form-urlencoded'})
        try:value=json.loads(raw)
        except (ValueError,TypeError):raise SourceError('BrightPattern live sign-in returned an unrecognized response') from None
        token=value.get('session_id') if isinstance(value,dict) else None
        if not isinstance(token,str) or not re.fullmatch(r'[a-fA-F0-9-]{36}',token):
            raise Challenge('queue_session','BrightPattern live sign-in did not issue a session. Check live-supervision permission; an existing desktop session will not be taken over.')
        return token

    def run(self, payload, timeout=300, job=None, on_job=None):
        if not job:
            result = rpc_strings(self.call('runReport2', payload=payload))
            if len(result) != 1 or not re.fullmatch(r'[a-fA-F0-9-]{36}', result[0]):
                raise SourceError('BrightPattern did not return a report job ID')
            job = result[0]
            if on_job:on_job(job)
        elif not re.fullmatch(r'[a-fA-F0-9-]{36}',job):
            raise SourceError('Invalid saved BrightPattern report job')
        deadline = time.monotonic() + timeout
        status=[]
        while time.monotonic() < deadline:
            if getattr(self, 'cancel_event', None) is not None and self.cancel_event.is_set():
                raise Cancelled('Collection cancelled. Saved reports and credentials were kept.')
            status = rpc_strings(self.call('getReportStatus2', [(STRING, job)]))
            if getattr(self, 'report_progress', None):
                self.report_progress(' / '.join(status) + ' - ' + str(max(0, int(timeout - (deadline-time.monotonic())))) + 's elapsed')
            if status == ['DONE']:
                query = urllib.parse.urlencode({'id': job, 'token': self.token(), 'force': '', 'downloadId': ''})
                body, headers = self.request('/admin/tenantmgmt/download/rawreport?' + query)
                if b'<html' in body[:400].lower() or not body:
                    raise SourceError('BrightPattern returned a sign-in page instead of a report')
                if body.lstrip().startswith((b'{',b'[')) or 'application/json' in headers.get('Content-Type','').lower():
                    raise SourceError('BrightPattern marked the job done but returned an error response instead of a CSV report')
                return body
            if status not in (['QUEUED'], ['RUNNING'], ['IN_PROGRESS']):
                raise ReportExecutionError('BrightPattern report failed or returned an unknown status')
            if getattr(self, 'cancel_event', None) is not None:
                self.cancel_event.wait(2)
            else:
                time.sleep(2)
        raise SourceError('BrightPattern report is still '+('/'.join(status) or 'pending')+' after '+str(timeout)+' seconds. Its job is saved and will be resumed on retry.')
