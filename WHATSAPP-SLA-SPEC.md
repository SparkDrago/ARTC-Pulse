# WhatsApp SLA Control Tower — implementation specification

Status: specification only; no scheduled job, Slack delivery, Twixor assignment write or production migration has been activated.

Prepared for ARTC Pulse on 17 October 2026. The supervisor selected **online Pulse, with no running PC**. This replaces the Windows-hosting setting in the pasted brief. Existing accounts, reporting rosters and the saved cloud Twixor connection are the integration points. No ChatGPT subscription, conversational automation or AI API is part of the runtime.

## 1. Outcome and initial settings

Agents should see which chats need attention, what response is due and how long remains. Supervisors should see coverage, current ownership, unattended work and alert-delivery problems. Slack provides reminders; Twixor remains the chat-handling system.

| Setting | Initial value | Meaning |
| --- | --- | --- |
| Pickup SLA | 60 seconds | Chat enters the human queue → accepted by an agent |
| First-response SLA | 120 seconds | Chat enters the human queue → first human agent reply |
| Customer-reply SLA | 180 seconds | Oldest unanswered customer message in the current waiting episode → human reply |
| Supervisor escalation | 300 seconds | Current unanswered episode reaches five minutes, not five minutes after its SLA deadline |
| Rotation | Manual | Supervisor selects weekly chat duty, backup and dated overrides |
| Slack mode | Both | Assigned/duty agent DM plus a configured team channel; escalation also reaches configured supervisors |
| Hosting | Online | Existing Pulse on Vercel, existing Supabase database, finite background checks |
| Collection cadence | Proposed 15 seconds | Target check interval, subject to verified Twixor limits and measured free-tier headroom |
| Initial execution state | Shadow | Calculate and preview alerts without sending them |

First-response timing is deliberately end-to-end from queue entry. A pickup does not restart that clock. Make this baseline explicit in Settings; the sample's `startFRDuration` and `pickUpFRDuration` are different measurements.

SLA thresholds are operational targets. A 15-second poll adds detection delay, plus provider/network/scheduling delay; it is not a hard real-time delivery guarantee. Browsers may animate the countdown every second using the server timestamp, but cannot make an old observation current.

## 2. Confirmed evidence and gaps

### Confirmed from the supplied capture

- The accepted/active history request uses `GET /e/enterprise/chat/history`, `state=2`, `from=0`, `perPage=10`, `departmentsRequired=false`, `subscribe=0` and explicit date boundaries.
- The response contains `response.chats`, `response.users` and `response.more`. Follow pagination completely; a single page is not a full snapshot.
- Relevant fields include `chatId`, `state`, `startedOn`, `handlingAgent`, `pickedUpTime`, `firstResponseTime`, `lastAgentReply`, `lastModifiedOn`, and timestamps/actor types within `messages`.
- The samples distinguish customer messages (`actionType=1`), acceptance (`2`), agent messages (`3`) and a system event (`0`). Confirm these interpretations against fresh read-only samples before activation.
- `MOC_ENTERPRISE` user records can associate a provider user ID with a reporting identity. `MOC_CUSTOMER` is never an agent mapping.
- The supplied `wss://twixor.karix.ae/actions` `monitorChat` frames provide aggregate counters. They do not establish an individual chat's owner, unanswered message time or SLA deadline.

Raw request tokens, customer names/numbers, message text, attachments and email addresses from the paste must not become fixtures, configuration, logs or Slack content. Use Pulse's securely saved provider session; captured historical tokens are not configuration.

### Must verify before alerts can go live

1. The authoritative waiting/unpicked chat list and its state code. **Do not assume state 1**, and do not use missed state 4 as a waiting list. Accepted state 2 alone misses chats nobody accepted.
2. Pagination semantics, stable ordering and whether an active-chat request can include all still-open chats regardless of start date. A today-only query must not lose overnight/carryover chats.
3. Whether chat message arrays are complete, truncated or separately paginated; the authoritative detail route for changed chats if necessary.
4. Assignment/transfer/closure events, bot-versus-human reply semantics and the timestamp units/timezones.
5. Source refresh/rate limits and a permitted sustainable polling rate.
6. Existing Supabase project support for `pg_cron`, `pg_net` and Vault, plus the permissions to enable/use them. Public product support is not proof that this project's extensions are enabled.
7. Slack workspace, channel, bot installation and agent/supervisor user-ID mappings.

