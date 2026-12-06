"""Prepare a readable Slack message. Copying never sends it to Slack."""
from datetime import datetime,timezone


def fmt(value,digits=0):
    return 'unavailable' if value is None else f'{value:,.{digits}f}'


def elapsed(minutes):
    if minutes is None:return 'unavailable'
    total=max(0,round(minutes*60));hours,left=divmod(total,3600);mins,secs=divmod(left,60)
    return f'{hours:02d}:{mins:02d}:{secs:02d}'


def span(start,end):
    a,b=datetime.fromisoformat(start),datetime.fromisoformat(end)
    if a==b:return a.strftime('%-d %b %Y') if __import__('os').name!='nt' else f'{a.day} {a:%b %Y}'
    if a.year==b.year and a.month==b.month:return f'{a.day}–{b.day} {b:%b %Y}'
    return f'{a.day} {a:%b %Y} – {b.day} {b:%b %Y}'


def percent(value):return fmt(value,1)+'%' if value is not None else 'unavailable'


def render(report):
    v,c,crm=report.get('voice'),report.get('chat'),report.get('crm',{})
    line='━━━━━━━━━━━━━━━━━━'
    lines=[f"*📊 ARTC Qualifier Operations | {span(report['from'],report['to'])}*",'',
           f"📅 *Reporting period:* {span(report['from'],report['to'])}",
           '🌍 *Timezone:* Dubai',
           f"📞 *Voice coverage:* {report['voice_days']}/{report['requested_days']} days",
           f"💬 *Chat coverage:* {report['chat_days']}/{report['requested_days']} days",'',line,'*📞 Voice Performance*']
    if v:
        lines += [f"• Offered: {fmt(v['offered'])}",f"• Answered: {fmt(v['answered'])}",f"• Abandoned: {fmt(v['abandoned'])}",
                  f"• SLA: {percent(v['sla_pct'])}",f"• AHT: {elapsed(v['aht_minutes'])}",
                  f"⭐ CSAT: {fmt(v['csat'],2)}/5 ({fmt(v['csat_responses'])} ratings)",
                  f"✅ FCR: {percent(v['fcr'])} ({fmt(v['fcr_responses'])} responses)"]
    else:lines.append('Voice report unavailable; source data has not been collected.')
    lines += ['',line,'*💬 WhatsApp Performance*']
    if c:
        lines += [f"• Closed: {fmt(c['closed'])}",f"• Missed: {fmt(c['missed'])}",
                  '  ↳ Pickup interval > 0; start time 08:00–18:00 Dubai (saved report rule)',
                  f"• First response SLA: {percent(c['sla_pct'])} within 00:03:00 ({fmt(c['sla_samples'])} measured chats)",
                  f"⭐ CSAT: {fmt(c['csat'],2)}/5 ({fmt(c['csat_responses'])} ratings)"]
    else:lines.append('Chat report unavailable; source data has not been collected.')
    lines += ['',line,'*📌 Current CRM Backlog*']
    if crm.get('state')=='available':
        snapshot=datetime.fromisoformat(crm['as_of']).astimezone(timezone.utc)
        lines += [f"📍 *Snapshot:* {snapshot.day} {snapshot:%b %Y, %H:%M:%S} UTC",f"• Pending: {fmt(crm['totals']['pending'])}",f"• Overdue: {fmt(crm['totals']['overdue'])} (pending excluded)",'','*👥 Agent Breakdown*']
        for a in crm['agents']:lines += [f"• *{a['name']}*",f"  ↳ Pending: {fmt(a['pending'])} | Overdue: {fmt(a['overdue'])}"]
        if crm.get('inactive_owners'):
            lines += ['','*Archived-owner backlog · review required*']
            for a in crm['inactive_owners']:lines.append(f"• {a['name']}: {fmt(a['pending'])} pending | {fmt(a['overdue'])} overdue")
        if crm.get('stale'):lines.append('⚠️ CRM snapshot is stale; refresh before acting.')
    else:lines.append('CRM backlog unavailable or awaiting reconciliation.')
    missing=[r['date'] for r in report['coverage'] if not r['voice'] or not r['chat']]
    lines += ['',line]
    if missing:lines += ['⚠️ *Incomplete source coverage:* '+', '.join(missing),'Missing data is not zero.']
    verified=sum(a['adherence_days'] for a in report['agents'])
    lines += [f'Login adherence: {verified} verified qualifier shift dates.',
              'Includes Not Ready presence; excludes missing intervals and unresolved leave.',
              'Sales metrics are outside this report.']
    return '\n'.join(lines)
