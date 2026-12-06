"""Generate report jobs with fresh session tokens and a common Dubai day."""
from source_clients import STRING, SourceError, Challenge, Cancelled, ReportExecutionError, day_bounds
from datetime import timedelta


class PartialCollection(SourceError):
    def __init__(self, files, failures):
        self.files, self.failures = files, failures
        super().__init__('Collected '+str(len(files))+' BrightPattern reports; unavailable: '+', '.join(failures)+'. '+ '; '.join(failures.values()))

REPORTS = {
    'aux': ('A2A32646-50B9-4F2B-BB3F-BFF768B8BB6B', 'A9D6B455-5947-429E-B40A-3199163CBD74'),
    'surveys': ('72A94AC9-6915-48DE-801D-F780ADEE2F0B', 'EE6A97F1-3E61-47A7-A25D-E8157E6991BF'),
    'login_logout': ('85A7CE2F-BC52-492A-A8DC-7C4D9C9631D3', 'CDF0010A-2635-4F4F-B548-8B5D4B08D500'),
}
# Fallback (unscoped) BrightPattern login → display pairs for active qualifiers, from the registry seed.
def _fallback_agents():
    import rosters
    return sorted((login,rosters.bp_display(r)) for r in rosters.defaults()['agents'] if r['group']=='qualifiers' and r.get('active') for login in r['calls'])
AGENTS=_fallback_agents()


def catalog(client, category):
    from source_clients import rpc_strings
    strings=[]
    def ix(v):
        if v is None:return 0
        if v not in strings:strings.append(v)
        return strings.index(v)+1
    stream=[ix(client.origin+'/admin/tenantmgmt/'),ix(client.REPORT_POLICY),
        ix('com.google.gwt.user.client.rpc.XsrfToken/4254043109'),ix(client.token()),
        ix(client.REPORT_IFACE),ix('getReportUserGridData2'),3,ix(STRING),
        ix('com.extjs.gxt.ui.client.data.PagingLoadConfig'),ix('com.brightpattern.webcfg.shared.LoadFilters/594531279'),ix(category)]
    stream += [ix('com.extjs.gxt.ui.client.data.BasePagingLoadConfig/2011366567'),0,0,
        ix('com.extjs.gxt.ui.client.data.RpcMap/3441186752'),2,
        ix('offset'),ix('java.lang.Integer/3438268394'),0,
        ix('limit'),ix('java.lang.Integer/3438268394'),2000,
        ix('com.brightpattern.webcfg.shared.LoadFilters/594531279'),0,0,0]
    body=('|'.join(map(str,[7,2,len(strings)]+strings+stream))+'|').encode()
    return client.call('getReportUserGridData2',payload=body)


def payload(client, day, name, through=None):
    start, _ = day_bounds(day)
    _, end = day_bounds(through or day)
    if not 0<(end-start).days<=366:raise SourceError('Choose an ordered BrightPattern range of up to 366 days')
    params = [('start_time',str(int(start.timestamp()*1000)),None),
              ('end_time',str(int(end.timestamp()*1000)),None),
              ('timeframe',start.strftime('%b %d, %Y')+(' through '+(end-timedelta(days=1)).strftime('%b %d, %Y') if through and through!=day else ''),None),
              ('timeframe_PARAM_SUFIX','custom',None)]
    if name in ('aux','login_logout'):
        from rosters import current, bp_agents
        for login, display in (bp_agents() if current() else AGENTS):
            params += [('login_id',login,display),('login_id_DISPLAY_TEXT',display,None)]
        params.append(('team','ARTC',None))
    elif name == 'surveys':
        params.append(('services','',''))
    else:
        raise SourceError('Unknown report definition')
    strings = []
    def index(value):
        if value is None: return 0
        if value not in strings: strings.append(value)
        return strings.index(value)+1
    stream = [index(client.origin+'/admin/tenantmgmt/'),index(client.REPORT_POLICY),
              index('com.google.gwt.user.client.rpc.XsrfToken/4254043109'),index(client.token()),
              index(client.REPORT_IFACE),index('runReport2'),4,
              index(STRING),index(STRING),index('java.util.List'),index('Z')]
    stream += [index(x) for x in REPORTS[name]]
    stream += [index('java.util.ArrayList/4159755760'),len(params)]
    for param in params:
        stream += [index('com.brightpattern.webcfg.shared.rpt.StringTuple/856365794')]
        stream += [index(x) for x in param]
    stream += [1]
    escape = lambda s:s.replace('\\','\\\\').replace('|','\\!').replace('\x00','\\0')
    return ('|'.join(map(str,[7,2,len(strings)]+[escape(s) for s in strings]+stream))+'|').encode()


def collect_reports(client, day, folder, progress=None, reuse_existing=False):
    from native_reports import csv_bytes
    import json
    from datetime import datetime, timezone
    files = []
    failures = {}
    for name in REPORTS:
        existing=folder/('brightpattern-'+name+'.csv')
        if reuse_existing and existing.exists():
            files.append(existing)
            continue
        label = {'aux':'Aux Breakdown', 'surveys':'Call Detail', 'login_logout':'Login/Logout'}[name]
        if progress:
            progress('Signed in. Generating '+label+' ('+str(list(REPORTS).index(name)+1)+'/3).')
            client.report_progress = lambda status, label=label: progress('Signed in. '+label+': '+status)
        try:
            if name == 'login_logout' and isinstance(getattr(client, 'login_report_error', None), str):
                raise ReportExecutionError(client.login_report_error)
            job_path=folder/('brightpattern-'+name+'-job.json')
            pending=json.loads(job_path.read_text(encoding='utf-8')) if job_path.exists() else {}
            if pending and (datetime.now(timezone.utc)-datetime.fromisoformat(pending['created_at'])).total_seconds()>21600:pending={}
            def checkpoint(job):
                temp=job_path.with_suffix('.part')
                temp.write_text(json.dumps({'id':job,'created_at':datetime.now(timezone.utc).isoformat()}),encoding='utf-8');temp.replace(job_path)
            data = csv_bytes(client.run(payload(client, day, name),job=pending.get('id'),on_job=checkpoint))
        except (Challenge, Cancelled):
            raise
        except SourceError as e:
            failures[name] = str(e)
            if name == 'login_logout' and isinstance(e, ReportExecutionError):
                client.login_report_error = str(e)
            if 'job is saved and will be resumed' in str(e):
                for later in list(REPORTS)[list(REPORTS).index(name)+1:]:
                    failures[later]='Waiting for the queued report to finish before requesting another report'
                break
            continue
        path = folder/('brightpattern-'+name+'.csv')
        temp = path.with_suffix('.part')
        temp.write_bytes(data)
        temp.replace(path)
        files.append(path)
        if job_path.exists():job_path.unlink()
    (folder/'brightpattern-collection.json').write_text(json.dumps({'failures': failures}), encoding='utf-8')
    if failures:
        raise PartialCollection(files, failures)
    return files
