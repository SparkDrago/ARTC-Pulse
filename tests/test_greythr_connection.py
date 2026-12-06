"""Offline GreytHR transport regression checks; no vendor credentials or calls."""
import io,json,sys,unittest,urllib.error,http.cookiejar
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from greythr import GreytHR
from source_clients import SourceError,Challenge

class Response:
    def __init__(self,body):self.body=body
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,*args):return self.body

class GreytHRConnectionTests(unittest.TestCase):
    def client(self):
        client=GreytHR({'access_token':'synthetic-token'})
        client.cookies.set_cookie(http.cookiejar.Cookie(0,'csrf-token','synthetic-csrf',None,False,'ibtevolve.me.greythr.com',False,False,'/',True,True,None,True,None,None,{},False))
        return client
    def error(self,status,body):return urllib.error.HTTPError('https://ibtevolve.me.greythr.com/v3/api/attendance/shift/roster/data',status,'rejected',{},io.BytesIO(body))
    def test_api_uses_complete_cookie_jar_and_tenant_request_context(self):
        client=self.client()
        client.cookies.set_cookie(http.cookiejar.Cookie(0,'tenant_session','synthetic-session',None,False,'ibtevolve.me.greythr.com',False,False,'/',True,True,None,True,None,None,{},False))
        captured=[]
        def open(req,timeout):
            client.cookies.add_cookie_header(req);captured.append(req)
            return Response(b'[]')
        with patch.object(client.opener,'open',side_effect=open):self.assertEqual(client.api('/v3/api/attendance/shift-roster/legends'),[])
        req=captured[0];self.assertIn('tenant_session=synthetic-session',req.get_header('Cookie'));self.assertIn('access_token=synthetic-token',req.get_header('Cookie'))
        self.assertFalse(req.has_header('Origin'));self.assertEqual(req.get_header('Referer'),client.origin+'/')
    def test_post_echoes_tenant_xsrf_cookie_without_leaking_it_to_auth_host(self):
        client=self.client()
        client.cookies.set_cookie(http.cookiejar.Cookie(0,'XSRF-TOKEN','synthetic%2Btoken',None,False,'ibtevolve.me.greythr.com',False,False,'/',True,True,None,True,None,None,{},False))
        req=client.tenant_request(client.origin+'/v3/api/attendance/shift/roster/data',{'page':1})
        self.assertEqual(req.get_header('X-xsrf-token'),'synthetic+token')
        self.assertEqual(req.get_header('Origin'),client.origin)
        other=client.tenant_request('https://auth.me.greythr.com/discovery')
        self.assertFalse(other.has_header('X-xsrf-token'));self.assertFalse(other.has_header('Cookie'))
        self.assertFalse(other.has_header('Origin'));self.assertFalse(other.has_header('X-requested-with'))
    def test_connection_check_rejects_roster_denial_even_when_legends_work(self):
        client=self.client()
        with patch.object(client.opener,'open',return_value=Response(b'')),patch.object(client,'api',side_effect=[[],Challenge('login','GreytHR roster HTTP 403')]) as api:
            with self.assertRaisesRegex(Challenge,'roster HTTP 403'):client.check()
        self.assertTrue(api.call_args.args[0].endswith('/shift/roster/data'))
    def test_ess_csrf_cookie_is_mirrored_in_the_roster_header(self):
        client=self.client()
        client.cookies.set_cookie(http.cookiejar.Cookie(0,'csrf-token','synthetic-csrf',None,False,'ibtevolve.me.greythr.com',False,False,'/',True,True,None,True,None,None,{},False))
        req=client.tenant_request(client.origin+'/v3/api/attendance/shift/roster/data',{'page':1})
        self.assertEqual(req.get_header('Csrf-token'),'synthetic-csrf')
        self.assertFalse(client.tenant_request('https://auth.me.greythr.com/oauth2/auth').has_header('Csrf-token'))
    def test_missing_ess_cookie_is_initialized_by_the_official_app_session_flow(self):
        client=GreytHR({'access_token':'synthetic-token'});seen=[]
        def open(req,timeout):
            seen.append(req.full_url)
            if req.full_url==client.origin+'/':return Response(b'<html></html>')
            if req.full_url.endswith('/v3/options'):
                client.cookies.set_cookie(http.cookiejar.Cookie(0,'csrf-token','synthetic-init',None,False,'ibtevolve.me.greythr.com',False,False,'/',True,True,None,True,None,None,{},False))
                return Response(b'{}')
            self.assertEqual(req.get_header('Csrf-token'),'synthetic-init')
            if req.full_url.endswith('/v3/login-status'):return Response(b'{"user":{"active":true}}')
            return Response(b'[]' if req.full_url.endswith('legends') else b'{"employees":[],"data":[]}')
        with patch.object(client.opener,'open',side_effect=open):self.assertEqual(client.check(),[])
        self.assertTrue(seen[0].endswith('/'));self.assertTrue(seen[1].endswith('/v3/options'));self.assertTrue(seen[2].endswith('/v3/login-status'));self.assertEqual(len(seen),5)
    def test_domain_and_csrf_failures_are_distinct_and_never_print_vendor_body(self):
        for detail,expected in [(b'origin not allowed PRIVATE-TOKEN','origin/domain policy'),(b'Invalid CSRF PRIVATE-TOKEN','session verification')]:
            client=self.client()
            with patch.object(client.opener,'open',side_effect=self.error(403,detail)):
                with self.assertRaisesRegex(SourceError,expected) as result:client.check()
            self.assertNotIn('PRIVATE',str(result.exception))
    def test_access_failure_names_roster_permission_and_status(self):
        client=self.client()
        with patch.object(client.opener,'open',side_effect=self.error(403,b'private account info')):
            with self.assertRaisesRegex(Challenge,'HTTP 403.*shift-roster permission'):client.check()
    def test_timeout_and_invalid_json_keep_private_response_out(self):
        client=self.client()
        with patch.object(client.opener,'open',side_effect=TimeoutError):
            with self.assertRaisesRegex(SourceError,'securely reach'):client.check()
        with patch.object(client.opener,'open',return_value=Response(b'<html>PRIVATE</html>')):
            with self.assertRaisesRegex(Challenge,'session expired') as result:client.check()
        self.assertNotIn('PRIVATE',str(result.exception))
    def test_login_failure_has_safe_step_status_without_secret_material(self):
        client=self.client()
        error=self.error(401,b'{"account":"PRIVATE","token":"PRIVATE"}')
        with patch('greythr.urllib.request.build_opener',return_value=Mock(open=Mock(side_effect=error))):
            with self.assertRaisesRegex(SourceError,'session configuration returned HTTP 401') as result:client.login('synthetic-user','synthetic-password')
        for secret in ('PRIVATE','synthetic-password','synthetic-user'):self.assertNotIn(secret,str(result.exception))
        self.assertEqual(list(client.cookies),[]);self.assertEqual(client.access_token,'')
    def test_roster_post_never_sends_an_unverified_session(self):
        client=GreytHR({'access_token':'synthetic-token'})
        with patch.object(client.opener,'open') as open:
            with self.assertRaisesRegex(Challenge,'verification cookie'):client.api('/v3/api/attendance/shift/roster/data',{'page':1})
        open.assert_not_called()
    def test_json_preference_cookie_does_not_hide_the_issued_csrf_cookie(self):
        client=self.client()
        client.cookies.set_cookie(http.cookiejar.Cookie(0,'preferences','{"view":"calendar"}',None,False,'ibtevolve.me.greythr.com',False,False,'/',True,True,None,True,None,None,{},False))
        req=client.tenant_request(client.origin+'/v3/api/attendance/shift/roster/data',{'page':1})
        self.assertEqual(req.get_header('Csrf-token'),'synthetic-csrf')

if __name__=='__main__':unittest.main()
