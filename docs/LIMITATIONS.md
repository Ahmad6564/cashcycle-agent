# Honest limitations

A short list of what the MVP does not do, so judges, future operators and I
can plan around them.

## Security and tenancy

- **Tenant resolution is a header hook, not real auth.** `X-Tenant-ID`
  routes requests to a tenant; every router uses it, but the header is
  unsigned. Production replaces the body of `app/api/_tenant.py`'s
  `get_tenant_id` with a JWT (or session) dependency. No router or agent
  needs to change.
- **No per-user authorization.** Everyone who can reach the API is treated
  as the tenant's approver. Production adds role checks around
  `/api/actions/{id}/approve` and `/api/invoices/{id}/documents`.
- **No audit of login/logout.** There isn't a login flow yet.

## Scheduling

- **No cron/arq daemon in the demo.** `TIMER_CHASE_DUE`,
  `TIMER_PROMISE_CHECK` and `TIMER_OVERDUE_CHECK` are published by the
  sweep endpoints the UI triggers. Production wraps the two sweep
  functions in an hourly/arq job per tenant.
- **Virtual clock is per-process.** `clock.advance(tenant_id, days)` is
  a demo aid; production uses real wall-clock time.

## Integrations

- **Simulated ASP gateway.** `app/adapters/asp_gateway.py` returns a
  success/reject decision based on PINT XML completeness. Production
  connects to the actual Peppol access point.
- **SMTP adapter not wired to a relay in the demo.** Chase messages are
  recorded in `messages` with masked body but not transmitted; the
  executor path returns `delivered: true` optimistically.
- **Bank ingestion is CSV only.** No MT940, no bank API callback.

## Data and ML

- **Buyer reliability is rule-based.** AP-Navigator derives it from stated
  terms and recent payment timing; there is no ML model.
- **PII masker is regex-based.** It covers UAE phone, email, TRN patterns
  and common name heuristics; it is not an ML-backed PII model.
- **No learning loop for cadences.** Collector cadence levels come from
  a static profile; operator edits aren't fed back yet.

## Testing

- **`test_migration` and `test_smoke` depend on alembic.ini / arq.** They
  pass in the Docker image; they skip in a bare pytest run without those
  pieces installed.
- **No frontend unit tests.** Phase 4B shipped `typecheck` + `lint` +
  `build` as the verification layer. Playwright or Vitest is the next
  layer up.

## What *is* real (so the list stays honest)

- Event bus with idempotency and real-Postgres integration tests.
- State machine enumerated as data, hitting every transition in tests.
- Approval Gate as the single egress — verified by failure-mode tests.
- PII masker applied on every write that a later LLM step could touch.
- Validator produces real PINT AE XML and real rule findings.
- Reconciler's full/partial/overpay/retention classification against a
  real Postgres schema.
- Reporter's KPIs, aging, 13-week forecast — all deterministic Python.
- Dashboard builds cleanly, no runtime warnings, every page wired to a
  real endpoint, loading/error/empty states handled by a shared Fetcher.
