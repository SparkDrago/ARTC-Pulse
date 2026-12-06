"""Read native Twixor XLSX exports and emit customer-data-free daily summaries."""
import argparse
import hashlib
import json
import math
import statistics
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime,timedelta,timezone,time
from pathlib import Path

NS={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
DUBAI=timezone(timedelta(hours=4))


def read_export(path,expected_status):
    # Cloud persists a strict customer-free projection under the same logical export path.
    with Path(path).open('rb') as handle:prefix=handle.read(1)
    if prefix==b'{':
        value=json.loads(Path(path).read_text(encoding='utf-8'))
        if value.get('pulse_projection')!=1 or value.get('status')!=expected_status or not isinstance(value.get('rows'),list) or any(not isinstance(r,dict) or r.get('Status')!=expected_status or 'Started Date' not in r for r in value['rows']):
            raise ValueError('Invalid cloud chat projection')
        return value['rows']
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist())>100_000_000:
            raise ValueError('Workbook exceeds extraction size limit')
        shared=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            shared=[''.join(n.itertext()) for n in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('s:si',NS)]
        sheets=[n for n in z.namelist() if n.startswith('xl/worksheets/sheet') and n.endswith('.xml')]
        if len(sheets)!=1: raise ValueError('Expected one Twixor data sheet')
        table=[]
        for row in ET.fromstring(z.read(sheets[0])).findall('s:sheetData/s:row',NS):
            cells={}
            for c in row.findall('s:c',NS):
                key=''.join(v for v in c.get('r','') if v.isalpha())
                value=c.find('s:v',NS)
                value=value.text if value is not None else ''
                if c.get('t')=='s': value=shared[int(value)]
                if c.get('t')=='inlineStr': value=''.join(c.find('s:is',NS).itertext())
                cells[key]=value
            if cells: table.append(cells)
        if not table: raise ValueError('Empty export')
        headers=table[0]
        if 'Status' not in headers.values() or 'Started Date' not in headers.values():
            raise ValueError('Unrecognized Twixor export headers')
        result=[{headers[k]:v for k,v in row.items() if k in headers} for row in table[1:]]
        if any(r.get('Status')!=expected_status for r in result):
            raise ValueError('Unexpected state or non-data row in export')
        return result


def seconds(row,key):
    # A zero without evidence of a human first response is not a measured zero.
    if not row.get('First Response Time (FR)') or not row.get(key+'(Formatted)'):
        return None
    try: value=float(row[key])
    except (ValueError,KeyError): return None
    return value if math.isfinite(value) and value>=0 else None


MISSED_INTERVAL_FIELDS=('Missed Chat PickUp Interval','Missed Duration','Missed Chat Pickup Interval')


def missed_interval(row):
    """Seconds a chat sat missed before pickup: plain seconds or HH:MM:SS (Twixor has used both names)."""
    for key in MISSED_INTERVAL_FIELDS:
        raw=str(row.get(key,'') or '').strip()
        if not raw:continue
        try:
            if ':' in raw:
                parts=[float(p) for p in raw.split(':')]
                value=sum(p*60**i for i,p in enumerate(reversed(parts)))
            else:value=float(raw)
        except ValueError:continue
        if math.isfinite(value):return value
    return None


def chat_start(row):
    local=row.get('Started Date(Local)')
    if local:
        try:started=datetime.strptime(local,'%Y-%m-%d %I:%M:%S %p')
        except ValueError:started=datetime.fromisoformat(local)
        return started.replace(tzinfo=DUBAI) if started.tzinfo is None else started.astimezone(DUBAI)
    started=datetime.fromisoformat(row['Started Date'].replace('Z','+00:00'))
    return started.replace(tzinfo=DUBAI) if started.tzinfo is None else started.astimezone(DUBAI)


def missed_pickups(closed,days=None,missed=()):
    """Missed chats grouped by Dubai chat start date, 08:00-18:00 inclusive.

    Counts closed chats that waited in a missed state before pickup (missed interval > 0)
    plus chats that ended in the MISSED state and were never picked up.
    """
    counts=Counter()
    def add(row):
        started=chat_start(row);day=started.date().isoformat()
        if (days is None or day in days) and time(8)<=started.time()<=time(18):counts[day]+=1
    for row in closed:
        interval=missed_interval(row)
        if interval is not None and interval>0:add(row)
    for row in missed:add(row)
    return counts



