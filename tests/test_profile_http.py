"""HTTP profile access, CSRF/origin guards and binary photo delivery."""
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from auth import Auth,AGENTS,digest
from cloud_api import Handler
from cloud_store import Database
from test_pilot import TestDirectory
from test_profiles import image,encoded


class ProfileHttpTests(unittest.TestCase):
    def setUp(self):
        directory=TestDirectory();self.addCleanup(directory.cleanup)
        self.db=Database(sqlite_path=Path(directory.name)/'profile-http.sqlite3');self.auth=Auth(self.db)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.server.pulse_db=self.db
        self.origin='http://127.0.0.1:'+str(self.server.server_port);self.server.pulse_origin=self.origin
        self.environment=patch.dict(os.environ,{'PULSE_PUBLIC_ORIGIN':self.origin,'PULSE_DATA_KEY':'synthetic-profile-http-key-long-enough'});self.environment.start();self.addCleanup(self.environment.stop)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        with self.db.transaction() as db:
            for username,role in [('alpha','agent'),('beta','agent'),('supervisor','supervisor')]:
                db.execute('INSERT INTO pulse_users VALUES(?,?,?,?,?,?)',(username,'unused',role,AGENTS[0] if role=='agent' else None,1,0))
                db.execute('INSERT INTO pulse_sessions VALUES(?,?,?,?)',(digest(username+'-token'),username,'synthetic-csrf',int(time.time())+3600))

    def request(self,path,body=None,username='alpha',csrf='synthetic-csrf',origin=None):
        headers={'Origin':origin or self.origin,'X-Pulse-Token':csrf}
        if username:headers['Cookie']='pulse_session='+username+'-token'
        if body is not None:headers['Content-Type']='application/json'
        req=Request(self.origin+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with urlopen(req) as result:return result.status,result.read(),result.headers
        except HTTPError as error:return error.code,error.read(),error.headers

    def test_agent_can_open_own_profile_and_cannot_manage_accounts(self):
        code,body,_=self.request('/profile');self.assertEqual(code,200);self.assertIn(b'profile-form',body)
        code,body,_=self.request('/api/auth/profile');self.assertEqual(code,200);self.assertEqual(json.loads(body)['username'],'alpha')
        self.assertEqual(self.request('/api/auth/accounts')[0],403)
        self.assertEqual(self.request('/api/auth/profile',username='')[0],401)

    def test_upload_is_csrf_and_origin_protected(self):
        body={'image':encoded(image())}
        self.assertEqual(self.request('/api/auth/profile',body,csrf='wrong')[0],403)
        self.assertEqual(self.request('/api/auth/profile',body,origin='https://other.example')[0],403)
        self.assertIsNone(self.auth.avatar({'username':'alpha','role':'agent'}))
        code,content,_=self.request('/api/auth/profile',body);self.assertEqual(code,200);self.assertTrue(json.loads(content)['saved'])
        self.assertIsNotNone(self.auth.avatar({'username':'alpha','role':'agent'}))

    def test_binary_image_is_authenticated_not_cacheable_and_own_or_supervisor_only(self):
        self.request('/api/auth/profile',{'image':encoded(image())})
        code,body,headers=self.request('/api/auth/avatar');self.assertEqual(code,200);self.assertEqual(headers['Content-Type'],'image/png');self.assertEqual(body[:8],b'\x89PNG\r\n\x1a\n')
        self.assertEqual(headers['Cache-Control'],'no-store');self.assertEqual(headers['X-Content-Type-Options'],'nosniff')
        self.assertEqual(self.request('/api/auth/avatar',username='')[0],401)
        self.assertEqual(self.request('/api/auth/avatar?username=alpha',username='beta')[0],403)
        self.assertEqual(self.request('/api/auth/avatar?username=alpha',username='supervisor')[0],200)
        self.assertEqual(self.request('/api/auth/profile',{'username':'beta','image':encoded(image())},username='supervisor')[0],400)

    def test_remove_profile_and_invalid_upload_never_creates_a_photo(self):
        self.assertEqual(self.request('/api/auth/profile',{'image':encoded(b'<svg/>' )})[0],400)
        self.assertEqual(self.request('/api/auth/avatar')[0],404)
        self.request('/api/auth/profile',{'image':encoded(image())})
        code,body,_=self.request('/api/bootstrap');self.assertEqual(code,200);self.assertTrue(json.loads(body)['user']['avatar_version'])
        self.assertEqual(self.request('/api/auth/profile',{'remove':True})[0],200)
        self.assertEqual(self.request('/api/auth/avatar')[0],404)


if __name__=='__main__':unittest.main()
