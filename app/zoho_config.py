"""Shared, schema-checked Zoho criteria used by CRM refresh and Fair Play."""
import json
import re
from datetime import date
from pathlib import Path

BASE=Path(__file__).resolve().parent
OPERATORS={'equals','not_equals','greater_than','greater_or_equal','less_than','less_or_equal','contains','not_contains','in','not_in','is_empty','is_not_empty'}
NUMERIC={'integer','long','double','currency','percent','decimal'}
BOOLEAN={'boolean'}

SECTIONS=('pending','overdue')
MAX_CONDITIONS=15
# Field types COQL cannot filter on.
UNSUPPORTED={'profileimage','fileupload','imageupload','multiselectlookup','subform','formula','autonumber','multi_module_lookup'}


def legacy_defaults():
    rule=json.loads((BASE/'qualifier-rules.json').read_text(encoding='utf-8'))
    return {'date_field':rule['pending']['after_field'],'after_date':rule['pending']['after_value'],
        'status_field':'Lead_Status','excluded_statuses':rule['pending']['excluded_status_query_values'],
        'attempt_field':rule['pending']['empty_field'],'extra':{'pending':[],'overdue':[]}}


def normalize(value):
    """Return the version-2 shape: each section is the supervisor's own list of conditions.

    Version-1 settings (one shared date/status/attempt template plus extras) convert
    losslessly, so saved production criteria keep producing identical queries.
    """
    if not isinstance(value,dict):return value
    if isinstance(value.get('sections'),dict):return {'version':2,'sections':{k:[dict(r) for r in value['sections'].get(k,[])] for k in SECTIONS}}
    legacy=value if {'date_field','after_date','status_field','excluded_statuses','attempt_field'}<=set(value) else None
    if legacy is None:return value
    sections={}
    for kind in SECTIONS:
        rows=[{'field':legacy['date_field'],'operator':'greater_than','value':legacy['after_date']}]
        if legacy['excluded_statuses']:rows.append({'field':legacy['status_field'],'operator':'not_in','value':list(legacy['excluded_statuses'])})
        rows.append({'field':legacy['attempt_field'],'operator':'is_empty' if kind=='pending' else 'is_not_empty','value':None})
        rows.extend(dict(r) for r in (legacy.get('extra') or {}).get(kind,[]))
        sections[kind]=rows
    return {'version':2,'sections':sections}


def defaults():
    return normalize(legacy_defaults())


def settings(root):
    path=Path(root)/'fair-play'/'settings.json'
    saved=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    return normalize(saved.get('zoho_filters')) or defaults()

def field_map(fields):
    return {row['api_name']:row for row in fields if isinstance(row,dict) and isinstance(row.get('api_name'),str)}

def public_fields(fields):
    result=[]
    for row in fields:
        api=row.get('api_name');label=row.get('field_label') or api
        if not isinstance(api,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',api):continue
        kind=row.get('data_type','text')
        if str(kind).lower() in UNSUPPORTED:continue
        picks=row.get('pick_list_values') or []
        lookup=row.get('lookup') or {}
        result.append({'api_name':api,'label':'Assigned To' if api=='Owner' else label,'type':kind,
            'read_only':bool(row.get('read_only')),'lookup_module':lookup.get('api_name') if isinstance(lookup,dict) else None,
            'values':[p.get('display_value') for p in picks if isinstance(p,dict) and isinstance(p.get('display_value'),str)][:250]})
    return result

def validate_condition(row,schema):
    if not isinstance(row,dict) or set(row)-{'field','operator','value'} or not {'field','operator'}<=set(row):raise ValueError('A Zoho condition is incomplete')
    name=row['field'];op=row['operator'];val=row.get('value')
    if not isinstance(name,str) or name not in schema:raise ValueError('Choose a field from the current Zoho schema')
    kind=(schema[name].get('data_type') or 'text').lower()
    if kind in UNSUPPORTED:raise ValueError('Zoho cannot filter on the selected field type')
    if op not in OPERATORS:raise ValueError('Choose a supported Zoho filter operator')
    allowed={'equals','not_equals','in','not_in','is_empty','is_not_empty'}
    if kind in NUMERIC or kind in ('date','datetime'):allowed|={'greater_than','greater_or_equal','less_than','less_or_equal'}
    elif kind not in BOOLEAN:allowed|={'contains','not_contains'}
    if name=='Owner' or schema[name].get('lookup'):allowed={'equals','not_equals','in','not_in','is_empty','is_not_empty'}
    if op not in allowed:raise ValueError('That operator is not supported for '+name)
    if op in ('is_empty','is_not_empty'):return {'field':name,'operator':op,'value':None}
    if isinstance(val,list):
        values=[str(v).strip() for v in val if str(v).strip()]
        if op not in ('in','not_in') or not values or len(values)>200 or any(len(v)>120 for v in values):raise ValueError('Enter up to 200 values for '+name)
        val=list(dict.fromkeys(values))
    elif not isinstance(val,(str,int,float)) or isinstance(val,bool) or isinstance(val,str) and (not val.strip() or len(val)>500):raise ValueError('Enter a value for '+name)
    if kind in ('date','datetime') and op not in ('in','not_in') and not re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2})?',str(val)):raise ValueError('Enter a valid date for '+name)
    if kind in ('date','datetime') and op not in ('in','not_in'):
        try:date.fromisoformat(str(val)[:10])
        except ValueError:raise ValueError('Enter a valid date for '+name) from None
    _literal(val[0] if isinstance(val,list) else val,schema[name])  # numeric/boolean literal check
    return {'field':name,'operator':op,'value':val}


