# ARTC Pulse: manual cloud operation

Production: https://artc-pulse.vercel.app. Existing project `artc-pulse`, Neon Free PostgreSQL `artc-pulse-db`, region `iad1`. No paid scheduler, automatic cloud collection, AI runtime or ChatGPT API is used.

Manual cloud mode was activated on 14 October 2026. The approved migration copied 97 allowlisted artifacts and verified all 252 protected allocations. Vendor credentials were not transferred, and migration made zero CRM owner writes. The user then connected Zoho, GreytHR, BrightPattern and Twixor through the online secure forms. Direct Zoho OAuth is separate from the ChatGPT connector.

The user-triggered online distribution at 08:53:49 Dubai on 14 October completed with 53 acknowledged and verified owner updates. Its fresh complete cohort contains 255 protected allocations. This is production verification of the direct cloud path, not a test performed by the offline suite. Never replay that request.

## Operation

- Supervisors use online Connections to collect a day or range from BrightPattern, Twixor and GreytHR. Each request is finite and runs on Vercel. BrightPattern vendor report jobs are saved and can be resumed by clicking Collect again. Keep the range page open to advance through dates; no PC worker is involved after activation.
- Fair Play → Distribute now collects a fresh complete roster and Zoho backlog and preserves prior verified allocations. Requests retain their 30-minute expiry and execute once. A pause is stored immediately and checked before subsequent owner updates.
- Direct Zoho V8 OAuth provides live field/user metadata checks, complete keyset pagination, fresh batch checks, and If-Unmodified-Since for each owner-only PUT. Requests omit assignment-rule parameters, use `trigger: []`, and skip cadences. No PUT is retried. Each result is durably acknowledged before another update. Partial/uncertain/interrupted runs block further distribution until an explicit read-only supervisor audit reconciles owners.
- Citroen routes to scheduled Jaffar, primary cover, backup cover, then an available roster fallback. Citroen continuity and moving Suzuki out of the reserved Citroen roles are the two targeted protection exceptions. Unknown brands, sales owners and excluded statuses stay untouched.
- Complete pending/overdue reporting and month-start-through-Dubai-yesterday correlation are attempted after allocation. Failed collection preserves prior snapshots. CRM Phone/Mobile exist only in memory before keyed hashing; automatic owner edits from all run logs are excluded from correlation.
- AUX approvals and supervisor plans persist online. Agents see their own details plus the shared Podium. Operational endpoints require supervisor access. Frappe QA remains a verified adapter pending its direct integration.
- Live operations use finite supervisor-triggered BrightPattern queue and Twixor count snapshots. Click Refresh live now; no background PC WebSocket subscriber is needed. Failure preserves previous values and their timestamps, and snapshots older than 75 seconds show stale status.
- Podium has daily, weekly and monthly cups, plus persistent career levels 1–100. Daily entry needs one verified shift, four logged scheduled hours, five completions and full source coverage. Daily scores use 50% adherence and 50% service; customer/quality cups retain their own sample checks. Current Dubai days stay provisional. End-of-day results show the latest closed day with at least two eligible entrants. Ties share wins; missing evidence cannot create an award.
- Outbound has a separate page and peer group for Arya Mohite (`arya`), Gadera Soliman (`gadira`) and Moustafa Hawaash (`moustafa`), with mappings confirmed by the supervisor. It counts unique attributed external outbound calls, excludes ambiguous attribution, credits only answered work within verified schedules, and never requires chats or Zoho. Outbound period scores use 40% adherence and 60% service, or shared verified quality weights when every entrant meets its audit requirement. No outbound identity can enter the fixed Zoho owner allowlist.
- Accounts → Reporting rosters manages identities, source aliases and reversible archive/restore. Stable identities retain history; replacements receive a new identity and cannot reuse another person's source alias. New reporting qualifiers do not automatically receive CRM owner access. Fresh collection is needed after mapping changes; old qualifier-only projections cannot establish outbound attendance. Unmatched provider names are shown for mapping review.
- Career history is stored durably as one award per person and closed Dubai day. Reconciliation uses saved reports, never CRM writes. The rule is 40 XP per compliant scheduled hour (cap 8 hours) plus 2 XP per completed interaction (cap 100), at most 520 XP/day, with full evidence, four logged hours and five completions required. Each 1,000 XP unlocks the next level, up to level 100. Repeat syncs do not duplicate awards; corrected evidence replaces the original award and can reduce XP. Filters never grant XP. Seventeen career milestones supplement period badges. Initial history can be reconciled through Accounts → Sync career XP in bounded 31-day batches.
- Customer fields are removed from retained report projections. Phone numbers become keyed hashes. On-demand supervisor call-number lookup uses a temporary report deleted on return; numbers are excluded from Podium and report snapshots.

## Direct Zoho setup

1. Sign in at `/connections` with the hosted supervisor account.
2. In the company's Zoho API Console create a Server-based Application named ARTC Pulse. Homepage: `https://artc-pulse.vercel.app`. Authorized redirect URI: `https://artc-pulse.vercel.app/api/zoho/callback`.
3. Enter its Client ID and Client Secret only in the online secure form. Select the matching Zoho data center. Secrets are encrypted with server-only PULSE_DATA_KEY; never paste tokens/passwords into chat or commit them.
4. Click Connect Zoho CRM and personally review consent. Scopes cover Lead read/update, COQL read, field metadata read and user read. Code restricts writes to the seven confirmed qualifiers and owner-only planner output.
5. Check connection and refresh reporting. Distribution stays disabled until direct Zoho and GreytHR connections exist. Tests/migration do not write owners; live allocation requires the supervisor's explicit Distribute now action.