An incomplete source contract must show “pickup monitoring unavailable” or “reply evidence incomplete”, not a reassuring green status.

## 3. Proposed cloud architecture

```mermaid
flowchart LR
    Clock[Supabase Cron] -->|Authenticated short request| Tick[Pulse monitor endpoint]
    Tick -->|Read-only lists and changed-chat details| Twixor[Twixor Karix]
    Tick --> State[(Private SLA state and outbox)]
    State --> Dispatch[Bounded Slack dispatcher]
    Dispatch --> Agent[Agent direct message]
    Dispatch --> Channel[Team channel / supervisor]
    State --> UI[Pulse SLA Control Tower]
```

Use the existing Python backend and PostgreSQL connection. The scheduled endpoint is a finite request, not a Windows process, an open browser, a chat heartbeat or an indefinitely running WebSocket client. The aggregate WebSocket may remain a diagnostic or future verified event hint; it does not replace chat-level evidence.

Supabase documents sub-minute Cron and HTTP requests through `pg_net`. This makes a recurring cloud check a plausible design for the existing database. Vercel Hobby's built-in cron currently allows only daily execution and cannot meet these targets. These are platform facts; project permissions, usage and vendor behavior still require verification. [Supabase Cron](https://supabase.com/docs/guides/cron), [pg_net](https://supabase.com/docs/guides/database/extensions/pg_net), [Vercel cron limits](https://vercel.com/docs/cron-jobs/usage-and-pricing).

### One bounded tick

1. Validate the dedicated scheduler credential before opening an application workspace. It authorizes only monitor/dispatch work, never supervisor, roster, CRM or Fair Play endpoints.
2. Read the global enable/pause flag and proposed business-hours policy. Acquire one database lease with a fencing token. An overlapping request exits without collecting or sending.
3. Reuse the encrypted Twixor session; never sign in or replace an agent's existing session on every poll. Expiry/MFA/CAPTCHA becomes a visible reconnect state.
4. Fetch waiting and accepted lists, fully paginated, within a wall-time/request/response-size budget. Fetch authoritative details where the list cannot prove a timestamp or changed message episode.
5. Project permitted fields immediately. Discard customer/message bodies before persistence. Validate required timestamps and identity mappings.
6. Atomically commit the fresh observation, SLA episodes and uniquely keyed alert intents. An incomplete list cannot mark missing chats closed or overwrite a complete snapshot with zero.
7. Dispatch a bounded number of due outbox entries, rechecking pause, observation freshness, current chat ownership and whether a reply already cleared the episode. Persist results before processing another event.
8. Release the lease and save sanitized health/usage counters. Cron receives a small status response, not chat records.

Initial proposed request budget: 12 seconds within a 15-second cadence. The final budget must fit the selected function limits and measured source latency. If complete collection cannot fit, show degraded monitoring and revise the collection strategy; never silently truncate.

No existing `/api/live` snapshot loop or global Fair Play mutation lease should be reused as the scheduler. Monitoring must not block lead allocation or repeatedly hydrate historical report artifacts.

### Credentials and scheduler

- A dedicated, narrowly scoped monitor secret is stored server-side and in Supabase Vault for the fixed HTTPS scheduler destination. Do not put credentials into URLs, SQL output, browser bundles or job logs.
- Validate requests with constant-time credential checks; add timestamp/nonce binding and replay rejection if using a signed request scheme. Normal user sessions and CSRF enforcement remain intact.
- One versioned scheduler job; repeated deployment updates the named job rather than creating duplicates. Disable monitoring immediately with a durable server-side flag, independently of scheduler removal.
- App and migration setup must leave dispatch disabled until the source checks, Slack routing and shadow acceptance tests pass.

## 4. Chat and clock state machine