def summarize(closed,missed,day,complete_day_bounds=False):
    left=datetime.fromisoformat(day+'T00:00:00+04:00')
    right=left+timedelta(days=1)
    outside={}
    for name,rows,field in [('closed',closed,'Closed Date'),('missed',missed,'Missed Date')]:
        outside[name]=sum(not left<=datetime.fromisoformat(r[field].replace('Z','+00:00'))<right for r in rows)
    if any(outside.values()): raise ValueError('Export contains completion/missed dates outside the requested Dubai day: '+str(outside))
    carryover=sum(datetime.fromisoformat(r['Started Date'].replace('Z','+00:00'))<left for r in closed)
    agents=[]
    for name in sorted({r.get('Agent') or '[Unassigned]' for r in closed}):
        rows=[r for r in closed if (r.get('Agent') or '[Unassigned]')==name]
        pickup=[v for r in rows if (v:=seconds(r,'Agent PickUp FR Duration')) is not None]
        wait=[v for r in rows if (v:=seconds(r,'Customer Start FR Duration')) is not None]
        agents.append({'source_agent_name':name,'closed_rows':len(rows),
            'pickup_fr_samples':len(pickup),'pickup_fr_mean_seconds':statistics.mean(pickup) if pickup else None,
            'pickup_fr_median_seconds':statistics.median(pickup) if pickup else None,
            'customer_fr_samples':len(wait),'customer_fr_mean_seconds':statistics.mean(wait) if wait else None})
    return {'business_date':day,'timezone':'Asia/Dubai','source':'Twixor native exports',
            'phase':'actual export summary; completeness not certified','closed_rows':len(closed),'missed_rows':len(missed),
            'closed_by_department':dict(Counter(r.get('Department','Unknown') for r in closed)),
            'missed_by_department':dict(Counter(r.get('Department','Unknown') for r in missed)),
            'agents':agents,'closed_carryover_rows':carryover,'missed_agent_attribution_available':False,
            'notes':['Counts summarize supplied export rows, not a verified all-channel offered-contact population.',
                     'Full Dubai midnight boundaries were requested; the final minute is included.' if complete_day_bounds else 'The supplied request ended at 23:59:00 Dubai time; last-minute inclusion is unverified.',
                     'Do not calculate missed rate from closed plus missed: cohort overlap and offered total are unverified.',
                     'Do not infer eligible work hours from chat Duration. Agent identities remain source names.',
                     'No combined scores, rankings or Slack delivery are generated.']}


def markdown(result):
    f=lambda v:'Unavailable' if v is None else f'{v:.1f}'
    text=[f"# Twixor actual export summary — {result['business_date']}",'',
          f"**{result['closed_rows']} closed-chat rows; {result['missed_rows']} missed-chat rows.** Dubai business day. Source export completeness is not yet certified.",'',
          f"All closed timestamps and missed timestamps fall on this date. {result['closed_carryover_rows']} closed chats started on an earlier day and are retained as completed work. Response statistics describe this closure cohort, not only responses made during the reporting day.",'',
          '| Agent name in Twixor | Closed rows | Pickup FR samples | Mean pickup FR (seconds) | Median pickup FR (seconds) | Mean customer-start FR (seconds) |',
          '|---|---:|---:|---:|---:|---:|']
    for r in result['agents']:
        name=r['source_agent_name'].replace('|','\\|').replace('\n',' ')
        text.append(f"| {name} | {r['closed_rows']} | {r['pickup_fr_samples']} | {f(r['pickup_fr_mean_seconds'])} | {f(r['pickup_fr_median_seconds'])} | {f(r['customer_fr_mean_seconds'])} |")
    text+=['','Pickup FR measures first-response duration after agent pickup, as labeled in the export. Customer-start FR includes the earlier wait. Blank response evidence is excluded, not treated as zero.','',
           'Missed chats by department: '+', '.join(f'{k}: {v}' for k,v in result['missed_by_department'].items())+'.',
           'The missed export has no agent column, so these misses are not charged to individual agents.','',
           '## Checks before combining sources','']
    text+=['- '+n for n in result['notes']]
    if result.get('aliases_confirmed'):
        from rosters import DEFAULT_ALIASES
        text+=['- Confirmed aliases: '+'; '.join(f'{alias} = {name}' for alias,name in DEFAULT_ALIASES.items())+'.']
    text+=['', 'Source provenance: Twixor XLSX exports. This summary excludes customer names, phones, IP addresses, chats and notes.','']
    return '\n'.join(text)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--closed',required=True);p.add_argument('--missed',required=True)
    p.add_argument('--date',required=True);p.add_argument('--output',required=True)
    args=p.parse_args()
    result=summarize(read_export(args.closed,'CLOSED'),read_export(args.missed,'MISSED'),args.date)
    result['file_sha256']={name:hashlib.sha256(Path(path).read_bytes()).hexdigest() for name,path in [('closed',args.closed),('missed',args.missed)]}
    prefix=Path(args.output);prefix.parent.mkdir(parents=True,exist_ok=True)
    prefix.with_suffix('.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    prefix.with_suffix('.md').write_text(markdown(result),encoding='utf-8')
    print(json.dumps({'closed_rows':result['closed_rows'],'missed_rows':result['missed_rows'],'agents':result['agents']}))


if __name__=='__main__':main()
