"""Local connection jobs and recurring collection, with encrypted session persistence."""
import json
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from source_clients import BrightPattern, Twixor, Challenge, Cancelled, SourceError, DUBAI, day_bounds
from vault import Vault
from twixor_report import read_export, summarize, markdown
from greythr import GreytHR

from native_reports import AGENTS, ALIASES  # derived from the shared registry
EXCLUDED = ['Assigned','Appointment','Visits','Rescheduled','Booking','Test Drive',
            'Quote','Invoiced','Not Qualified / Close Lead','Junk Lead / Lost Lead',
            'Contact in Future','Not Interested','Contact','Lost','Wrong Number/Not Related','Closed']


class Connections:
    def __init__(self, root):
        self.root = Path(root)
        self.vault = Vault(self.root / 'credentials.dpapi')
        self.lock = threading.RLock()
        self.jobs = {}
        self.busy = set()
        self.cancellations = {}
        self.clients = {'brightpattern': BrightPattern, 'twixor': Twixor, 'greythr': GreytHR}
        self.stop = threading.Event()
        threading.Thread(target=self.scheduler, daemon=True).start()

    def status(self):
        saved = self.vault.read()
        with self.lock:
            return {'sources': {p: {'saved': bool(saved.get(p)),
                'state': saved.get(p, {}).get('state', 'not_connected'),
                'message': saved.get(p, {}).get('message', 'Enter credentials to connect'),
                'verification': saved.get(p, {}).get('verification'),
                'last_success': saved.get(p, {}).get('last_success'),
                'progress': next((j['message'] for j in reversed(list(self.jobs.values())) if j['provider']==p and j['state']=='running'), None),
                'busy': p in self.busy} for p in self.clients},
                'jobs': list(self.jobs.values())[-10:], 'aliases': ALIASES,
                'agents': AGENTS, 'schedule': saved.get('schedule', {'enabled': False, 'time': '08:00'}),
                'crm': {'scope': 'Qualifier team only; no sales or revenue metrics',
                        'excluded_statuses': EXCLUDED,
                        'criteria_state': 'Confirmed and reconciled with Zoho: Created Date after 18 July 2026; pending No Answer empty; overdue No Answer not empty; full saved status exclusions'}}

    def submit(self, provider, action, body):
        if provider not in self.clients or action not in ('login', 'check', 'collect', 'forget', 'cancel'):
            raise ValueError('Unknown connection action')
        if action == 'cancel':
            with self.lock:
                if provider in self.cancellations:
                    self.cancellations[provider].set()
                    for job in self.jobs.values():
                        if job['provider']==provider and job['state']=='running':
                            job['message']='Stopping after the current source request (up to 20 seconds).'
            return {'cancel_requested': True}
        if action == 'collect':
            from analytics import dates
            if body.get('from'):
                dates(body['from'],body.get('to',''))
            else: day_bounds(body.get('date', ''))
        if action == 'login':
            for field in ('username','password','otp','captcha'):
                if not isinstance(body.get(field, ''), str) or len(body.get(field, '')) > 2048:
                    raise ValueError('Invalid credential field')
            existing = self.vault.read().get(provider, {})
            if not body.get('otp') and (not body.get('username') or not body.get('password')) and not existing.get('password'):
                raise ValueError('Enter your username and password')
        with self.lock:
            if provider in self.busy:
                raise ValueError('This connection already has a job running')
            self.busy.add(provider)
            self.cancellations[provider] = threading.Event()
            ident = uuid.uuid4().hex
            self.jobs[ident] = {'id': ident, 'provider': provider, 'action': action,
                               'state': 'running', 'message': 'Connecting to '+provider+'…', 'date': body.get('date'),
                               'requested_to':body.get('to') or body.get('date')}
        threading.Thread(target=self.work, args=(ident, provider, action, body), daemon=True).start()
        return {'job_id': ident}

    def work(self, ident, provider, action, body):
        saved = {}
        client = None
        result = {'state': 'error', 'message': 'Connection could not start. Please retry.'}
        try:
            saved = self.vault.read().get(provider, {})
            client = self.clients[provider](saved.get('session'))
            client.cancel_event = self.cancellations[provider]
            client.reuse_reports = body.get('missing_only') is True or action == 'login'
            if action == 'forget':
                self.vault.set(provider, None)
                result = {'state': 'done', 'message': 'Local credentials and session removed'}
                return
            if action == 'login':
                saved['username'] = body.get('username') or saved.get('username', '')
                saved['password'] = body.get('password') or saved.get('password', '')
                client.login(saved['username'], saved['password'],
                    **{k:body[k] for k in ('otp','captcha','replace_session') if k in body})
            else:
                try:
                    client.check()
                except Challenge:
                    if not saved.get('password'):
                        raise
                    client.login(saved['username'], saved['password'])
            saved.update(state='connected', message='Authenticated; ready to collect',
                         last_success=datetime.now(DUBAI).isoformat())
            saved.pop('verification', None)
            saved['session'] = client.state()
            self.vault.set(provider, saved)
            if action in ('login','collect'):
                yesterday = (datetime.now(DUBAI)-timedelta(days=1)).date().isoformat()
                if action=='login':self.jobs[ident]['requested_to']=yesterday
                day = body.get('date') or body.get('from') or yesterday
                with self.lock:
                    self.jobs[ident].update(date=day, message='Signed in. Collecting reports for '+day+'…')
                def progress(message):
                    with self.lock:
                        if not client.cancel_event.is_set():
                            self.jobs[ident]['message'] = message
                from analytics import dates
                selected=dates(day,body.get('to',day))
                if action == 'login':
                    selected=self.missing_days(provider,dates(yesterday[:8]+'01',yesterday))
                    if not selected:selected=[yesterday]
                elif body.get('missing_only'):
                    selected=self.missing_days(provider,selected)
                if provider=='greythr': selected=list(dict.fromkeys(d[:7]+'-01' for d in selected))
                completed=[];failed=[];warnings=[];failure_reason=''
                for current in selected:
                    progress('Collecting '+current+' ('+str(len(completed)+len(failed)+1)+'/'+str(len(selected))+')')
                    try:
                        result=self.collect(client,provider,current,lambda msg:progress(current+' - '+msg))
                        completed.append(current)
                        if result['state']=='partial':warnings.append(result['message'])
                    except (Cancelled,Challenge):raise
                    except SourceError as e:
                        failed.append(current)
                        failure_reason=str(e)
                        if len(selected)==1:raise
                        # Stop after a source failure rather than queueing a whole
                        # month of failing requests against the account.
                        break
                if len(selected)>1:
                    result={'state':'error' if failed else ('partial' if warnings else 'done'),
                            'message':f'Collected {len(completed)}/{len(selected)} dates; '+('stopped at '+failed[0]+'. '+failure_reason if failed else 'range complete')+('. '+warnings[0] if warnings else '')}
                elif not selected:
                    result={'state':'done','message':'This period is already collected'}
                saved['last_collection'] = result
                if result['state']=='partial':saved['message']='Authenticated. '+result['message']
            else:
                result = {'state': 'done', 'message': 'Connection verified'}
            saved['session'] = client.state()
            self.vault.set(provider, saved)
        except Cancelled as e:
            result = {'state': 'cancelled', 'message': str(e)}
        except Challenge as e:
            saved.update(session=client.state() if client else saved.get('session'), state='needs_sign_in', message=str(e))
            saved['verification'] = {'challenge': e.kind, **e.data}
            self.vault.set(provider, saved)
            result = {'state': 'needs_action', 'message': str(e), 'challenge': e.kind, **e.data}
        except SourceError as e:
            # A report failure does not mean that sign-in failed.
            saved.update(session=client.state() if client else saved.get('session'), message=str(e))
            if saved.get('state')!='connected':saved['state']='error'
            self.vault.set(provider, saved)
            result = {'state': 'error', 'message': str(e)}
        except Exception:
            saved.update(state='error', message='Unexpected connector response; collection stopped')
            self.vault.set(provider, saved)
            result = {'state': 'error', 'message': 'The connector encountered an unexpected response. No credentials are included in logs.'}
        finally:
            with self.lock:
                self.jobs[ident].update(result)
                self.jobs[ident]['finished_at']=datetime.now(DUBAI).isoformat()
                self.busy.discard(provider)
                self.cancellations.pop(provider, None)

    def collect(self, client, provider, day, progress=None):
        import rosters
        with rosters.scope(self.root,'all',day[:8]+'01',day):
            result=self._collect(client,provider,day,progress)
            if result.get('state')=='done':rosters.record_coverage(self.root,day,['hr'] if provider=='greythr' else ['chat'] if provider=='twixor' else ['voice','aux','login_logout'])
        if result.get('state')=='done' and day<rosters.today():
            from career import reconcile
            from analytics import dates
            try:reconcile(self.root,dates(day[:8]+'01',day) if provider=='greythr' else [day])
            except (ValueError,OSError):result['warnings']=['Reports saved; sync career history after resolving missing evidence.']
        return result

    def _collect(self, client, provider, day, progress=None):
        if provider=='greythr':
            result=client.collect_month(day)
            folder=self.root/'schedules';folder.mkdir(parents=True,exist_ok=True)
            path=folder/(day[:7]+'.json');temp=path.with_suffix('.part')
            temp.write_text(json.dumps(result),encoding='utf-8');temp.replace(path)
            return {'state':'done','date':day,'message':f"Synced {len(result['agents_found'])} registered agent schedules for {day[:7]}"}
        folder = self.root / 'source-reports' / day
        folder.mkdir(parents=True, exist_ok=True)
        if provider == 'twixor':
            for state, name in ((3, 'closed'), (4, 'missed')):
                body = client.download(day, state)
                path = folder / f'twixor-{name}.xlsx'
                temp = path.with_suffix('.part')
                temp.write_bytes(body)
                read_export(temp, name.upper())
                temp.replace(path)
            result = summarize(read_export(folder/'twixor-closed.xlsx','CLOSED'),
                               read_export(folder/'twixor-missed.xlsx','MISSED'), day)
            for agent in result['agents']:
                agent['canonical_agent_name'] = ALIASES.get(agent['source_agent_name'], agent['source_agent_name'])
            result['notes'] = [n for n in result['notes'] if '23:59:00' not in n]
            result['notes'].append('Collected automatically through 23:59:59.999 Dubai; source endpoint boundary semantics remain unverified.')
            result['aliases_confirmed'] = True
            (folder/'twixor-summary.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
            (folder/'twixor-summary.md').write_text(markdown(result), encoding='utf-8')
            return {'state': 'done', 'date': day, 'closed': result['closed_rows'], 'missed': result['missed_rows'],
                    'message': f"Collected {result['closed_rows']} closed-chat rows and {result['missed_rows']} MISSED-state export rows; dashboard misses use the pickup-interval rule", 'report_url': '/api/connections/report?date='+day}
        from bp_reports import collect_reports, PartialCollection
        try:
            files = collect_reports(client, day, folder, progress, reuse_existing=getattr(client,'reuse_reports',False) is True)
        except PartialCollection as e:
            if set(e.failures) == {'login_logout'}:
                return {'state': 'partial', 'date': day, 'message': str(e), 'unavailable': e.failures}
            raise
        return {'state': 'done', 'date': day, 'message': f'Collected {len(files)} BrightPattern reports'}

    def missing_days(self, provider, days):
        """Catch up reports, including Login/Logout, without replacing existing exports."""
        names={'brightpattern':['brightpattern-aux.csv','brightpattern-surveys.csv','brightpattern-login_logout.csv'],
               'twixor':['twixor-closed.xlsx','twixor-missed.xlsx']}
        if provider == 'greythr':
            return list(dict.fromkeys(d[:7]+'-01' for d in days if not (self.root/'schedules'/(d[:7]+'.json')).exists() or
                       not json.loads((self.root/'schedules'/(d[:7]+'.json')).read_text(encoding='utf-8')).get('complete', True)))
        return [d for d in days if any(not (self.root/'source-reports'/d/name).exists() for name in names[provider])]

    def schedule(self, body):
        value = body.get('time', '08:00')
        datetime.strptime(value, '%H:%M')
        if not isinstance(body.get('enabled'), bool):
            raise ValueError('Invalid schedule state')
        self.vault.set('schedule', {'enabled': body['enabled'], 'time': value})
        return {'saved': True}

    def scheduler(self):
        while not self.stop.wait(20):
            try:
                saved = self.vault.read()
                plan = saved.get('schedule', {})
                now = datetime.now(DUBAI)
                if not plan.get('enabled') or now.strftime('%H:%M') < plan['time']:
                    continue
                day = (now - timedelta(days=1)).date().isoformat()
                for provider in self.clients:
                    if saved.get(provider, {}).get('state') != 'connected':
                        continue
                    marker = self.root/'source-reports'/day/(provider+'.scheduled')
                    from analytics import dates
                    missing = self.missing_days(provider,dates(day[:8]+'01',day))
                    if marker.exists() and not missing:
                        continue
                    with self.lock:
                        prior = [j for j in self.jobs.values() if j.get('provider') == provider and j['action'] in ('collect','login') and j.get('requested_to')==day]
                        if any(j['state'] in ('needs_action','running','cancelled') for j in prior):
                            continue
                        errors=[j for j in prior if j['state']=='error']
                        if errors and (now-datetime.fromisoformat(errors[-1]['finished_at'])).total_seconds()<900:
                            continue
                        if any(j['state'] in ('done','partial') for j in prior) and not missing:
                            marker.parent.mkdir(parents=True, exist_ok=True)
                            marker.write_text('complete', encoding='utf-8')
                            continue
                    self.submit(provider, 'collect', {'from':day[:8]+'01','to':day,'missing_only':True} if missing else {'date':day})
            except Exception:
                continue