| State | Required evidence | Clock / next action |
| --- | --- | --- |
| Waiting for pickup | Confirmed human-queue chat, no acceptance | Pickup due at queue entry +60s |
| Accepted, no human reply | Agent acceptance and no first human reply | First response due at queue entry +120s |
| Agent owes reply | Customer message after the latest human agent reply | Reply due at oldest unanswered customer message +180s |
| Customer's turn | Latest relevant reply is a human agent reply | No agent reply countdown |
| Transferred | Confirmed provider owner change | Route to new owner; preserve the unanswered episode's original start |
| Closed / missed | Explicit authoritative terminal state | Stop active reminders; keep the final outcome |
| Evidence uncertain / stale | Missing timestamps, incomplete messages or failed refresh | Show last known observation and freshness; suppress new performance conclusions and automatic breach alerts |

For every phase store the start, deadline and policy version. Do not derive a pending reply from `lastModifiedOn`: assignment, tags and system activity can modify a chat without a customer reply.

### Clock rules

- Parse `$date` values as epoch milliseconds. Store UTC; display Asia/Dubai. A server timestamp anchors browser countdowns.
- A system greeting and pickup/assignment action are not a human first response.
- Consecutive customer messages belong to one unanswered episode; another customer message does not restart the 180-second clock.
- A verified human reply clears the current episode. A later customer message starts a new episode.
- A transfer changes the recipient, not the chat's age or deadline. Keep an audit trail of who held it at each observation; do not retroactively blame the new owner for the old owner's elapsed interval.
- A Slack acknowledgment records “seen” only. It cannot accept a chat, send a Twixor reply, close the episode or stop its SLA clock.
- Use actual provider event timestamps for pickup/first-response results, not the time Pulse happened to poll.
- If a chat disappears from a partial/date-filtered list, its closure is unknown. Require terminal evidence before resolving it.
- At recovery after an outage, send only the currently relevant alert level after fresh confirmation. Do not replay every missed warning stage or treat the outage as verified agent inactivity.
- Policy changes apply to new episodes by default. Re-timing existing episodes needs a deliberate supervisor action with preview and audit history; prevent a mass alert burst.

### Carryovers and business hours

The source date filter must include still-open older chats. Prefer an authoritative open-chat list without a start-date cutoff. If Twixor requires date partitions, reconcile durable known-open IDs with verified queue totals and an agreed bootstrap horizon. If these cannot be reconciled, mark the bootstrap incomplete.

Service hours were not specified in this request. Proposed starting point: Pulse's 08:00–18:00 Dubai window, editable before activation. Define whether clocks run continuously or count service seconds. Do not silently choose one for production; off-hours routing and escalation need a supervisor policy. Raw event times remain intact whichever policy is selected.

## 5. Manual weekly chat duty and ownership

Reuse stable reporting-person IDs from Accounts → Reporting rosters. Adding, archiving or replacing an agent must not transfer another person's identity/history.

Supervisors can edit:

- Week starting Monday in Dubai, primary chat-duty agent, ordered backup(s), service window and supervisor escalation recipients.
- Dated overrides for leave, absence, shift changes or an immediate cover switch, with effective start/end times and an audit reason.
- Twixor user-ID and Slack user-ID mappings for each reporting person. Do not map customers by email/name guesses.
- A preview of this week's assignment and each uncovered interval.

When fresh GreytHR evidence says the planned primary is off/away, use a reviewed override or the next scheduled, available backup. Stale or unresolved roster evidence is “availability unverified”; route the coverage issue to the supervisor instead of silently declaring someone available. Supervisor overrides are explicit and audited.

**Planned duty is different from Twixor ownership.** In the current round-robin arrangement, accepted-chat reminders follow Twixor's actual assigned agent, even if that person is not the weekly primary. Unpicked chats go to the current duty recipient and channel. An unavailable/unmapped owner creates a supervisor routing exception.

This first version reads Twixor assignments. Selecting a weekly primary does not reconfigure round-robin or transfer a chat. Automatic Twixor routing changes would require a separately verified write API, authorization and recovery rules; none was supplied.

## 6. Slack notification policy

