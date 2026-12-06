import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
from vault import Vault, protect
from source_clients import Twixor, BrightPattern, Challenge, SourceError, rpc, rpc_strings, STRING, day_bounds, SameHostRedirect
from bp_reports import payload
from connections import Connections
from test_pilot import TestDirectory


class SourceTests(unittest.TestCase):
    def test_dates_use_complete_dubai_day(self):
        start, end = day_bounds('2026-10-10')
        self.assertEqual(int(start.timestamp()*1000),1791576000000)
        self.assertEqual(int(end.timestamp()*1000),1791662400000)
        with self.assertRaises(ValueError): day_bounds('../../secrets')

    def test_twixor_refreshes_download_id_and_end_of_day(self):
        client = Twixor({'token':'secret-token'})
        requests=[]
        def request(path, data=None, headers=None):
            requests.append((path,headers))
            return b'PKxlsx-test',{}
        with patch.object(client,'check',side_effect=['fresh-1','fresh-2']), patch.object(client,'request',side_effect=request):
            client.download('2026-10-10',3)
            client.download('2026-10-10',4)
        from urllib.parse import parse_qs,urlsplit
        first=parse_qs(urlsplit(requests[0][0]).query)
        second=parse_qs(urlsplit(requests[1][0]).query)
        self.assertEqual(first['endDate'],['2026-10-10T19:59:59.999'])
        self.assertEqual(first['x-access-id'],['fresh-1'])
        self.assertEqual(second['x-access-id'],['fresh-2'])

    def test_twixor_rejects_login_html_as_export(self):
        client=Twixor({'token':'test'})
        with patch.object(client,'check',return_value='id'),patch.object(client,'request',return_value=(b'<html>Login</html>',{})):
            with self.assertRaises(SourceError):client.download('2026-10-10',3)

    def test_otp_uses_captured_transaction(self):
        client=Twixor({'challenge':{'id':'mfa-transaction','type':'totp'}})
        with patch.object(client,'json',return_value={'status':True,'response':{'token':'new'}}) as req,patch.object(client,'check'):
            client.login('','',otp='123456')
        self.assertEqual(req.call_args.args[1],{'securityCode':'123456','authType':'totp','id':'mfa-transaction'})
        self.assertEqual(client.token,'new')

    def test_rpc_escapes_delimiters(self):
        b=rpc('login','policy','iface',[(STRING,'a|b\\c')]).decode()
        self.assertIn('a\\!b\\\\c',b)
        self.assertTrue(b.startswith('7|0|'))

    def test_brightpattern_job_poll_and_download(self):
        c=BrightPattern()
        job='3776c9a0-7bb3-467a-bb3e-046e6b5fbb78'
        responses=[f'//OK[1,["{job}"],2,7]'.encode(),b'//OK[1,["QUEUED"],2,7]',b'//OK[1,["DONE"],2,7]']
        with patch.object(c,'call',side_effect=responses),patch.object(c,'token',return_value='current'),patch.object(c,'request',return_value=(b'Agent,Calls\nA,1',{})) as req,patch('source_clients.time.sleep'):
            self.assertEqual(c.run(b'payload'),b'Agent,Calls\nA,1')
        self.assertIn('token=current',req.call_args.args[0])

    def test_bp_login_extracts_session_not_user_properties(self):
        c=BrightPattern()
        token='11111111-2222-3333-4444-555555555555'
        response=('//OK'+json.dumps([0,2,1,['com.brightpattern.webcfg.shared.usr.UserLoginData/123',token],0,7])).encode()
        with patch.object(c,'request',return_value=(b'',{})),patch.object(c,'call',return_value=response),patch.object(c,'check'):
            c.login('USER','password')
        self.assertEqual(c.token(),token)

    def test_bp_check_allows_empty_user_properties(self):
        c=BrightPattern()
        response=b'//OK[0,2,1,["com.brightpattern.webcfg.shared.usr.UserLoginData/123","token"],0,7]'
        with patch.object(c,'token',return_value='token'),patch.object(c,'call',return_value=response):
            self.assertTrue(c.check())

    def test_all_bp_report_dates_are_dynamic(self):
        c=BrightPattern()
        with patch.object(c,'token',return_value='current'):
            for name in ('aux','surveys','login_logout'):
                b=payload(c,'2026-10-10',name).decode()
                self.assertIn('1791576000000',b)
                self.assertIn('1791662400000',b)
                self.assertNotIn('1791748800000',b)
                self.assertIn('current',b)

    def test_exception_does_not_expose_response(self):
        with self.assertRaises(SourceError) as cm:rpc_strings(b'//EX["sensitive-token"]')
        self.assertNotIn('sensitive-token',str(cm.exception))

    def test_protocol_drift_is_actionable_and_does_not_disclose_payload(self):
        with self.assertRaisesRegex(SourceError,'updated its web protocol') as cm:
            rpc_strings(b'//EX["com.google.gwt.user.client.rpc.IncompatibleRemoteServiceException/123","private-token"]')
        self.assertNotIn('private-token',str(cm.exception))

    def test_redirect_does_not_leak_credentials(self):
        from urllib.request import Request
        r=Request('https://twixor.karix.ae/login',data=b'password=secret')
        with self.assertRaises(SourceError):SameHostRedirect().redirect_request(r,None,307,'',{},'https://other.example/login')


@unittest.skipUnless(os.name=='nt','Windows DPAPI')
class VaultTests(unittest.TestCase):
    def setUp(self):
        self.temp=TestDirectory()
        self.path=Path(self.temp.name)/'credentials.dpapi'
    def tearDown(self):self.temp.cleanup()

    def test_encrypted_roundtrip_and_forget(self):
        v=Vault(self.path)
        v.set('twixor',{'password':'private-secret','session':{'token':'private-token'}})
        self.assertNotIn(b'private-secret',self.path.read_bytes())
        self.assertEqual(Vault(self.path).read()['twixor']['password'],'private-secret')
        v.set('twixor',None)
        self.assertEqual(v.read(),{})

    def test_tampered_vault_fails_closed(self):
        v=Vault(self.path);v.set('x',{'secret':'test'})
        data=bytearray(self.path.read_bytes());data[-1]^=1;self.path.write_bytes(data)
        with self.assertRaises(RuntimeError):v.read()

    def test_public_status_never_returns_secrets(self):
        c=Connections(Path(self.temp.name));c.stop.set()
        c.vault.set('twixor',{'password':'private-secret','username':'private-email','session':{'token':'private-token'},'state':'connected'})
        text=json.dumps(c.status())
        for secret in ('private-secret','private-email','private-token'):self.assertNotIn(secret,text)


if __name__=='__main__':unittest.main()
