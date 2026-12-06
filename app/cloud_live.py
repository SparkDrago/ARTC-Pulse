"""Finite, read-only queue snapshots requested by an online supervisor."""
import json
import ssl
import time
from datetime import datetime
from pathlib import Path
from source_clients import Challenge, DUBAI, SourceError
from live_metrics import TEAM_FIELDS, SERVICE_FIELDS, fields, project_numbers, project_team


def failure(error):
    """Diagnostic categories never retain vendor payloads, URLs or credentials."""
    if isinstance(error,Challenge):
        if error.kind=='queue_session':return 'queue_session','The live queue feed rejected the reporting session. Reconnect BrightPattern or check live-supervision access; report sign-in is separate.'
        return 'sign_in','The vendor session needs sign-in on Connections.'
    stage=getattr(error,'pulse_stage',None)
    if stage in ('authenticate','subscribe','receive') and type(error).__name__ in ('WebSocketConnectionClosedException','ConnectionResetError'):
        return 'queue_session','BrightPattern accepted the network connection but closed it during '+stage+'. Its live-supervision session needs verification; reporting access alone is insufficient.'
    name=type(error).__name__
    if isinstance(error,ssl.SSLError):return 'tls','Queue TLS verification failed; the provider certificate needs review.'
    if 'Timeout' in name or name=='TimeoutError':return 'timeout','The queue endpoint did not respond in time; previous values kept.'
    if name=='WebSocketBadStatusException':
        status=getattr(error,'status_code',None)
        return 'handshake','The queue endpoint rejected the connection'+(' (HTTP '+str(status)+')' if type(status) is int else '')+'.'
    if name in ('ConnectionRefusedError','ConnectionResetError','gaierror','WebSocketConnectionClosedException'):
        return 'network','The queue endpoint is unreachable or disconnected; previous values kept.'
    return 'snapshot','The provider did not return a complete queue snapshot; previous values kept.'


def brightpattern(client, connect=None):
    if connect is None:
        from websocket import create_connection
        connect=create_connection
    socket=None;stage='connect'
    try:
        socket=connect(getattr(client,'agent_server',None) or 'wss://dmz2.voxvantage.com:8445/',origin='https://artc.voxvantage.com',timeout=8,
            sslopt={'cert_reqs':ssl.CERT_REQUIRED,'ca_certs':str(Path(__file__).parent/'certs/public-roots.pem')})
        stage='authenticate'
        socket.send(json.dumps({'action':'auth_session','session_id':client.live_token if isinstance(getattr(client,'live_token',None),str) else client.token(),'force':'0','browser':'Operations dashboard',
            'os':'Windows','device_name':'ARTC reporting','app_type':'browser','app_version':client.app_version() if callable(getattr(client,'app_version',None)) and isinstance(client.app_version(),str) else '5.36.4.12','capabilities':{'inactivity_logout':False}}))
        from live_metrics import USER_FIELDS
        team={};authenticated=False;deadline=time.monotonic()+20
        for _ in range(100):
            if time.monotonic()>=deadline:break
            socket.settimeout(min(8,max(.1,deadline-time.monotonic())))
            raw=socket.recv()
            if not raw or len(raw)>1_000_000:raise SourceError('Live snapshot was not confirmed')
            event=json.loads(raw)
            if not isinstance(event,dict):continue
            if '__ping__' in event:socket.send(json.dumps({'__pong__':event['__ping__']}));continue
            action=event.get('action')
            if action in ('auth_reject','forbidden'):raise Challenge('queue_session','The live feed rejected the existing reporting session')
            if action=='auth_accept':
                authenticated=True;stage='subscribe'
                socket.send(json.dumps({'action':'agent_subscribe_teams_stats','type':'TEAMS_STATS','team_fields':fields(TEAM_FIELDS)}))
            if not authenticated:continue
            if action=='agent_teams_stats':
                row=next((r for r in event.get('stats',{}).values() if r.get('name')=='ARTC'),None)
                if row:
                    stage='receive';team=project_numbers(row,TEAM_FIELDS)
                    socket.send(json.dumps({'action':'agent_subscribe_team_stats','type':'TEAM_STATS','team_id':row['team_id'],
                        'team_fields':fields(TEAM_FIELDS),'service_fields':fields(SERVICE_FIELDS),'user_fields':fields(USER_FIELDS),'include_logged_out':'1'}))
            if action=='agent_team_stats' and event.get('name')=='ARTC':
                return {**project_team(event),'team':team,'state':'snapshot','received_at':datetime.now(DUBAI).isoformat(),
                    'message':'Current ARTC queue snapshot. Click Refresh live now for the latest values.'}
        raise SourceError('No complete live snapshot arrived; previous values kept')
    except Exception as error:
        error.pulse_stage=stage
        raise
    finally:
        if socket:
            try:socket.close()
            except Exception:pass


