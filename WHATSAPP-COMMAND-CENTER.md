# WhatsApp Command Center in ARTC Pulse

Implemented 27 October 2026 in the existing Python / plain JavaScript application. This adapts the supplied handoff to Pulse's current accounts, encrypted Supabase storage and Vercel deployment. It does not introduce a second login system, TypeScript rewrite, paid service, desktop collector or ChatGPT executor.

## Open it

Use **WhatsApp** in the workspace navigation, or `/whatsapp`. Supervisors choose **Twixor · observed events** or **Simulator · practice safely**. Agents have access to their own isolated simulator. Live agent access remains unavailable until current provider identities and all-agent event scope are verified.

The simulator includes a searchable inbox, assigned/unassigned/overdue/resolved filters, English and Arabic messages, quick replies, internal notes, presence, claim, transfer, resolve/reopen, incoming-message simulation, send acknowledgement/failure states, duty primary/backup, a command audit and CSV SLA export. Every simulator mutation is synthetic and stays in Pulse. Simulator histories are isolated by authenticated username; a supervisor may reset their own demo.

## Capability and status matrix

| Capability | Simulator | Twixor WebSocket view |
|---|---|---|
| Conversations and message history | Synthetic, durable | Only references and metadata observed during captured windows; incomplete |
| Incoming messages | Simulated | Observed `customerReplyChat` messages |
| Human replies | Simulated acknowledgements | Observed `agentReplyChat` with matching enterprise actor evidence; provisional |
| Active queue, assignments and full history | Synthetic | Not established by the supplied socket frames |
| Claim / transfer / resolve / reopen | Functional demo commands | Disabled; no verified vendor commands |
| Sending, media and templates to WhatsApp | No external delivery | Disabled |
| Pickup / first response SLA | Confirmed synthetic queue events | Unavailable without human-queue/acceptance evidence |
| Subsequent response SLA | Deterministic event replay | Provisional when both prior human reply and later customer message were observed |
| Slack / background alerts | Preview only | Not enabled |
| API-key integration | Not used | Not used, as requested by the supervisor |

The Karix collection supplied by the supervisor was reviewed at [Karix RCM API for WhatsApp](https://documenter.getpostman.com/view/55912037/2sBY4Jx3ag). It documents messaging and delivery/user-initiated callbacks. The vendor explicitly confirmed that conversation list, assignment and lifecycle APIs are absent. A callback message is not evidence of entry to a human-agent queue. No public callback receiver or API-key sender is enabled in this release. The callback parser is tested as a future adapter boundary only.

## WebSocket operation

**Read events now** opens a finite TLS-verified connection using the Twixor reporting session already saved securely in Connections. The captured browser token from the handoff is not used. The implementation sends only the supplied observed `auth`, `monitorChat`, `ping` and `unsubscribeMonitorChat` frames. It closes the connection on success or failure.

**Watch while this page is open** repeats a short capture window after the previous request finishes. It stops when unchecked or when the page becomes hidden, closes or encounters a request error. Vercel requests do not maintain a permanent subscription. There are gaps between windows, and events sent while no window is open can be missed. A connection acknowledgement does not prove all-agent coverage. These gaps cannot be reconciled using the supplied API collection.

Aggregate counters from `onOpen` / `monitorChat` are labelled separately from individual observed references. Missing events never imply an empty queue. Old snapshots remain visible after failures, with unavailable/stale state. Message bodies, customer names, numbers, provider IDs and user identities are withheld from the live projection. References become keyed hashes before persistence. Unknown action names may be counted, but their payloads are not retained.

## SLA semantics

- Pickup: queue entry +60 seconds; acceptance resolves pickup only.
- First human response: queue entry +120 seconds; pickup does not reset it.
- Later reply: oldest unanswered customer message +180 seconds.
- Escalation preview: obligation start +300 seconds, not breach +300.
- Consecutive customer messages, notes, typing and bot replies cannot reset or resolve a clock.
- A transfer changes responsibility without restarting the customer's wait.
- Pending, failed and unknown commands never count as acknowledged human replies.
- Closing with an unresolved obligation records `closed_unanswered`; it does not pass the obligation.
- Replay sorts by UTC event time and a deterministic tie-breaker. Conflicting duplicate IDs stop reconciliation. Display uses Asia/Dubai.

Live observations are excluded from Podium scoring, career XP and agent performance judgements. Queue entry, acceptance, transfers and closure cannot be inferred from aggregate counters, a date filter, or a chat disappearing from an event window.

## Application-owned API

These are Pulse endpoints, not Twixor endpoints:

| Endpoint | Authorization | Purpose |
|---|---|---|
| `GET /api/whatsapp?mode=live` | Supervisor | Last observed metadata and connection health |
| `GET /api/whatsapp?mode=simulator` | Signed-in user | User's own synthetic workspace |
| `POST /api/whatsapp/refresh` | Supervisor + Origin + CSRF | One finite read-only socket capture |
| `POST /api/whatsapp/command` | Signed-in user + Origin + CSRF + command ID | Simulator actions only |

Commands require `mode: simulator`, the last returned `revision`, an `action`, and an `X-Pulse-Request` 32-character hexadecimal ID. Supported actions: `claim`, `transfer` (`to`), `send` (`text`, `outcome`), `receive` (`text`), `note` (`text`), `close`, `reopen`, `presence`, `coverage` (supervisors), `reset`. Conversation actions include `chat`. The same command ID with the same body returns its acknowledgement without replay; reuse for a different body is rejected. Concurrent mutations lock one simulator row and check its revision.

## Persistence, security and hosting

`whatsapp_center.py` creates the additive `pulse_whatsapp` table through the existing schema mechanism. Each workspace stores encrypted state and a revision; Supabase RLS is enabled and browser database roles are denied by the existing storage layer. No existing reports, accounts, Fair Play history or provider credentials are replaced. A separate `whatsapp-events` lease limits overlapping socket refreshes without blocking CRM operations.

Live state retains up to 2,000 sanitized events. Synthetic workspaces are capped at 2,000 events / 1,000 commands before an explicit demo reset. This is bounded event monitoring, not a complete archival conversation system. No logs contain raw vendor frames, source secrets or customer messages. Browser text is rendered using `textContent`; no customer HTML is executed or attachment URL fetched.

The deployment continues to use the established Vercel/Supabase package. New source is in the build allowlist; no private ZIP, report data or secrets are copied. For local development, the existing local server delegates the simulator routes to the same authenticated cloud handler. Browser observation requires the hosted saved Twixor connection; it does not depend on a local PC.

## Checks and remaining integration boundary

Automated checks cover the redacted handoff fixtures, the observed 5 ms pickup discrepancy, consecutive customer messages, 180/300 second timing, deterministic replay, bot/note handling, closure, concurrent claims, command dedupe, encrypted storage, simulator isolation, live mutation rejection, CSRF/Origin/session controls, socket cleanup and failure snapshot preservation. Fixtures are redacted and contain no live credentials.

To replace Twixor's agent inbox fully would require verified send acknowledgements, acceptance/ownership/transfer/close contracts and complete queue/message evidence. Those are unavailable in the supplied WebSocket observations. Until established, agents should continue handling actual chats in Twixor; the Pulse simulator and provisional supervisor monitor remain clearly separated.
