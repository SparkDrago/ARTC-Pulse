"""Read-only live Twixor event subscription. Customer payloads are discarded."""
import json,ssl,sys,threading,time
from datetime import datetime
from pathlib import Path
from source_clients import Twixor,BrightPattern,DUBAI,Challenge
from native_reports import LOGINS,AGENTS
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.deps'))

class Live:
    def __init__(self,vault):
        self.vault=vault;self.stop=threading.Event();self.lock=threading.RLock()
        self.data={'state':'connecting','message':'Connecting to the Twixor live feed.','twixor':None,'brightpattern':{'state':'connecting','message':'Connecting to BrightPattern team statistics.'}}
        threading.Thread(target=self.run,daemon=True).start()
        threading.Thread(target=self.run_brightpattern,daemon=True).start()
    def snapshot(self):
        with self.lock:
            result=json.loads(json.dumps(self.data))
        if result.get('received_at'):
            age=(datetime.now(DUBAI)-datetime.fromisoformat(result['received_at'])).total_seconds()
            result['age_seconds']=round(age)
            if age>75:result.update(state='stale',message='No recent Twixor heartbeat; displayed counts may be stale.')
        if result.get('counts_at'):
            result['counts_age_seconds']=round((datetime.now(DUBAI)-datetime.fromisoformat(result['counts_at'])).total_seconds())
            if result['counts_age_seconds']>75:result.update(state='stale',message='The Twixor feed is connected but its aggregate counts have not refreshed recently.')
        bp=result.get('brightpattern') or {}
        if bp.get('received_at'):
            bp['age_seconds']=round((datetime.now(DUBAI)-datetime.fromisoformat(bp['received_at'])).total_seconds())
            if bp['age_seconds']>75:bp.update(state='stale',message='BrightPattern team statistics have not refreshed recently.')
        return result
    def update(self,**values):
        with self.lock:self.data.update(values)
    def update_bp(self,**values):
        with self.lock:self.data['brightpattern'].update(values)
    def run_brightpattern(self):
        try:import websocket
        except ImportError:
            self.update_bp(state='not_connected',message='Install websocket-client to enable BrightPattern live updates.');return
        while not self.stop.is_set():
            ws=None
            try:
                saved=self.vault.read().get('brightpattern',{})
                client=BrightPattern(saved.get('session'))
                if not client.token():
                    self.update_bp(state='needs_sign_in',message='Connect BrightPattern to enable live team statistics.');self.stop.wait(20);continue
                ws=websocket.create_connection('wss://dmz2.voxvantage.com:8445/',origin='https://artc.voxvantage.com',timeout=10,sslopt={'cert_reqs':ssl.CERT_REQUIRED,'ca_certs':str(Path(__file__).parent/'certs/public-roots.pem')})
                # Reuse the existing authenticated session; never force a
                # takeover, change agent state or create a phone session.
                ws.send(json.dumps({'action':'auth_session','session_id':client.token(),'force':'0','browser':'Operations dashboard','os':'Windows','device_name':'ARTC reporting','app_type':'browser','app_version':client.app_version(),'capabilities':{'inactivity_logout':False}}))
                authenticated=False;subscribed=False;seen=time.monotonic()
                while not self.stop.is_set():
                    try:raw=ws.recv()
                    except websocket.WebSocketTimeoutException:
                        if time.monotonic()-seen>75:raise RuntimeError('Heartbeat timeout')
                        continue
                    if not raw:break
                    event=json.loads(raw);seen=time.monotonic();action=event.get('action')
                    if '__ping__' in event:
                        ws.send(json.dumps({'__pong__':event['__ping__']}));continue
                    if action in ('auth_reject','forbidden'):raise Challenge('login','BrightPattern live session needs sign-in')
                    if action=='auth_accept':
                        authenticated=True
                        ws.send(json.dumps({'action':'agent_subscribe_teams_stats','type':'TEAMS_STATS','team_fields':fields(TEAM_FIELDS)}))
                    if not authenticated:continue
                    if action=='agent_teams_stats':
                        team=next((r for r in event.get('stats',{}).values() if r.get('name')=='ARTC'),None)
                        if team:
                            self.update_bp(team=project_numbers(team,TEAM_FIELDS))
                            if not subscribed:
                                ws.send(json.dumps({'action':'agent_subscribe_team_stats','type':'TEAM_STATS','team_id':team['team_id'],'team_fields':fields(TEAM_FIELDS),'service_fields':fields(SERVICE_FIELDS),'user_fields':fields(USER_FIELDS),'include_logged_out':'1'}));subscribed=True
                    if action=='agent_team_stats' and event.get('name')=='ARTC':
                        projected=project_team(event)
                        with self.lock:team=self.data['brightpattern'].get('team',{})
                        if team.get('agents_logged')==0:
                            for agent in projected['agents']:
                                if agent['state']=='Unknown':agent['state']='No active login'
                        self.update_bp(**projected,state='live',received_at=datetime.now(DUBAI).isoformat(),message='BrightPattern WebSocket connected · ARTC team statistics. Qualifier states include only the seven agreed agents.')
            except Challenge:
                self.update_bp(state='needs_sign_in',message='BrightPattern live authentication expired. Reconnect in Connections.')
            except Exception:
                self.update_bp(state='reconnecting',message='BrightPattern live feed disconnected; retrying in 30 seconds.')
            finally:
                if ws:
                    try:ws.close()
                    except Exception:pass
            self.stop.wait(30)
    def counts(self,client):
        r=client.json('/e/enterprise/chat_count',headers={'authentication-token':client.token})
        e=(r.get('response') or {}).get('enterprise')
        if not isinstance(e,dict):return
        keys={'unPickedCount':'waiting','transferredCount':'transferred','invitedCount':'invited','missedCount':'missed','assignedCount':'assigned'}
        safe={v:e.get(k) for k,v in keys.items()}
        self.update(twixor=safe,counts_at=datetime.now(DUBAI).isoformat())
    def run(self):
        try:import websocket
        except ImportError:
            self.update(state='not_connected',message='Install websocket-client to enable live Twixor updates.');return
        while not self.stop.is_set():
            ws=None
            try:
                s=self.vault.read().get('twixor',{})
                client=Twixor(s.get('session'))
                if not client.token:
                    self.update(state='needs_sign_in',message='Connect Twixor to enable live events.');self.stop.wait(20);continue
                client.check()
                ws=websocket.create_connection('wss://twixor.karix.ae/actions',origin='https://twixor.karix.ae',timeout=10,sslopt={'cert_reqs':ssl.CERT_REQUIRED,'ca_certs':str(Path(__file__).parent/'certs/public-roots.pem')})
                ws.send(json.dumps({'action':'auth','token':client.token}))
                last_ping=time.monotonic();last_seen=time.monotonic();last_counts=0;authenticated=False
                while not self.stop.is_set():
                    if time.monotonic()-last_ping>=25:
                        ws.send(json.dumps({'action':'ping'}));last_ping=time.monotonic()
                    try:raw=ws.recv()
                    except websocket.WebSocketTimeoutException:
                        if time.monotonic()-last_seen>75:raise RuntimeError('Heartbeat timeout')
                        continue
                    if not raw:
                        self.update(state='reconnecting',message='Twixor closed the live connection; reconnecting.')
                        break
                    event=json.loads(raw);action=event.get('action');last_seen=time.monotonic()
                    if action=='onOpen':authenticated=True
                    if not authenticated:continue
                    self.update(state='live',received_at=datetime.now(DUBAI).isoformat(),message='Twixor WebSocket connected. Counts refresh from the source when events arrive.')
                    if action!='pong' or time.monotonic()-last_counts>=25:
                        self.counts(client);last_counts=time.monotonic()
            except Challenge:
                self.update(state='needs_sign_in',message='Twixor live authentication expired. Reconnect Twixor in Connections.')
            except Exception:
                self.update(state='reconnecting',message='Twixor live feed disconnected or needs sign-in; retrying in 30 seconds.')
            finally:
                if ws:
                    try:ws.close()
                    except Exception:pass
            self.stop.wait(30)


from live_metrics import TEAM_FIELDS, SERVICE_FIELDS, USER_FIELDS, fields, safe_number, project_numbers, project_team