“Both” means direct agent notification and shared channel visibility. Actual workspace/channel/user IDs and a configured Slack app are required before sending. Configure secrets only through a secure supervisor form; no Codex Slack plugin is required for the website's runtime.

| Event | Agent/duty DM | Team channel | Supervisor |
| --- | --- | --- | --- |
| New chat needing pickup/reply | One initial notification | One new-chat thread | Only if no duty/owner mapping exists |
| Near deadline | One optional warning at 80% of the current limit | Thread update, no repeated new post | No |
| SLA breached | One breach notification per episode/phase | Update the chat thread | At configured escalation point |
| Still unanswered at 300s | Current owner reminder | Escalation in the same thread | Configured supervisor DM or escalation channel |
| Replied / picked up / closed | Update the existing relevant status | Resolve/update the thread | Update a prior escalation where possible |
| Transfer | Notify the new owner if action remains due | Update owner in thread | Only for a routing exception |
| Provider disconnected / monitor stale | No customer-specific claims | One deduplicated operational incident if Slack is healthy | Reconnect action |

Illustrative sanitized alert:

> WhatsApp chat CH-7F2 needs pickup. Waiting 64s · pickup target 60s · 4s over. Chat duty: assigned agent. Open Pulse to review; open Twixor to respond.

Slack contains an opaque Pulse chat reference, internal agent/duty label, phase, elapsed/remaining time, observation freshness and a link. No customer name, number, message text or attachment is posted. This is an example, not a real event.

### Delivery behavior

- Stable alert key: `(chat_key, episode_key, phase, policy_version, severity, recipient)` with a unique database constraint. A monitor restart or repeated poll cannot create another intent for the same stage.
- Use a persisted outbox and fenced claims. Check the current episode/owner again before dispatch so a queued alert is not knowingly sent after a reply or transfer.
- Respect Slack `Retry-After`; schedule a bounded retry. Do not retry permanent permission/channel errors indefinitely.
- A network timeout after a send is **delivery unknown**, not automatically failed. Exactly-once external delivery cannot be promised. Reconcile a recorded message identifier when available; otherwise surface the uncertainty and avoid a blind resend loop. Current unresolved chats can still progress to a distinct escalation event.
- Store Slack `channel`/`ts` for thread/status updates. Batch operational incidents and keep per-channel delivery at or below Slack's documented rate.
- Least initial bot access: `chat:write`; `im:write` if opening direct-message conversations. Use explicitly supplied user/channel IDs; do not request email-directory access merely for mapping. Invite the bot to the configured channel rather than granting write access to every public channel.
- Test sends, production enablement and recipient changes require an explicit supervisor action. No test message is sent by this specification.