Vendor sessions can expire or require MFA/CAPTCHA. Complete those challenges on the website; no hosting platform guarantees permanent vendor sign-in.

## State and migration

PostgreSQL holds users, hashed passwords/sessions, projections, encrypted artifacts and encrypted vendor credentials. Disposable workspaces hydrate existing calculations. Fenced database leases serialize mutations. Claims and acknowledgements checkpoint immediately; temporary files are never the only allocation state.

`scripts/migrate_cloud.py` uses the existing paired HTTPS connection for a one-time migration. It uploads allowlisted sanitized reports, supervisor decisions and prior Fair Play logs, verifying the protected allocation count before activation. Saved native vendor sign-ins may be transferred only after explicit user authorization for that sensitive transfer. No credentials are printed or included in packages.

Activation revoked local bridge keys and selected cloud manual mode. The local marker prevents legacy heartbeat allocation. Online connection setup is complete and the Codex automation is PAUSED. It is not the executor for hosted actions; no chat wakeup is required. If migration fails in a future host move, inspect the outcome before retrying; do not remove the hold or replay claims blindly.

## Publish local changes

Edit this workspace, then run:

```powershell
./outputs/agent-performance/scripts/deploy.ps1
./outputs/agent-performance/scripts/deploy.ps1 -Production
```

The first creates a preview; the second publishes to the same project/domain. The CLI/project link are configured. Editing a file alone does not publish it. Accounts, approvals, allocation logs and reports remain in PostgreSQL across deployments. No Git push deployment is configured.

The builder creates deploy-source and outputs/artc-pulse-vercel.zip from an explicit source allowlist. Private data, Windows sessions, database exports, dependency caches and environment values are excluded. Public TLS certificates and the exact ARTC logo are included.

## Platform limits

No plan upgrade, payment or chargeable add-on has been enabled. Manual mode avoids intraday cron requirements. Vercel Hobby is intended for personal, non-commercial use; business deployment eligibility still needs checking or a host that permits the intended use. Manual mode does not change those terms. Free Neon storage/compute limits apply.

331 offline tests passed for the current source, covering encryption/durability, fenced mutations, duplicate actions, OAuth binding, owner-only/workflow guards, private projections, acknowledgements, pause behavior, role isolation, first-login password setup, daily/cup settlement, concurrent roster isolation, dynamic account choices, career award correction/idempotency, recurring review corrections, private quest evidence and finite live snapshots. CRM writes from tests/migration: zero. Direct Zoho owner updates and fresh GreytHR collection were verified online. The 14 October 22:35 Dubai run completed with 66 acknowledged and verified owner changes: Jaffar held 15 Citroen and zero Suzuki; available Suzuki workloads were 52, 51, 51 and 52. Live queue and fresh voice/chat report collection still need their own online read-only checks. The prepared unpaid alternative is documented in RENDER-FREE.md; Render has not been deployed or connected.

The new roster/career UI was browser-tested against 108 projected artifacts in a disposable local cloud database: add/archive updated the account selector; syncing the same closed day updated ten ledger entries once, then zero on repeat; the daily shortcut selected the latest eligible day; all 100 level cells rendered; a 390px viewport had no horizontal overflow. These test ledger writes did not alter hosted career history. After deployment, collect fresh all-roster GreytHR/BrightPattern evidence, then use the online history sync to initialize career XP from available closed days.

Temporary accounts open the password-change form immediately after sign-in. Changing only the login URL hash does not reload the controller; the controller switches the form directly and also handles password-link hash changes. Both agent and supervisor first-login flows were checked in an isolated browser using synthetic accounts. Existing online accounts and passwords are preserved by deployment.

The Podium uses vector trophy/medal icons, a 100-level career journey, personal next-win quests, inline badge rules and filtered daily/weekly/monthly/career collections. Quests distinguish a measured target from entry eligibility and closed-period settlement; missing quality data stays pending. Earned-badge reveals use a finite confetti animation. The local motion toggle and system reduced-motion preference disable animations. Agent quest measurements, career completion counts and eligibility reasons are excluded from other agents' shared profiles.

References: [Python functions](https://vercel.com/docs/functions/runtimes/python), [function limits](https://vercel.com/docs/functions/limitations), [Hobby plan](https://vercel.com/docs/plans/hobby), [Zoho OAuth](https://www.zoho.com/crm/developer/docs/api/v8/auth-request.html), [Zoho update controls](https://www.zoho.com/crm/developer/docs/api/v8/update-records.html).


## Citroen-only role rule (14 October 2026)

The supervisor explicitly reserved Jaffar for Citroen only. When he is unavailable, the active primary, backup or available-roster fallback cover is also Citroen-only. Inactive backups remain Suzuki-eligible when available. Suzuki and empty-Brand leads go to the other available qualifiers. Existing eligible Suzuki leads owned by Jaffar or the active cover move under this new targeted specialization exception, including prior protected allocations. Other protections and human handoffs stay fixed, apart from Citroen continuity. Unknown brands, excluded statuses and sales owners stay untouched. If no Suzuki recipient is available, stop the plan before any owner writes. A changed role policy invalidates an older prepared plan.
