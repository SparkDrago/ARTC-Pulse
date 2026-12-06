import rosters

TEAM_FIELDS=['name','agents_logged','agents_ready','agents_busy','agents_not_ready','in_calls_handled_per_day','calls_average_handling_time_per_day','agent_occupancy']
SERVICE_FIELDS=['name','in_calls_waiting','in_calls_active_on_agents','in_calls_handled_per_day','in_calls_queued_per_day','in_calls_in_ivr','in_callbacks_waiting','in_callbacks_requested_per_day','out_calls_placed_per_day','out_calls_handled_per_day','service_level','service_level_target','service_level_threshold_time']
USER_FIELDS=['login_id','acd_state','presence_state','state_duration','in_voice_handled_per_day','out_voice_handled_per_day','login_time']

def fields(names):return {str(i):name for i,name in enumerate(names)}

def safe_number(value):
    try:
        n=float(value)
        return n if 0<=n<=1_000_000_000 else None
    except (TypeError,ValueError):return None

def project_numbers(row,names):
    return {k:safe_number(row.get(k)) for k in names if k not in ('name','login_id','acd_state','presence_state')}

def project_team(event):
    # Never retain welcome/password, work item or customer payloads.
    services=[dict(name=str(r.get('name',''))[:120],**project_numbers(r,SERVICE_FIELDS)) for r in event.get('service_stats',{}).values()]
    agents=[];names=rosters.names();logins=rosters.logins()
    for r in event.get('user_stats',{}).values():
        name=logins.get(str(r.get('login_id','')).lower())
        if name:
            state=str(r.get('acd_state') or 'Unknown')[:40]
            if not all(c.isalnum() or c in '_ -' for c in state):state='Unknown'
            agents.append(dict(name=name,state=state,**project_numbers(r,USER_FIELDS)))
    agents.sort(key=lambda r:names.index(r['name']))
    return {'services':services,'agents':agents,'totals':project_numbers(event.get('service_total_stats',{}),SERVICE_FIELDS)}
