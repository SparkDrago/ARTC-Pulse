"""Pure, deterministic pilot calculations. All input datetimes must have offsets."""
from datetime import datetime, timedelta, timezone
from math import isfinite

DUBAI = timezone(timedelta(hours=4), 'Asia/Dubai')
ROLES = ('voice', 'chat', 'crm')


def instant(value):
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        raise ValueError('Expected an ISO timestamp with timezone offset') from None
    if result.tzinfo is None:
        raise ValueError('Timestamps must include a timezone offset')
    return result


def hybrid(fixed, peer, n, agents=5, agent_weeks=20):
    if not all(isfinite(x) for x in (fixed, peer, n)) or fixed <= 0 or peer <= 0 or n < 0:
        raise ValueError('Invalid target inputs')
    weight = .4*n/(n+200) if n >= 200 and agents >= 5 and agent_weeks >= 20 else 0
    return max(.8*fixed, min(1.2*fixed, (1-weight)*fixed + weight*peer))


def components(earned, expected, qa, outcomes, obligations, matched, assessable):
    """Returns raw precision; minimum sample sizes prevent false complete scores."""
    q_raw = sum(r['earned']/r['possible'] for r in qa)/len(qa) if qa else None
    q = min(120, 100*((len(qa)*q_raw+5*.9)/(len(qa)+5))/.9) if len(qa)>=5 else None
    def ratio(rows):
        if len(rows) < 20:
            return None
        e = sum(r['target_probability'] for r in rows)
        prior = 20*e/len(rows)
        return min(120, 100*(sum(r['success'] for r in rows)+prior)/(e+prior)) if e else None
    return {
        'P': min(120, 100*earned/expected) if expected > 0 else None,
        'Q': q, 'O': ratio(outcomes), 'S': ratio(obligations),
        'A': min(100, 100*(matched/assessable)/.95) if assessable > 0 else None,
        'q_raw': q_raw,
    }


def bounds(start, end):
    a = instant(start+'T00:00:00+04:00')
    b = instant(end+'T00:00:00+04:00')+timedelta(days=1)
    if b <= a or b-a > timedelta(days=93):
        raise ValueError('Choose a range of 1 to 93 days')
    return a, b


def calculate(data, config, start, end, as_of):
    left, right = bounds(start, end)
    now = instant(as_of)
    right = min(right, now)
    rows = []
    def in_period(value):
        t = instant(value)
        return left <= t < right
    for agent in data['agents']:
        for role, policy in config['roles'].items():
            own = lambda table: [r for r in data[table] if r['agent_id']==agent['record_id'] and r['role']==role]
            eligible = unknown = scheduled = matched = assessable = 0.0
            max_gap = 0.0
            for r in own('intervals'):
                seconds = max(0, (min(instant(r['end_at']), right)-max(instant(r['start_at']),left)).total_seconds())
                seconds *= r['share']
                if r['activity'] in ('work', 'unknown'):
                    scheduled += seconds
                if r['activity']=='work':
                    eligible += seconds
                elif r['activity']=='unknown':
                    unknown += seconds
                    max_gap = max(max_gap, seconds/r['share'])
                if r['activity'] not in ('unknown','outage'):
                    assessable += seconds
                    if r['adherent']:
                        matched += seconds
            work = [r for r in own('work') if in_period(r['completed_at']) and r['valid']]
            qa = [r for r in own('qa') if in_period(r['work_at']) and instant(r['reviewed_at'])<=now]
            all_outcomes = [r for r in own('outcomes') if in_period(r['cohort_at'])]
            matured = [r for r in all_outcomes if instant(r['matures_at'])<=now and r['success'] is not None]
            due = [r for r in own('sla') if in_period(r['due_at'])]
            obligations = [dict(r, success=r['responded_at'] is not None and instant(r['responded_at'])<=instant(r['due_at'])) for r in due]
            if not (scheduled or assessable or work or qa or all_outcomes or due):
                continue
            rate = hybrid(policy['fixed_rate'], policy['peer_rate'], policy['sample_count'], policy['agents'], policy['agent_weeks'])
            hours = eligible/3600
            earned = sum(r['credit_share'] * policy['standard_minutes'] for r in work)
            expected = hours*rate
            c = components(earned, expected, qa, matured, obligations, matched, assessable)
            # Some mature but unobserved outcomes cannot be excluded from the denominator.
            incomplete_outcomes = any(instant(r['matures_at'])>now or r['success'] is None for r in all_outcomes)
            if incomplete_outcomes:
                c['O'] = None
            coverage = (scheduled-unknown)/scheduled if scheduled else None
            reasons = []
            if not config['calibrated']:
                reasons.append('Targets are illustrative; calibration pending')
            if hours < 2:
                reasons.append('Fewer than 2 eligible hours')
            if len(work) < 10:
                reasons.append('Fewer than 10 completed units')
            if coverage is None or coverage < .98 or max_gap > 300:
                reasons.append('Time coverage is insufficient')
            if len(qa)<5:
                reasons.append('At least 5 quality audits needed')
            elif c['q_raw'] < .85:
                reasons.append('Raw quality is below the 85% award gate')
            if any(r['critical_failure'] for r in qa):
                reasons.append('Critical quality failure needs review')
            if c['S'] is None:
                reasons.append('At least 20 due obligations needed')
            if c['O'] is None:
                reasons.append('Outcome cohort is pending or too small')
            total = sum(c[k]*w for k,w in policy['weights'].items()) if all(c[k] is not None for k in policy['weights']) else None
            pace = .60*c['P']+.25*c['S']+.15*c['A'] if all(c[k] is not None for k in ('P','S','A')) else None
            if hours < 2 or len(work) < 10 or coverage is None or coverage < .98 or max_gap > 300:
                pace = None
            rows.append({
                'agent_id':agent['record_id'],'name':agent['name'],'team':agent['team'], 'role':role,
                'hours':hours,'earned':earned,'expected':expected,'target_rate':rate,
                'units':len(work),'credit_units':sum(r['credit_share'] for r in work),
                'coverage':coverage,'components':c,'score':total,'pace':pace,
                'qa_count':len(qa),'outcome_count':len(matured),'outcomes_pending':len(all_outcomes)-len(matured),
                'sla_count':len(due),'reasons':reasons,'award_eligible':False,
                # Certification needs report reconciliation + approved target lifecycle, not this MVP.
                'phase':'provisional','target_version':config['version'],
            })
    return rows


def status_view(records, agents, as_of):
    now = instant(as_of)
    result=[]
    for a in agents:
        observations = [r for r in records if r['agent_id']==a['record_id'] and instant(r['observed_at'])<=now]
        r = max(observations, key=lambda r: instant(r['observed_at'])) if observations else None
        age = (now-instant(r['observed_at'])).total_seconds() if r else None
        stale = age is None or age>30
        label = 'Unknown'
        if r and not stale:
            if not r['logged']:
                label='Logged out'
            elif not r['acd_state']:
                label='ACD unavailable'
            else:
                label={'ready':'Ready','busy':'Handling','not_ready':'Not ready','after_call_work':'After-call work'}.get(r['acd_state'],'Unknown')
        result.append({'agent_id':a['record_id'],'name':a['name'],'team':a['team'],
                       'label':label,'reason':r['reason'] if r and not stale else '',
                       'stale':stale,'observed_at':r['observed_at'] if r else None,
                       'duration_seconds':r['duration_seconds'] if r and not stale else None})
    return result
