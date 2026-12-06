"""Synthetic fixtures: none of these names or results come from the user capture."""
from datetime import timedelta
from engine import instant
from store import SCHEMAS, to_csv

DEMO_DAY='2026-10-09'
DEMO_AS_OF='2026-10-09T16:00:00+04:00'


def fixtures():
    data={k:[] for k in SCHEMAS}
    for ix,(name,role,count) in enumerate([
        ('Lena Brooks','voice',66),('Samir Ellis','voice',59),
        ('Ava Reed','chat',37),('Hana Wells','chat',33),
        ('Omar Lane','crm',20),('Mira Hayes','crm',17),
    ]):
        agent=f'demo-{ix+1}'
        add=lambda table,**r:data[table].append(dict(r,updated_at=DEMO_AS_OF))
        add('agents',record_id=agent,name=name,team='ARTC · sample team')
        for n,(start,end,activity) in enumerate([
            ('09:00','12:00','work'),('12:00','12:30','break'),
            ('12:30','14:30','work'),('14:30','15:00','coaching')]):
            add('intervals',record_id=f'{agent}-i{n}',agent_id=agent,role=role,
                start_at=f'{DEMO_DAY}T{start}:00+04:00',end_at=f'{DEMO_DAY}T{end}:00+04:00',
                activity=activity,share=1,adherent=not (ix==5 and n==2))
        for n in range(count):
            completed=instant(DEMO_DAY+'T09:05:00+04:00')+timedelta(minutes=n*4)
            add('work',record_id=f'{agent}-w{n}',unit_id=f'{agent}-unit{n}',source={'voice':'bright_pattern','chat':'twixor','crm':'zoho'}[role],
                agent_id=agent,role=role,completed_at=completed.isoformat(),credit_share=1,valid=True)
        for n in range(4 if ix==3 else 5):
            add('qa',record_id=f'{agent}-q{n}',agent_id=agent,role=role,
                work_at=f'{DEMO_DAY}T10:00:00+04:00',reviewed_at=f'{DEMO_DAY}T15:00:00+04:00',
                earned=[94,91,93,88,92,89][ix],possible=100,critical_failure=False)
        for n in range(20):
            due=instant(DEMO_DAY+'T09:10:00+04:00')+timedelta(minutes=n*9)
            add('sla',record_id=f'{agent}-s{n}',agent_id=agent,role=role,due_at=due.isoformat(),
                responded_at=(due+timedelta(seconds=-15 if n<18-ix%3 else 45)).isoformat(),target_probability=.9)
            add('outcomes',record_id=f'{agent}-o{n}',agent_id=agent,role=role,
                cohort_at=f'{DEMO_DAY}T10:00:00+04:00',matures_at=(instant(DEMO_DAY+'T10:00:00+04:00')+timedelta(days=14 if role=='crm' else 7)).isoformat(),
                success=None,target_probability=.3 if role=='crm' else .85)
        state=['ready','busy','not_ready','busy','not_ready',''][ix]
        add('status',record_id=f'{agent}-status',agent_id=agent,observed_at=f'{DEMO_DAY}T15:59:55+04:00',
            logged=True,acd_state=state,reason=['','','Chats','','Outbound Task',''][ix],duration_seconds=100+ix*47)
    return data


def seed(store):
    if store.load('demo')['agents']:
        return
    for table,rows in fixtures().items():
        store.ingest(table,to_csv(table,rows),commit=True,dataset='demo')
