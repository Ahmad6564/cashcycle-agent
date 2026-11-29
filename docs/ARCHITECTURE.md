# Architecture

> Phase 0 records the decisions the scaffold locks in. Component detail is
> filled in as each phase lands; the blueprint remains the specification.

## Shape

Six containers, one command (`make up`):

| Service | Image | Role |
|---|---|---|
| `postgres` | postgres:16-alpine | System of record |
| `redis` | redis:7-alpine | Event bus and arq timers |
| `mailpit` | axllent/mailpit | SMTP sink; stands in for real email in dev |
| `migrate` | backend image | One-shot `alembic upgrade head`, then exits |
| `api` | backend image | FastAPI: REST + SSE |
| `worker` | backend image | arq: timers and event handlers |
| `web` | node:20-alpine | Next.js 14 dashboard and approvals inbox |

`api` and `worker` share one image and one codebase; they differ only in the
command they run. `migrate` gates both via
`depends_on: service_completed_successfully`, so a fresh clone never races the
schema.

## Decisions taken in Phase 0

**The state machine, not the LLM, owns the lifecycle.** `invoices.state` is a
plain string column written only by `core/state_machine.py`. Agents return
proposals; the transition table decides what is legal.

**Enums are strings, not PostgreSQL enum types.** Vocabulary changes (a new
chase level, a new dispute reason) then ship as data rather than as a
migration, which matches hard rule 6 ("rules are data, not code"). The cost is
that the database will not reject an unknown value — the state machine and the
Pydantic schemas do that instead.

**`bank_statements` exists even though section 3.1 does not list it.**
`bank_lines.statement_id` implies a parent; the table records the uploaded
file, its period and the column map used to parse it, which the reconciler
needs for audit and re-parsing.

**`events.idempotency_key` is unique per tenant.** Hard rule 7 requires
handlers to be safe to re-run; a unique key makes re-delivery a cheap no-op
rather than a correctness argument.

**`audit_events` has no `updated_at`.** It is append-only by design (checklist
item in section 15), and no update or delete endpoint will be written for it.

**Money is `NUMERIC(18,2)` everywhere**, asserted by a test, so no float ever
touches an invoice total.

**Health is split.** `/health` is dependency-free, so a container healthcheck
never fails because Postgres is slow to start. `/health/ready` actually probes
Postgres and Redis and reports `degraded` rather than raising — poll it before
running a demo.

## Tenant isolation

Every table except `tenants` carries `tenant_id` with a foreign key and an
index; `tests/test_models.py` fails the build if a new model forgets either.
Query-level enforcement arrives with the repository layer in Phase 1.

## What Phase 0 does not include

No state machine, agents, PII masking, approval gate, rules or seed data yet —
those are Phases 1-4. The `app/agents/*`, `app/adapters/` and `app/rules/`
packages exist as empty packages so later phases add files rather than
restructure.