def twixor_feed(client,connect=None):
    """Authenticate a finite event subscription; discard all customer event bodies."""
    if connect is None:
        from websocket import create_connection
        connect=create_connection
    socket=None
    try:
        socket=connect('wss://twixor.karix.ae/actions',origin='https://twixor.karix.ae',timeout=6,
            sslopt={'cert_reqs':ssl.CERT_REQUIRED,'ca_certs':str(Path(__file__).parent/'certs/public-roots.pem')})
        socket.send(json.dumps({'action':'auth','token':client.token}))
        deadline=time.monotonic()+8
        for _ in range(25):
            if time.monotonic()>=deadline:break
            socket.settimeout(max(.1,min(4,deadline-time.monotonic())))
            raw=socket.recv()
            if not raw or len(raw)>1_000_000:break
            event=json.loads(raw)
            if not isinstance(event,dict):continue
            if event.get('action')=='onOpen':return datetime.now(DUBAI).isoformat()
            if event.get('action') in ('auth_reject','unauthorized','forbidden'):raise Challenge('login','Twixor live sign-in expired')
        raise SourceError('Twixor did not confirm the live subscription')
    finally:
        if socket:
            try:socket.close()
            except Exception:pass


def collect(sources, previous=None):
    result=dict(previous or {});warnings=[]
    try:
        client=sources.client('twixor')
        try:
            result.update(received_at=twixor_feed(client),feed_state='verified',feed_message='Twixor event subscription verified for this refresh.')
        except Exception as e:
            code,message=failure(e)
            result.update(feed_state='unavailable',feed_message=message)
            warnings.append('Twixor events: '+message)
        value=client.json('/e/enterprise/chat_count',headers={'authentication-token':client.token})
        enterprise=(value.get('response') or {}).get('enterprise')
        keys={'unPickedCount':'waiting','transferredCount':'transferred','invitedCount':'invited','missedCount':'missed','assignedCount':'assigned'}
        if not isinstance(enterprise,dict) or any(type(enterprise.get(k)) not in (int,float) or not 0<=enterprise[k]<=1_000_000_000 for k in keys):
            raise SourceError('Incomplete Twixor queue counts')
        result.update(twixor={label:enterprise[key] for key,label in keys.items()},state='snapshot',error_code=None,
            counts_at=datetime.now(DUBAI).isoformat(),message='Current chat queue snapshot. Refresh manually for the latest counts.')
    except Exception as e:
        code,message=failure(e);warnings.append('Twixor: '+message)
        result.update(state='needs_sign_in' if code=='sign_in' else 'stale' if result.get('twixor') else 'unavailable',message=warnings[-1],error_code=code,feed_state='unavailable',feed_message=message)
    try:
        if hasattr(sources,'brightpattern_live'):
            try:result['brightpattern']=brightpattern(sources.brightpattern_live())
            except Exception as error:
                # Only read-only authentication is renewed, once, without takeover.
                if getattr(error,'pulse_stage',None)!='authenticate':raise
                result['brightpattern']=brightpattern(sources.brightpattern_live(fresh=True))
        else:result['brightpattern']=brightpattern(sources.client('brightpattern'))
    except Exception as e:
        code,message=failure(e);warnings.append('BrightPattern: '+message)
        result['brightpattern']={**result.get('brightpattern',{}),'state':'needs_sign_in' if code=='sign_in' else 'stale' if result.get('brightpattern',{}).get('received_at') else 'unavailable','message':warnings[-1],'error_code':code,'failure_stage':getattr(e,'pulse_stage','provider_sign_in'),'error_type':type(e).__name__}
    return {**result,'manual':True,'warnings':warnings}


def view(value):
    result=json.loads(json.dumps(value or {'state':'not_connected','message':'Connect providers, then click Refresh live now.','brightpattern':{'state':'not_connected','message':'Connect BrightPattern on the website, then click Refresh live now.'},'manual':True}))
    for container,key,age_key in ((result,'counts_at','counts_age_seconds'),(result.get('brightpattern',{}),'received_at','age_seconds')):
        if container.get(key):
            age=max(0,round((datetime.now(DUBAI)-datetime.fromisoformat(container[key])).total_seconds()))
            container[age_key]=age
            if age>75:container['state']='stale'
    return result
