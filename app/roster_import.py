"""Validate a fresh supervisor-exported GreytHR workbook; retain schedule projection only."""
import calendar,hashlib,io,re,zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from greythr import project
from native_reports import AGENTS
from source_clients import DUBAI
from rosters import names as roster_names,aliases as roster_aliases

NS={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}

def table(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=1_000_000:raise ValueError('Choose a GreytHR roster export under 1 MB')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            files=archive.infolist()
            if len(files)>100 or sum(f.file_size for f in files)>10_000_000:raise ValueError('Roster workbook exceeds extraction limits')
            def xml(name):
                data=archive.read(name)
                if b'<!DOCTYPE' in data or b'<!ENTITY' in data:raise ValueError('Unsupported workbook XML')
                return ET.fromstring(data)
            shared=[]
            if 'xl/sharedStrings.xml' in archive.namelist():shared=[''.join(n.itertext()) for n in xml('xl/sharedStrings.xml').findall('s:si',NS)]
            sheets=[n for n in archive.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml',n)]
            if len(sheets)!=1:raise ValueError('Choose the single-sheet GreytHR Shift Roster Summary export')
            rows=[]
            for row in xml(sheets[0]).findall('s:sheetData/s:row',NS):
                cells={}
                for cell in row.findall('s:c',NS):
                    if cell.find('s:f',NS) is not None:raise ValueError('Roster exports cannot contain formulas')
                    col=re.sub(r'\d','',cell.get('r',''));node=cell.find('s:v',NS);value=node.text if node is not None and node.text else ''
                    if cell.get('t')=='s':value=shared[int(value)]
                    elif cell.get('t')=='inlineStr':value=''.join(cell.find('s:is',NS).itertext())
                    cells[col]=str(value).strip()
                if cells:rows.append(cells)
            return rows
    except (zipfile.BadZipFile,KeyError,IndexError,TypeError,ET.ParseError):raise ValueError('Choose the original GreytHR Excel roster export; previous snapshot kept') from None

def parse(raw,day,legends,actor,now=None,required=None):
    now=now or datetime.now(DUBAI);required=set(AGENTS if required is None else required)
    if day!=now.date().isoformat():raise ValueError('A roster export must be verified for today in Dubai')
    rows=table(raw);title=next((v for row in rows[:3] for v in row.values() if v.startswith('Shift Roster ')),'')
    match=re.fullmatch(r'Shift Roster (?:Report|Summary) (.+)',title)
    try:month=datetime.strptime(match[1],'%B %Y').strftime('%Y-%m') if match else None
    except ValueError:month=None
    if month!=day[:7]:raise ValueError('The roster export must cover the current Dubai month')
    header=next((r for r in rows if 'Name' in r.values() and 'EmployeeNo' in r.values()),None)
    if header is None:raise ValueError('GreytHR roster column headings were not found')
    name_col=next(k for k,v in header.items() if v=='Name')
    dates={k:int(v[:2]) for k,v in header.items() if re.fullmatch(r'\d{2} (?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)',v)}
    count=calendar.monthrange(int(day[:4]),int(day[5:7]))[1]
    if sorted(dates.values())!=list(range(1,count+1)):raise ValueError('The roster export must contain every date in the month')
    if not isinstance(legends,list):raise ValueError('Current GreytHR shift definitions are required')
    shifts={}
    for shift in legends:
        if shift.get('type')!='SHIFT' or not shift.get('code') or 'id' not in shift:continue
        code=shift['code'].strip().upper()
        if code in shifts and shifts[code]!=shift:raise ValueError('GreytHR returned ambiguous shift codes; previous snapshot kept')
        shifts[code]=shift
    leaves={str(r.get('code','')).strip().upper() for r in legends if r.get('type') in ('LEAVE','LEAVE_TYPE')}
    mapping=roster_aliases();wanted=set(roster_names());employees={};source=[];found=set();unresolved=0
    for row in rows:
        name=mapping.get(row.get(name_col),row.get(name_col))
        if name not in wanted:continue
        if name in found:raise ValueError('Duplicate qualifier in the roster export')
        found.add(name);ident=len(employees)+1;employees[ident]=name
        for col,number in dates.items():
            code=row.get(col,'').upper();shift=shifts.get(code);leave=None
            if shift:kind='Regular'
            elif code in ('O','R','H'):kind={'O':'OffDay','R':'RestDay','H':'Holiday'}[code]
            elif code in leaves or code in ('AL','SL','L'):
                kind='Regular';leave=[{'code':'AL' if code=='AL' else 'Leave'}]
            else:
                if number==int(day[8:]) and name in required:
                    label=code if re.fullmatch(r'[A-Za-z0-9_-]{1,16}',code) else 'missing or unsupported'
                    raise ValueError(f'Today\u2019s roster code {label} could not be resolved against {len(shifts)} current GreytHR shift definitions; previous snapshot kept')
                # Current legends can omit retired historical codes. Preserve an
                # explicit unknown interval outside today; never infer work/off
                # or use that unresolved day as allocation evidence.
                kind='Unknown';unresolved+=1
            source.append({'employee':ident,'date':f'{month}-{number:02d}','dayType':{'description':kind},'shift':{'id':shift['id']} if shift else {},'leave':leave})
    if not required<=found:raise ValueError('The roster export must include every active Fair Play qualifier')
    value=project(employees,source,legends,month)
    for row in value['days']:
        if row['leave_recorded']:row['planned_minutes']=0
    today={r['name']:r for r in value['days'] if r['date']==day}
    if any(n not in today or today[n]['planned_minutes'] is None for n in required):raise ValueError('All active qualifiers need resolved shifts or leave/off records for today')
    value.update(source='supervisor-export',verified_on=day,verified_by=actor,source_hash=hashlib.sha256(raw).hexdigest(),collected_at=now.isoformat(),unresolved_other_days=unresolved)
    return value

def fresh(value,day,now=None,required=None):
    now=now or datetime.now(DUBAI)
    try:stamp=datetime.fromisoformat(value['collected_at'])
    except (ValueError,KeyError,TypeError):return False
    return value.get('source')=='supervisor-export' and value.get('complete') is True and value.get('verified_on')==day==now.date().isoformat() and 0<=(now-stamp).total_seconds()<=7200 and set(AGENTS if required is None else required)<={r['name'] for r in value.get('days',[]) if r.get('date')==day}