def validate(value,fields):
    """Server-side gate: only schema fields, supported operators and literal values reach COQL."""
    value=normalize(value)
    if not isinstance(value,dict) or not isinstance(value.get('sections'),dict) or set(value['sections'])!=set(SECTIONS):
        raise ValueError('Define both the Pending and Overdue conditions before saving')
    schema=field_map(fields);result={}
    for kind in SECTIONS:
        rows=value['sections'][kind]
        if not isinstance(rows,list) or not 1<=len(rows)<=MAX_CONDITIONS:raise ValueError(kind.capitalize()+' needs between 1 and '+str(MAX_CONDITIONS)+' conditions')
        result[kind]=[validate_condition(r,schema) for r in rows]
    return {'version':2,'sections':result}

def _literal(value,meta):
    kind=(meta.get('data_type') or 'text').lower()
    if kind in NUMERIC:
        text=str(value)
        if not re.fullmatch(r'-?\d+(?:\.\d+)?',text):raise ValueError('Enter a number for the selected Zoho field')
        return text
    if kind in BOOLEAN:
        text=str(value).lower()
        if text not in ('true','false'):raise ValueError('Choose true or false for the selected Zoho field')
        return text
    if kind in ('date','datetime'):
        text=str(value)
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2})?',text):raise ValueError('Enter a valid date for the selected Zoho field')
    return "'"+str(value).replace('\\','\\\\').replace("'","\\'")+"'"

def condition(row,fields):
    schema=field_map(fields);name=row['field'];meta=schema[name];op=row['operator'];value=row.get('value')
    field=name
    if op=='is_empty':return f'{field} is null'
    if op=='is_not_empty':return f'{field} is not null'
    if name=='Owner' and op in ('equals','not_equals'):
        values=[value]
        op='in' if op=='equals' else 'not_in'
    elif op in ('in','not_in'):
        values=value if isinstance(value,list) else re.split(r'[,\n]+',str(value))
        values=[v.strip() for v in values if str(v).strip()]
        if not values:raise ValueError('Enter at least one value for this Zoho filter')
    else:values=[value]
    if op in ('in','not_in'):
        return f"{field} {'in' if op=='in' else 'not in'} ("+', '.join(_literal(v,meta) for v in values)+')'
    if op in ('contains','not_contains'):
        escaped=str(value).replace('\\','\\\\').replace("'","\\'").replace('%','\\%').replace('_','\\_')
        return f"{field} {'not like' if op=='not_contains' else 'like'} '%{escaped}%'"
    signs={'equals':'=','not_equals':'!=','greater_than':'>','greater_or_equal':'>=','less_than':'<','less_or_equal':'<='}
    return f'{field} {signs[op]} {_literal(value,meta)}'

def group(parts,op='and'):
    """Zoho COQL accepts at most two conditions per bracket: build ((a and b) and c), never a and b and c."""
    parts=[p for p in parts if p]
    if not parts:raise ValueError('A Zoho filter needs at least one condition')
    expression=parts[0]
    for part in parts[1:]:expression='('+expression+' '+op+' '+part+')'
    return expression


def clauses(value,fields,section):
    value=normalize(value)
    return [condition(row,fields) for row in value['sections'][section]]

def filter_clauses(value,fields,section):
    return clauses(value,fields,section)

def fields_needed(value):
    value=normalize(value)
    return list(dict.fromkeys(row['field'] for kind in SECTIONS for row in value['sections'][kind]))


def _actual(row,name):
    item=row.get(name)
    return item.get('id') if isinstance(item,dict) else item


def row_matches(condition_row,row):
    name=condition_row['field'];op=condition_row['operator'];got=_actual(row,name);expected=condition_row.get('value')
    empty=got is None or got=='' or got=='-None-' or got==[]
    if op in ('is_empty','is_not_empty'):return empty==(op=='is_empty')
    values=expected if isinstance(expected,list) else (re.split(r'[,\n]+',str(expected)) if op in ('in','not_in') else [expected])
    values=[str(v).strip() for v in values]
    left='' if got is None else str(got)
    if op in ('equals','not_equals','in','not_in'):
        return (left in values)==(op in ('equals','in'))
    if op in ('contains','not_contains'):
        return (str(expected).casefold() in left.casefold())==(op=='contains')
    if empty:return False
    try:comparison=float(left)-float(expected)
    except (TypeError,ValueError):comparison=(left>str(expected))-(left<str(expected))
    return {'greater_than':comparison>0,'greater_or_equal':comparison>=0,'less_than':comparison<0,'less_or_equal':comparison<=0}[op]


def classify(value,row):
    """'pending', 'overdue' or None. A lead matching both is pending (counted once)."""
    value=normalize(value)
    for kind in SECTIONS:
        if all(row_matches(c,row) for c in value['sections'][kind]):return kind
    return None


def matches(value,row):
    return classify(value,row) is not None


LABELS={'equals':'is','not_equals':'is not','in':'is one of','not_in':'excludes','greater_than':'after','greater_or_equal':'on or after',
        'less_than':'before','less_or_equal':'on or before','contains':'contains','not_contains':'does not contain','is_empty':'empty','is_not_empty':'populated'}


def describe(value):
    """Readable summary per section, e.g. 'No_Answer empty · Created_Date after 2026-07-18'."""
    value=normalize(value);result={}
    for kind in SECTIONS:
        parts=[]
        for c in value['sections'][kind]:
            label=LABELS.get(c['operator'],c['operator'])
            if c['operator'] in ('is_empty','is_not_empty'):parts.append(c['field']+' '+label)
            else:
                shown=', '.join(map(str,c['value'])) if isinstance(c['value'],list) else str(c['value'])
                parts.append(c['field']+' '+label+' '+shown)
        result[kind]=' · '.join(parts)
    return result
