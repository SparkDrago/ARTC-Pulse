"""Small authenticated self-owned profile photos; never vendor/customer fixtures."""
import base64
import binascii
import json
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
import zlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from auth import Auth,avatar_png,AVATAR_LIMIT
from cloud_store import Database
from test_pilot import TestDirectory


def chunk(kind,value):
    return struct.pack('>I',len(value))+kind+value+struct.pack('>I',binascii.crc32(kind+value)&0xffffffff)

def image(width=2,height=2,color=6,extra=b'',pixels=None):
    header=struct.pack('>IIBBBBB',width,height,8,color,0,0,0)
    pixels=pixels if pixels is not None else (b'\x00'+b'\x99\xcc\xdd\xff'*width)*height
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+extra+chunk(b'IDAT',zlib.compress(pixels))+chunk(b'IEND',b'')

def encoded(value):return base64.b64encode(value).decode()


class ProfileTests(unittest.TestCase):
    def setUp(self):
        directory=TestDirectory();self.addCleanup(directory.cleanup)
        self.db=Database(sqlite_path=Path(directory.name)/'profiles.sqlite3');self.auth=Auth(self.db)
        self.env=patch.dict(os.environ,{'PULSE_DATA_KEY':'synthetic-profile-key-which-is-long-enough'});self.env.start();self.addCleanup(self.env.stop)
        with self.db.transaction() as db:
            for username,role in [('alpha','agent'),('beta','agent'),('supervisor','supervisor')]:
                db.execute('INSERT INTO pulse_users VALUES(?,?,?,?,?,?)',(username,'unused',role,'Synthetic Agent' if role=='agent' else None,1,0))
        self.actor={'username':'alpha','role':'agent'}

    def test_round_trip_is_small_encrypted_and_metadata_free(self):
        photo=image(extra=chunk(b'tEXt',b'Comment\x00private-camera-location'))
        result=self.auth.save_profile({'image':encoded(photo)},self.actor)
        self.assertTrue(result['saved']);self.assertEqual(len(result['avatar_version']),24)
        self.assertEqual(self.auth.profile(self.actor)['avatar_version'],result['avatar_version'])
        avatar=self.auth.avatar(self.actor)
        self.assertNotIn(b'private-camera-location',avatar);self.assertEqual(avatar_png(encoded(avatar)),avatar)
        with self.db.transaction() as db:stored=db.execute('SELECT image FROM pulse_profiles WHERE username=?',('alpha',)).fetchone()['image']
        self.assertNotIn(encoded(photo),stored);self.assertNotIn('PNG',stored)

    def test_only_self_can_change_a_photo_even_for_supervisors(self):
        for actor in [self.actor,{'username':'supervisor','role':'supervisor'}]:
            with self.assertRaisesRegex(ValueError,'own profile'):
                self.auth.save_profile({'username':'beta','image':encoded(image())},actor)
        with self.assertRaises(PermissionError):self.auth.avatar(self.actor,'beta')
        self.auth.save_profile({'image':encoded(image())},self.actor)
        self.assertEqual(self.auth.avatar({'username':'supervisor','role':'supervisor'},'alpha'),self.auth.avatar(self.actor))

    def test_remove_only_own_photo_and_version(self):
        self.auth.save_profile({'image':encoded(image())},self.actor)
        self.assertTrue(self.auth.save_profile({'remove':True},self.actor)['saved'])
        self.assertIsNone(self.auth.profile(self.actor)['avatar_version']);self.assertIsNone(self.auth.avatar(self.actor))

    def test_no_photo_does_not_require_encryption_configuration(self):
        with patch.dict(os.environ,{'PULSE_DATA_KEY':''}):
            self.assertIsNone(self.auth.avatar(self.actor))
            with self.assertRaisesRegex(ValueError,'secure storage'):
                self.auth.save_profile({'image':encoded(image())},self.actor)

    def test_rejects_remote_svg_corrupt_oversized_and_non_raster_content(self):
        bad=[None,'https://example.invalid/photo.png',encoded(b'<svg xmlns="http://www.w3.org/2000/svg"/>'),encoded(image()+b'trailing'),encoded(image(width=257)),encoded(b'\x89PNG\r\n\x1a\n'+b'0'*AVATAR_LIMIT),encoded(image()[:-8]+b'badcrc00')]
        for value in bad:
            with self.subTest(value_type=type(value).__name__):
                with self.assertRaises(ValueError):avatar_png(value)
        with self.assertRaises(ValueError):avatar_png(encoded(image(pixels=b'\x05'+b'0'*17)))
        with self.assertRaises(ValueError):avatar_png(encoded(image(pixels=b'0'*1_000_000)))
        with self.assertRaises(ValueError):avatar_png(encoded(image(extra=chunk(b'acTL',struct.pack('>II',1,0)))))
        # A second zlib stream must not be accepted after a complete raster.
        source=image();offset=8+25;size=struct.unpack('>I',source[offset:offset+4])[0]
        content=source[offset+8:offset+8+size]+zlib.compress(b'unknown')
        with self.assertRaises(ValueError):avatar_png(encoded(source[:offset]+chunk(b'IDAT',content)+chunk(b'IEND',b'')))

    def test_disabled_account_cannot_upload(self):
        with self.db.transaction() as db:db.execute('UPDATE pulse_users SET active=0 WHERE username=?',('alpha',))
        with self.assertRaisesRegex(ValueError,'no longer enabled'):self.auth.save_profile({'image':encoded(image())},self.actor)

    def test_archived_binding_can_be_disabled_but_not_reenabled(self):
        body={'username':'alpha','role':'agent','agent':'Synthetic Agent','active':False}
        self.auth.save_account(body,{'username':'supervisor'},roster=[])
        self.assertFalse(next(a for a in self.auth.accounts() if a['username']=='alpha')['active'])
        with self.assertRaisesRegex(ValueError,'active reporting agent'):
            self.auth.save_account({**body,'active':True},{'username':'supervisor'},roster=[])
        with self.assertRaises(ValueError):
            self.auth.save_account({**body,'username':'newperson','password':'synthetic-long-password'},{'username':'supervisor'},roster=[])


class ProfileUiTests(unittest.TestCase):
    def test_profile_controls_and_lean_account_navigation(self):
        static=Path(__file__).resolve().parents[1]/'app/static'
        session=(static/'session.js').read_text(encoding='utf-8')
        self.assertNotIn("['Hosting','/hosting']",session)
        self.assertIn("['My profile','/profile']",session)
        self.assertIn("pulse:shell-ready",session)
        script=(static/'profile.js').read_text(encoding='utf-8')
        self.assertIn("canvas.toDataURL('image/png')",script)
        self.assertIn('96*1024',script)
        self.assertIn("pulseFetch('/api/auth/profile',{image:pending},csrf)",script)
        html=(static/'accounts.html').read_text(encoding='utf-8')
        for value in ['account-search','account-role','account-state','account-dialog','aria-labelledby="account-dialog-title"']:
            self.assertIn(value,html)


if __name__=='__main__':unittest.main()
