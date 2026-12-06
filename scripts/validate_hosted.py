"""Read-only production validation. Run via vercel env run; prints only counts."""
import json
import sys
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.deps/py-cloud'))
sys.path.insert(0,str(ROOT/'app'))
from cloud_store import Database
from cloud_api import canonical
from auth import AGENTS,agent_report

db=Database()
with db.transaction() as connection:
    users=connection.execute('SELECT role,COUNT(*) AS n FROM pulse_users GROUP BY role').fetchall()
    queued=connection.execute("SELECT COUNT(*) AS n FROM pulse_jobs WHERE state='claimed'").fetchone()['n']
status=db.cache('worker-status')
report=db.cache(canonical('/api/analytics',{}))
assert status and time.time()-status['data']['last_seen']<90,'Worker heartbeat is stale'
assert report,'Month-to-yesterday snapshot is absent'
league=report['data']['podium']
assert len(league['agents'])==7 and len(league['metric_definitions'])==12,'Incomplete league projection'
restricted=agent_report(report['data'],AGENTS[4])
assert all(not a.get('metrics') and 'calls' not in a for a in restricted['podium']['agents'] if a['name']!=AGENTS[4]),'Role projection leaked other agent details'
print(json.dumps({'database':'connected','account_counts':{r['role']:r['n'] for r in users},'worker':'online','snapshot_updated':report['at'],'qualifiers':len(league['agents']),'reference_metrics':len(league['metric_definitions']),'report_days':report['data']['requested_days'],'agent_isolation':'passed','claimed_jobs':queued,'production_crm_writes_from_validation':0}))