References: [Slack posting](https://docs.slack.dev/reference/methods/chat.postmessage/), [opening DMs](https://docs.slack.dev/reference/methods/conversations.open/), [rate limits](https://docs.slack.dev/apis/web-api/rate-limits/).

## 7. Pulse interface and access

Add a **WhatsApp SLA** view alongside existing Live snapshots, with four meaningful queues: Needs pickup, Needs first response, Needs agent reply, and Escalated. Show the current weekly duty and backup, freshness, monitored versus incomplete counts, and delivery health.

Each row shows opaque reference, actual Twixor owner, planned duty where relevant, current phase, waiting duration, deadline, last observation and latest alert state. Sort by urgency/oldest deadline. “Customer's turn” is visually separate and never presented as an agent breach.

Agents can see chats assigned to their mapped identity and unassigned chats for which they are the active duty recipient. Supervisors can see the full operational queue and edit settings/coverage. Other agents' details are not exposed by hiding rows in JavaScript; enforce access on the server.

Provide explicit states for onboarding, no chats confirmed, incomplete collection, stale observation, expired Twixor session, unmapped owner, no duty cover, Slack permission failure, rate limit, paused monitoring and delivery unknown. Retain scroll/filter/focus during refresh.

In-page sound/browser notifications are opt-in and only supplementary. Background Slack delivery must continue after every Pulse tab is closed. Respect reduced motion; a red timer alone is not the only warning signal.

Acknowledgment and “Open Twixor” are different actions. Do not put a misleading “Accept chat” button in Pulse without an authorized provider write integration.

## 8. Proposed storage and interfaces

These are proposed additions, not existing or deployed endpoints.

| Table | Purpose / important keys |
| --- | --- |
| `pulse_chat_policy` | Versioned thresholds, enable/pause/shadow flags, hours, effective times |
| `pulse_chat_duty` | Stable person IDs, primary/backup, week and dated overrides, actor/revision |
| `pulse_chat_identities` | Provider agent ID ↔ reporting-person ID ↔ Slack user ID; archive history |
| `pulse_chat_state` | Keyed opaque chat ID, encrypted provider lookup ID, owner, phase, timestamps, freshness/version |
| `pulse_chat_episodes` | One unanswered episode with phase starts/deadlines and final result |
| `pulse_chat_alert_outbox` | Unique alert key, recipient, severity, due/claim/delivery state, Slack reference |
| `pulse_chat_monitor_runs` | Sanitized health, pagination completeness, latency, counts, bytes, lease generation |
| `pulse_chat_audit` | Policy/duty/acknowledgment changes and delivery review, with actor/time |

Use database migrations with transactions and indexes for active deadlines and due outbox items. Enable RLS and revoke public `anon`/`authenticated` table access, following the current private Pulse model. Application authorization still checks supervisor/agent scope.

Keep the keyed-hash secret and encryption keys stable across deploys; do not replace `PULSE_DATA_KEY`. Never serialize raw Twixor objects into these tables or existing artifact storage.

Proposed routes:

- `GET /api/chat-monitor/status` — filtered operational view, server time, snapshot revision and freshness.
- `GET/POST /api/chat-monitor/settings` — supervisor only; versioned policy validation.
- `GET/POST /api/chat-monitor/duty` — supervisor only; manual weekly coverage and dated overrides.
- `POST /api/chat-monitor/ack` — authenticated authorized agent/supervisor; records seen status only.
- `POST /api/chat-monitor/test-notification` — supervisor only; explicit destination preview and test action.
- `POST /api/internal/chat-monitor/tick` — narrowly scoped scheduler authentication, enable checks and lease.

Implement a dedicated client projection/paginator, SLA state module and Slack outbox dispatcher rather than adding side effects to `podium.py`, `career.py` or report export calculations. Add the new modules to the existing Vercel/Render source allowlists when implementation is ready. Shared cloud/local source remains editable here; deployment publishes the hosted version.

## 9. Reliability, retention and free-tier controls

- Start with shadow mode, one scheduled job and measured request budgets. No paid plan, auto-upgrade, additional database or paid queue is provisioned by this design.
- At a 15-second cadence over a proposed 10-hour service day, the upper scheduling estimate is 2,400 checks/day or 72,000 in a 30-day month. At 24 hours it is 172,800/month. These are arithmetic estimates, not observed vendor/API usage or proof of free-tier capacity.
- Track function invocations/CPU/memory time, database transfer, response bytes, Twixor requests and Slack sends. Measure real workloads before committing to a cadence. Pagination and vendor payload size can dominate costs.
- Do not load all report history, user records, credentials or artifacts on each check. Query only monitor configuration, changed chat state and due alerts. Return small responses and bounded UI views with revision-based conditional refresh.
- Prefer changed-chat details and a lightweight list if Twixor exposes a verified supported option. The supplied history response includes message bodies, so do not assume a metadata-only mode exists.
- Proposed retention: active state until confirmed terminal outcome; minimized per-chat operational detail 7 days after closure; sanitized alert/duty/policy audit 90 days; daily aggregate counts thereafter. Shorter/longer retention is a supervisor policy, not a reason to keep transcripts.
- Unknown source status is not zero workload and never creates a Podium penalty. SLA monitoring does not change performance scores, career XP, AUX decisions, lead ownership or Fair Play pause/protection state.
- Supabase Free currently lists 500 MB database capacity, 5 GB egress and project pausing after inactivity. Free usage has no uptime guarantee in this design. Do not use artificial traffic to defeat provider inactivity rules. If the project is paused, over quota or the scheduler stops, monitoring stops and the UI must report it. [Supabase pricing](https://supabase.com/pricing).
- A scheduler and a monitor in the same database cannot independently report that entire database's outage. The UI can report the last heartbeat when reachable; guaranteed external outage alerting is outside this unpaid design.
- Keep the existing hosting plan and terms eligibility in view. Do not treat a second scheduler as removing any Vercel usage or business-hosting requirements.

## 10. Implementation and activation sequence

1. **Read-only source validation:** connect through the saved Twixor session, confirm waiting/active pagination, message completeness, carryovers, identity mapping and rate limits. Store only sanitized findings and synthetic fixtures.
2. **Core state and offline tests:** implement timestamp parsing, clock transitions, duty resolution, role projection, persistence and delivery intents. No Slack sends.
3. **Pulse shadow UI:** show real read-only observations and would-send alert previews. Supervisors configure hours, manual duty, Slack IDs and recipients. Incomplete prerequisites remain visible.
4. **Scheduler readiness:** verify existing Supabase extensions/permissions and quota headroom; prepare reversible migrations and one disabled named job. An explicit enable action activates recurring checks.
5. **One approved test:** an authorized supervisor selects a real Slack destination and triggers a clearly marked synthetic test. Verify channel and DM routing, bot access and delivery status.
6. **Short shadow observation:** compare timestamps and owner changes against Twixor with no customer-level Slack messages; test close/reply/transfer races and a forced reconnect.
7. **Enable monitoring:** supervisor reviews the concrete recipient/coverage preview, enables dispatch and confirms a controlled real-chat scenario. Recheck operation with all browser tabs closed and the local PC stopped.
8. **Publish and maintain:** deploy source from this workspace to the existing site. Apply explicit versioned migrations. Deploy/rollback must not replay old alerts, reset chat episodes or create another cron job. A durable dispatch pause is the first rollback action.

### Acceptance scenarios

- New unpicked chat reaches the configured duty recipient; 60s pickup breach and 300s escalation occur once after fresh source confirmation.
- Pickup at 50s, no agent reply: first response remains due at queue entry +120s.
- Three customer messages at t=0, 30 and 90s: reply deadline remains t=180s. A human reply clears it; a later customer message starts a new episode.
- Bots/system messages, acceptance, tag edits, typing activity and Slack acknowledgments do not stop the human-response clock.
- Transfers and manual cover changes route reminders correctly without resetting deadlines or rewriting past ownership.
- Paging, midnight/month carryovers, duplicate/out-of-order records and equal timestamps do not drop or double-count a chat.
- Missing queue API, partial pages, truncated messages, vendor failure or clock anomalies show incomplete/stale status and preserve prior observations.
- Repeated ticks, two concurrent invocations and a crash after claim do not create duplicate local alert intents. Slack ambiguous delivery is visible and is not described as exactly once.
- Reply/close/pause arriving before dispatch suppresses the now-obsolete queued notification.
- Slack 429/Retry-After, missing permission, unknown channel, archived user and delivery timeout produce actionable status without leaking tokens or customer data.
- Primary leave, backup leave, no cover, changed roster identity and unmapped provider owner remain editable and auditable.
- Agent API requests cannot read another agent's chat details or edit policy/duty. Public database roles cannot read monitor tables.
- All browser tabs closed and the PC off: scheduled collection and authorized Slack alerts still run. Provider outage/free-tier pause is reported honestly when service becomes reachable.
- Local builds and cloud deployment use the same source; publication preserves existing accounts, career awards, reports and CRM allocation protections.

## 11. Inputs still needed

- Slack team/escalation channel and whether agent DMs are intended by “both” (the provisional interpretation above).
- Slack app/bot setup and stable Slack user IDs for agents and supervisors, entered through a secure setup flow.
- First weekly chat-duty primary/backup and the service-hours/off-hours policy.
- Fresh source verification of the waiting-chat list and message-history completeness.

These block live activation, not completion of this specification. No production tracker or notification delivery is claimed by this document.
