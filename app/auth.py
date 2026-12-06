"""Password accounts and revocable server-side sessions; no default credentials."""
import hashlib
import base64
import json
import os
import re
import secrets
import struct
import time
import zlib
import binascii
from http.cookies import SimpleCookie

from rosters import ACTIVE_QUALIFIERS as AGENTS  # single registry source
ITERATIONS=600000
PROFILE_SCHEMA=['CREATE TABLE IF NOT EXISTS pulse_profiles (username TEXT PRIMARY KEY, image TEXT NOT NULL, version TEXT NOT NULL)']
AVATAR_LIMIT=96*1024

def avatar_png(value):
    """Validate a small, non-interlaced PNG and discard all metadata.

    Canvas uploads are 8-bit RGB/RGBA PNGs. Verify every chunk checksum and the
    exact bounded raster stream rather than trusting an extension or MIME label.
    No SVG, remote URL, animation, palette or embedded ancillary data is retained.
    """
    if not isinstance(value,str) or len(value)>((AVATAR_LIMIT+2)//3)*4:
        raise ValueError('Choose a photo that can be resized below 96 KB')
    try: raw=base64.b64decode(value,validate=True)
    except (ValueError,binascii.Error):raise ValueError('Choose a PNG photo') from None
    if not 45<=len(raw)<=AVATAR_LIMIT or raw[:8]!=b'\x89PNG\r\n\x1a\n':
        raise ValueError('Choose a PNG photo below 96 KB')
    cursor=8;header=None;compressed=[];ended=False;data_ended=False;total=0
    while cursor<len(raw):
        if cursor+12>len(raw):raise ValueError('The photo is incomplete')
        size=struct.unpack('>I',raw[cursor:cursor+4])[0];kind=raw[cursor+4:cursor+8]
        if size>AVATAR_LIMIT or cursor+12+size>len(raw):raise ValueError('The photo is incomplete')
        content=raw[cursor+8:cursor+8+size];checksum=struct.unpack('>I',raw[cursor+8+size:cursor+12+size])[0]
        if binascii.crc32(kind+content)&0xffffffff!=checksum:raise ValueError('The photo is damaged')
        cursor+=size+12
        if header is None:
            if kind!=b'IHDR' or size!=13:raise ValueError('Choose a standard PNG photo')
            w,h,depth,color,compression,filtering,interlace=struct.unpack('>IIBBBBB',content)
            if not 1<=w<=256 or not 1<=h<=256 or depth!=8 or color not in (2,6) or (compression,filtering,interlace)!=(0,0,0):
                raise ValueError('Use a photo resized to at most 256 by 256 pixels')
            header=content;stride=1+w*(3 if color==2 else 4);expected=stride*h
        elif kind==b'IDAT':
            if data_ended:raise ValueError('Choose a standard PNG photo')
            compressed.append(content);total+=size
        elif kind==b'IEND':
            if size or not compressed or cursor!=len(raw):raise ValueError('The photo is incomplete')
            ended=True;break
        else:
            if compressed:data_ended=True
            # Unknown critical chunks, animation and alternate image structures
            # are rejected. Other ancillary metadata is deliberately discarded.
            if not kind[0]&32 or kind in (b'acTL',b'fcTL',b'fdAT'):
                raise ValueError('Choose a still PNG photo')
    if not ended or total>AVATAR_LIMIT:raise ValueError('The photo is incomplete')
    try:
        decoder=zlib.decompressobj();pixels=decoder.decompress(b''.join(compressed),expected+1)
        if len(pixels)!=expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
            raise ValueError('The photo has an invalid raster')
        if any(pixels[i] not in range(5) for i in range(0,expected,stride)):
            raise ValueError('The photo has an invalid raster')
    except zlib.error:raise ValueError('The photo is damaged') from None
    def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',binascii.crc32(kind+data)&0xffffffff)
    return raw[:8]+chunk(b'IHDR',header)+chunk(b'IDAT',zlib.compress(pixels,9))+chunk(b'IEND',b'')

def profile_cipher():
    from cryptography.fernet import Fernet
    key=os.environ.get('PULSE_DATA_KEY','')
    if len(key)<32:raise ValueError('Profile photos need secure storage configured by a supervisor')
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def password_hash(value):
    if not isinstance(value,str) or not 12<=len(value)<=200:
        raise ValueError('Use a password of 12 to 200 characters')
    salt=secrets.token_hex(16)
    return f'{ITERATIONS}:{salt}:'+hashlib.pbkdf2_hmac('sha256',value.encode(),bytes.fromhex(salt),ITERATIONS).hex()

def password_ok(value, encoded):
    try:
        n,salt,expected=encoded.split(':')
        return secrets.compare_digest(hashlib.pbkdf2_hmac('sha256',value.encode(),bytes.fromhex(salt),int(n)).hex(),expected)
    except (ValueError,AttributeError):
        return False

def clean_username(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{3,50}',value):
        raise ValueError('Username: 3 to 50 letters, numbers, dots, underscores or hyphens')
    return value.lower()

class Auth:
    def __init__(self, db, setup_key=None):
        self.db=db;self.setup_key=setup_key
        self.db.ensure_schema(PROFILE_SCHEMA)

    def setup_needed(self):
        with self.db.transaction() as db:
            return db.execute('SELECT COUNT(*) AS n FROM pulse_users').fetchone()['n']==0

    def setup(self, body):
        key=self.setup_key or os.environ.get('PULSE_SETUP_KEY','')
        if not key or len(key)<32 or not secrets.compare_digest(str(body.get('key','')),key):
            raise ValueError('Use the setup key configured for this deployment')
        name=clean_username(body.get('username'));encoded=password_hash(body.get('password'))
        with self.db.transaction() as db:
            # Lock a stable row, so two requests cannot both bootstrap.
            db.execute("INSERT INTO pulse_cache(key,value,updated) VALUES('setup-lock','{}',0) ON CONFLICT(key) DO UPDATE SET updated=0")
            if db.execute('SELECT COUNT(*) AS n FROM pulse_users').fetchone()['n']:
                raise ValueError('Setup is complete; sign in with the supervisor account')
            db.execute('INSERT INTO pulse_users VALUES(?,?,?,?,?,?)',(name,encoded,'supervisor',None,1,0))
        return {'saved':True}

    def login(self, body, ip):
        username=clean_username(body.get('username'))
        password=body.get('password','')
        if not isinstance(password,str) or len(password)>200:
            raise ValueError('Invalid username or password')
        bucket=digest(ip+'|'+username);ip_bucket=digest(ip+'|all');now=int(time.time())
        with self.db.transaction() as db:
            for b in (bucket,ip_bucket):
                row=db.execute('SELECT * FROM pulse_attempts WHERE bucket=?',(b,)).fetchone()
                if row and row['until_time']>now and row['count']>=10:
                    raise ValueError('Too many attempts; try again in 15 minutes')
                count=row['count']+1 if row and row['until_time']>now else 1
                db.execute('INSERT INTO pulse_attempts VALUES(?,?,?) ON CONFLICT(bucket) DO UPDATE SET count=excluded.count,until_time=excluded.until_time',(b,count,row['until_time'] if row and row['until_time']>now else now+900))
            user=db.execute('SELECT * FROM pulse_users WHERE username=?',(username,)).fetchone()
        # Equal work for unknown usernames; never disclose account existence.
        dummy=f'{ITERATIONS}:'+('00'*16)+':'+('00'*32)
        if not password_ok(password,user['password'] if user else dummy) or not user or not user['active']:
            raise ValueError('Invalid username or password')
        token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
        with self.db.transaction() as db:
            db.execute('INSERT INTO pulse_sessions VALUES(?,?,?,?)',(digest(token),username,csrf,now+8*3600))
            db.execute('DELETE FROM pulse_attempts WHERE bucket=?',(bucket,))
        return token,{'username':username,'role':user['role'],'agent':user['agent'],'must_change':bool(user['must_change']),'csrf':csrf}

    def session(self, cookie):
        try:
            c=SimpleCookie();c.load(cookie or '');token=c['pulse_session'].value
        except (KeyError,ValueError):
            return None
        with self.db.transaction() as db:
            row=db.execute('SELECT u.username,u.role,u.agent,u.must_change,s.csrf,p.version AS avatar_version FROM pulse_sessions s JOIN pulse_users u ON u.username=s.username LEFT JOIN pulse_profiles p ON p.username=u.username WHERE s.token=? AND s.expires>? AND u.active=1',(digest(token),int(time.time()))).fetchone()
            return dict(row) if row else None

    def logout(self,cookie):
        try:
            c=SimpleCookie();c.load(cookie or '')
            with self.db.transaction() as db:db.execute('DELETE FROM pulse_sessions WHERE token=?',(digest(c['pulse_session'].value),))
        except (KeyError,ValueError):pass

    def accounts(self):
        with self.db.transaction() as db:
            return [dict(r) for r in db.execute('SELECT u.username,u.role,u.agent,u.active,u.must_change,p.version AS avatar_version FROM pulse_users u LEFT JOIN pulse_profiles p ON p.username=u.username ORDER BY u.role,u.username').fetchall()]

    def profile(self,actor):
        with self.db.transaction() as db:
            row=db.execute('SELECT u.username,u.role,u.agent,p.version AS avatar_version FROM pulse_users u LEFT JOIN pulse_profiles p ON p.username=u.username WHERE u.username=? AND u.active=1',(actor['username'],)).fetchone()
        if not row:raise ValueError('This account is no longer enabled')
        return dict(row)

    def avatar(self,actor,username=None):
        name=clean_username(username or actor['username'])
        if name!=actor['username'] and actor.get('role')!='supervisor':raise PermissionError('Use your own profile photo')
        with self.db.transaction() as db:
            row=db.execute('SELECT p.image FROM pulse_profiles p JOIN pulse_users u ON p.username=u.username WHERE p.username=?',(name,)).fetchone()
        return profile_cipher().decrypt(row['image'].encode()) if row else None

    def save_profile(self,body,actor):
        # A supervisor manages access separately; photos are always self-owned.
        if body.get('username',actor['username'])!=actor['username']:
            raise ValueError('Update only your own profile photo')
        if body.get('remove') is True:
            with self.db.transaction() as db:db.execute('DELETE FROM pulse_profiles WHERE username=?',(actor['username'],))
            return {'saved':True,'avatar_version':None}
        image=avatar_png(body.get('image'));encoded=profile_cipher().encrypt(image).decode();version=secrets.token_hex(12)
        with self.db.transaction() as db:
            user=db.execute('SELECT active FROM pulse_users WHERE username=?',(actor['username'],)).fetchone()
            if not user or not user['active']:raise ValueError('This account is no longer enabled')
            db.execute('INSERT INTO pulse_profiles VALUES(?,?,?) ON CONFLICT(username) DO UPDATE SET image=excluded.image,version=excluded.version',(actor['username'],encoded,version))
        return {'saved':True,'avatar_version':version}

    def save_account(self,body,actor,roster=None):
        username=clean_username(body.get('username'));role=body.get('role','agent');agent=body.get('agent')
        if role not in ('agent','supervisor'):
            raise ValueError('Choose agent or supervisor access')
        if username==actor['username']:
            raise ValueError('Use Change password for your own account')
        encoded=password_hash(body.get('password')) if body.get('password') else None
        active=0 if body.get('active') is False else 1
        with self.db.transaction() as db:
            old=db.execute('SELECT * FROM pulse_users WHERE username=?',(username,)).fetchone()
            if role=='agent' and agent not in (AGENTS if roster is None else roster):
                # Archived bindings stay visible and may be disabled, but cannot
                # create or re-enable access to a retired reporting identity.
                if active or not old or old['agent']!=agent:
                    raise ValueError('Choose an active reporting agent, or disable this archived account')
            if not old and not encoded:raise ValueError('A new account needs a password')
            if old:db.execute('UPDATE pulse_users SET password=?,role=?,agent=?,active=?,must_change=? WHERE username=?',(encoded or old['password'],role,agent if role=='agent' else None,active,1 if encoded else old['must_change'],username))
            else:db.execute('INSERT INTO pulse_users VALUES(?,?,?,?,?,?)',(username,encoded,role,agent if role=='agent' else None,active,1))
            db.execute('DELETE FROM pulse_sessions WHERE username=?',(username,))
        return {'saved':True}

    def change_password(self,body,actor):
        with self.db.transaction() as db:
            old=db.execute('SELECT password FROM pulse_users WHERE username=?',(actor['username'],)).fetchone()
            if not old or not password_ok(body.get('current',''),old['password']):raise ValueError('Current password is incorrect')
            encoded=password_hash(body.get('password'))
            db.execute('UPDATE pulse_users SET password=?,must_change=0 WHERE username=?',(encoded,actor['username']))
            db.execute('DELETE FROM pulse_sessions WHERE username=?',(actor['username'],))
        return {'saved':True,'message':'Password changed. Sign in again.'}

def agent_report(result, name):
    """An allowlist, never UI-only hiding of another agent's details."""
    league=result.get('podium',result)
    own=next((a for a in league.get('agents',[]) if a['name']==name),None)
    shared=[]
    for a in league.get('agents',[]):
        if a['name']==name:
            shared.append(a)
        else:
            badges=[{k:v for k,v in b.items() if k in ('name','period','from','to','state','icon','icon_key','family','tier','role','milestone','criterion','target')} for b in a.get('achievements',[])]
            career={k:v for k,v in a.get('career',{}).items() if k in ('xp','level','title','chapter','chapters','group','next_xp','level_start_xp','progress','state')}
            shared.append({**{k:a.get(k) for k in ('name','rank','score','state','level','xp','components')},'career':career,'private':True,'reasons':[],'metrics':{},'achievements':badges})
    allowed=('from','to','selected_days','ranked_count','qa_active','weights','metric_definitions','notes','quality_message','competitions','group','roster_size','daily_results','end_of_day','career_rule','minimum','entry_profile')
    return {'podium':{**{k:league.get(k) for k in allowed},'agents':shared,'restricted':True,'own_agent':name},'own':own}
