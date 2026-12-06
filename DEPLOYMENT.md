# ARTC Pulse on Vercel

**Current implementation:** see [CLOUD-MANUAL.md](CLOUD-MANUAL.md). The manual cloud code is deployed; data migration and direct Zoho OAuth must finish before standalone operation is active. The worker instructions below describe the earlier deployment and are retained as migration history.

Current production: https://artc-pulse.vercel.app. Project `artc-pulse`, Neon Free database `artc-pulse-db`, region `iad1`. The first supervisor and worker pairing are complete. Global CLI 63.1.2 and OAuth MCP are configured for this Windows user. The steps below also document rebuilding elsewhere.

The package serves a real authenticated Python application. It uses PostgreSQL for accounts, sessions, report snapshots and queued actions. No CSV/XLSX exports, CRM contacts, passwords or Windows sessions are in the deployment ZIP. Agent APIs return their own detailed metrics and a limited shared Podium; operational APIs enforce supervisor access.

## First deployment

1. Sign in to your Vercel account. Create a project named **artc-pulse** using the generated `deploy-source` folder (Framework: Other). The included `api/index.py` Python function and rewrite handle all requests.
2. In the Vercel project's Storage tab connect a PostgreSQL database, such as Neon. Set `DATABASE_URL` to its pooled SSL connection string. Do not use SQLite for production.
3. For a fresh project, in Environment Variables add `PULSE_SETUP_KEY` and `PULSE_DATA_KEY`, each a separate random secret of at least 32 characters. Keep them out of source control and chat. Set `PULSE_PUBLIC_ORIGIN` to the exact HTTPS website address, without a trailing slash. These values are server-only.
4. Redeploy. On the configured local worker, Hosting → Choose your supervisor login creates the account and pairs the worker without exposing the bootstrap key. Advanced initial setup is also available at `/setup` with the private setup key. Setup closes once the first account exists. Remove `PULSE_SETUP_KEY` afterwards and redeploy. Account passwords use PBKDF2; sessions are revocable and expire in eight hours.
5. Open Accounts to create agent usernames and temporary passwords. Bind each account to its qualifier from the roster. Agents change their password before accessing reports. No account is pre-created and there is no default password.
6. On the website's Hosting page generate a one-time worker pairing key. Open local Pulse at `http://127.0.0.1:8766/hosting` and paste the HTTPS address and pairing key. The key is encrypted with Windows DPAPI. Pairing again revokes the old key.
7. Keep the local Pulse process, this computer, and the existing Codex Fair Play automation running. The worker polls outbound HTTPS, publishes aggregates and executes queued actions. No inbound port forwarding is needed. Verify Hosting shows Online, then review the first synced Podium and a harmless settings change before enabling team access.

## Publish changes from this workspace

`scripts/build_vercel.py` creates `deploy-source` and `../artc-pulse-vercel.zip` from an explicit source allowlist. It preserves the generated folder's `.vercel` project link, so the same project receives later updates. Local changes are published when the deployment script runs; editing a file alone does not update production.

This computer already has a user-wide CLI. To install on another computer with Node/npm:

```powershell
npm install --global vercel
./scripts/deploy.ps1 -Login
./scripts/deploy.ps1
./scripts/deploy.ps1 -Production
```

The first deploy may ask you to select a Vercel team and link/create the project. Preview first; Production publishes to the linked project. You can also connect this sanitized source to your own Git repository in Vercel for deployments on push. No repository or automatic push is configured by this package.

## Automation behavior

Vercel functions are stateless requests, so the Windows collector and connected Zoho execution stay on the local worker. The existing intraday Fair Play settings remain authoritative: default 08:00 / 12:00 / 16:00 Dubai, prior verified allocations protected, Citroen cover exception, fresh complete roster/backlog, owner-only writes, acknowledgement and audit guards.

An authenticated supervisor's hosted Distribute now is stored durably, claimed once and mapped to the same local request identifier. It preserves the original date and 30-minute expiry. Closing a tab does not cancel it. A claimed action is never replayed automatically; a lost acknowledgement needs review in local Pulse. Settings and approvals become effective after the local worker acknowledges them. Pausing from an offline website cannot take effect until the worker reconnects; inspect the pending state before relying on it.

Reports remain at their prior timestamp on failures. Missing snapshots show a waiting message, not zeros. Calls/quality data do not become fabricated metrics. Frappe QA remains a verified import adapter until its connection is added. Vendor MFA/CAPTCHA is completed locally. Call numbers are looked up only for supervisors, excluded from report snapshots, encrypted in transient queue results and expire in two minutes; raw customer details never enter the Podium. Existing local native source reports remain private.

## Validation limits

Offline tests cover role isolation, password/session revocation, queue idempotency/expiry, atomic batch decisions and Fair Play request mapping. Production account, PostgreSQL connection and worker pairing have been completed in this workspace. No live Zoho write is performed by packaging or tests. Complete a hosted end-to-end check after those services are configured; the source package alone does not establish a working live integration.

Official platform references: [Python functions](https://vercel.com/docs/functions/runtimes/python), [durable PostgreSQL storage](https://vercel.com/docs/postgres), [CLI deployment](https://vercel.com/docs/cli/deploy).
