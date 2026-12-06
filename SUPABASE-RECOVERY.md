# Pulse database recovery · 17 October 2026

Neon's monthly network-transfer allowance was exhausted and caused the hosted HTTP 503 failures. Production is now restored on Supabase Free in US East (`iad1`), resource `artc-pulse-supabase`, connected to the existing `artc-pulse` Vercel project. Keep the original Neon database: its newer online changes must be reconciled later.

The user approved Supabase Free, accepted its terms, and approved restoring the local recovery copy with Fair Play paused. Provisioning and recovery completed on 17 October 2026. Do not provision again or replay the recovery import.

Production health returned `ok: true`, `mode: cloud-manual`. The user confirmed restored supervisor sign-in works. All nine private tables have RLS enabled and deny direct `anon` and `authenticated` reads. No vendor credentials or CRM writes were included in recovery.

The completed provisioning command, recorded for reference only:

```text
integration add supabase --name artc-pulse-supabase --plan free -m region=iad1 --prefix SUPABASE_ --environment production --environment preview --no-env-pull --no-claim
```

Inspect environment-variable names without displaying values. The server accepts `PULSE_DATABASE_URL`, then `SUPABASE_POSTGRES_URL`, then the existing Neon `DATABASE_URL`/`POSTGRES_URL`. Use Supabase's IPv4-compatible pooled Postgres connection, verified TLS and disabled automatic prepared statements. Do not expose database URLs or service-role keys in browser code. Pulse's Supabase tables have RLS enabled and access revoked from `anon` and `authenticated`; only the server Postgres role accesses them.

Future code updates use `scripts/build_vercel.py` and deploy the allowlisted source to the same production alias. Do not run `scripts/recover_supabase.py` again: recovery is closed after cloud activation and cannot overwrite online decisions. The one-time local recovery key is removed after use; the unchanged server data-encryption key must be preserved.

The completed restore contains 111 allowlisted artifacts, reports through 15 October, a career ledger, September/October schedules and eight local accounts (one supervisor, seven agents). Hosted-only password changes, accounts, decisions or Fair Play writes may be absent. Missing accounts must be recreated by a supervisor. The user has since reconnected BrightPattern, Twixor and GreytHR; their successful cloud login actions are recorded. Zoho's app was saved, but its final CRM consent must be completed before reporting access is available.

Recovery records a visible notice and blocks new distributions and re-enabling Fair Play until the complete original allocation protection history is reconciled. Do not remove that block just to make the Distribute button available. Preserve later human handoffs and all verified allocations, including unmoved leads and partial successful writes.

Transfer safeguards now include compressed encrypted artifacts, bounded warm-instance ciphertext caching, metadata-only roster reads, report-date selection, history-free credential/live checks, 30-second derived-view caching and invalidation after successful actions. Supabase remains a limited Free service; these changes reduce avoidable transfers rather than promise unlimited hosting.

Post-cutover verification confirmed production health, matching public assets, restored totals, private table access and disabled Fair Play. Further vendor collection is supervisor-triggered. BrightPattern and Twixor download range files in batches of up to 31 days and partition validated evidence into daily projections. Twixor uses one CLOSED and one MISSED bulk XLSX export with full Dubai midnight boundaries, preserving existing response/rating and missed-pickup definitions. A paginated JSON preview is never accepted as a complete export. Its validated report bundle commits in one fenced database transaction; a failed write rolls back the whole bundle. BrightPattern resumes queued jobs; terminal failed job pointers are discarded on deliberate retry. Connections shows report freshness, separate credential controls, saved per-report progress, pause/continue and partial outcomes. Outbound links to its selected period's call/AUX/login and roster sync; missing attribution is distinguished from zero performance. The confirmed `Gadira Soliman` source spelling maps to Gadera's existing identity and career history.
