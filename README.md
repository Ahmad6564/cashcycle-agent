# CashCycle Agent

An autonomous receivables agent for UAE SMEs, built on top of mandatory
e-invoicing (Peppol PINT AE). It owns the last mile of B2B collections:
pre-send validation, document collection, buyer-AP navigation, adaptive
bilingual chasing, bank reconciliation, escalation drafting and reporting.

**A human approves every external action.** Agents never mutate invoice state
directly — they return structured proposals that a deterministic state machine
validates and applies.

> Status: **Phase 0 (scaffold) complete.** See
> [CASHCYCLE_MVP_BLUEPRINT.md](CASHCYCLE_MVP_BLUEPRINT.md) for the full build
> specification and the phase plan.

---

## Why

- Roughly two in five UAE B2B invoices are paid late (Atradius Payment
  Practices Barometer UAE 2026), and much of that delay is administrative —
  missing documents, rejections, stalled approvals — not buyer insolvency.
- The UAE has ~1.33m SMEs (Ministry of Economy and Tourism, Jan 2026).
- Mandatory e-invoicing Phase 2 (businesses under AED 50m revenue) requires an
  Accredited Service Provider by 31 March 2027 and go-live on 1 July 2027.
  E-invoices make receivables machine-readable — but nobody owns what happens
  *after* the invoice is sent.

## Quick start

```bash
cp .env.example .env     # then add ANTHROPIC_API_KEY
make up                  # api, worker, web, postgres, redis, mailpit
make test
```

On Windows without GNU make, use the PowerShell shim:

```powershell
.\make.ps1 up
.\make.ps1 test
```

| Service | URL |
|---|---|
| API health | http://localhost:8000/health |
| API docs | http://localhost:8000/docs |
| Web | http://localhost:3000 |
| Mailpit (email sink) | http://localhost:8025 |

`make up` runs Alembic migrations in a one-shot `migrate` service before the
API and worker start, so a fresh clone needs no manual migration step.

### Running the tests without Docker

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

The Phase 0 suite needs no database, no Redis and no API key: it checks that
the app boots, that health answers, that the models cover every table in the
blueprint, and that the initial migration and the models agree.

## Layout

```
backend/    FastAPI app, agents, adapters, rules, worker, Alembic migrations
frontend/   Next.js 14 (App Router) dashboard and approvals inbox
docs/       Architecture, demo script, KPI definitions
data/       Per-tenant attachments at runtime (git-ignored)
```

## Architecture

```mermaid
flowchart LR
  UI[Next.js UI<br/>Dashboard · Approvals] -->|REST/SSE| API[FastAPI]
  API --> FSM[Invoice State Machine]
  FSM --> BUS[(Redis events/timers)]
  BUS --> W[Worker]
  W --> V[Validator] & DC[Doc Collector] & AP[AP-Navigator] & C[Collector] & R[Reconciler] & E[Escalation] & RP[Reporter]
  V & DC & AP & C & R & E & RP --> GATE[Approval Gate]
  GATE --> AD[Adapters: Email · WhatsApp · ASP sim · Bank]
  V --> SCH[PINT AE Schematron]
  subgraph Safety
    PII[PII Masker] --> LLM[LLM Client]
    LLM --> AUD[(Audit Log)]
  end
  V & DC & AP & C & R & E & RP --> PII
  API --> DB[(PostgreSQL)]
```

## Safety design

| Rule | Where it lives |
|---|---|
| The state machine owns the lifecycle; the LLM only proposes | `backend/app/core/state_machine.py` (Phase 1) |
| Every external side-effect passes the Approval Gate | `backend/app/core/approval.py` (Phase 1) |
| PII is masked before every LLM call | `backend/app/core/pii.py` (Phase 1) |
| Every LLM call is logged with masked input and cost | `audit_events` table |
| LLM output is structured and schema-validated | `backend/app/agents/base.py` (Phase 1) |
| Rules are data, not code | `backend/app/rules/`, `tenants.policy` |
| Event handlers are idempotent | `events.idempotency_key` |
| Escalation produces watermarked drafts; no auto-filing path exists | `backend/app/agents/escalation/` (Phase 4) |

## Limitations (deliberate, for the MVP)

- Peppol transmission is **simulated** by a stub ASP gateway; no live ASP.
- Bank data is ingested from CSV/PDF statements; there is no bank API.
- All data is **synthetic** (one seeded tenant, "Al Noor Interiors LLC").
- Single tenant, simple JWT auth; no SaaS billing or onboarding.
- Escalation output is a draft pack for a human to review — never filed.

## Configuration

Every setting is an environment variable; see [.env.example](.env.example).
`.env` is git-ignored and never baked into an image. Setting
`LLM_PROVIDER=none` disables LLM calls so the system falls back to templates.

## Attribution

Original code. Third-party content is limited to libraries and the official
PINT AE rule files published by OpenPeppol, which are vendored under
`backend/app/rules/pint_ae/` with their version and source URL recorded from
Phase 1.
