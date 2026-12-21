# Technical overview

## Stack

**Backend**
- Python 3.13 · FastAPI (async) · SQLAlchemy 2.x async + psycopg · Pydantic v2
- PostgreSQL 16 · Redis + arq workers · Alembic migrations
- Testing: pytest + pytest-asyncio; real-PG integration tests gated by `@pytest.mark.integration`
- Lint: Ruff (`E,F,I,N,UP,B,C4,SIM,RUF`; line-length 90; selective RUF ignores for intentional Arabic)

**Frontend**
- Vite + React 18 + TypeScript (strict) + Tailwind
- React Router v6; `fetch`-based API client; no state-management library
- Lint: ESLint + typescript-eslint; `npm run build` = `tsc && vite build`

**Data model (14 tables)**

```
tenants ─┬─ users
         ├─ buyers ── invoices ──┬─ supporting_docs
         │                       ├─ messages, promises
         │                       └─ actions, events, audit_events
         ├─ bank_statements ── bank_lines ── matches
         └─ kpi_snapshots
```

All state lives here. The state machine owns the transitions.

## Key invariants (hard rules)

1. **Only the state machine writes `invoices.state`.** Agents never do; they
   publish events, the FSM decides, the orchestrator persists.
2. **Only the Approval Gate performs side effects.** Agents return
   `ActionProposal`; the gate calls registered executors.
3. **Events are append-only** and deduped by `(tenant_id, idempotency_key)`.
4. **PII is masked before any LLM call.** Audit stores raw body; outbound
   logs and LLM prompts only see masked bodies.
5. **LLM = narrative only.** Every reported number comes from deterministic
   Python. The LLM is never asked to compute.
6. **Policies are data.** Chase thresholds, escalation days, auto-send levels
   live in `tenants.policy` JSONB.
7. **Tenants scope every query.** The `get_tenant_id` dependency is applied
   on every router (7/7); unknown tenant → 404.

## Phase summary

| Phase | What shipped |
|---|---|
| 0–1 | Scaffold, core services (clock, PII, schemas, policy, state machine, events, audit, approval), base agent, PINT AE rules, Validator agent, ASP gateway, seed generator |
| 2 | Six agents (Validator, AP-Navigator, Collector, Reconciler, Escalation, Reporter, Doc Collector), orchestrator wiring, workers, actions+demo API, every agent's integration tests |
| 3 | End-to-end integration audit (full lifecycle E2E, failure scenarios, idempotency, dedup, ambiguous match) |
| 4A | `POST /api/invoices`, `POST /api/messages/inbound`, VALIDATOR_RERUN_AGAINST_DISPUTE handler, dropped dead TIMER_SCHEDULE_CHASE, chase dedup, `GET /api/events`, consistent `X-Tenant-ID` on all 7 routers |
| 4B | React dashboard: Overview, Invoices, Create, Detail, Approvals, Bank, Reports, Events, Demo |
| 5 | One-command demo scenario, championship docs, final verification |

## Test matrix

```
backend/tests/
  test_state_machine.py              FSM unit tests
  test_policy.py                     Approval policy
  test_pii.py                        PII masker
  test_validator_agent.py            Validator unit
  test_pint_ae_rules.py              PINT rules unit
  test_matcher.py                    PO/DN matcher
  test_asp_gateway.py                Simulated ASP
  test_ap_navigator.py               AP-Navigator unit
  test_collector.py                  Collector unit
  test_reconciler_matcher.py         Reconciler matcher
  test_escalation_agent.py           Escalation + claim pack
  test_reporter_metrics.py           Reporter metrics unit
  test_doc_collector_agent.py        Doc Collector unit
  test_orchestrator.py               Orchestrator wiring
  test_models.py                     Model wiring
  test_migration.py                  Alembic (needs alembic.ini)
  test_smoke.py                      Worker smoke (needs arq)
  test_integration_validation.py     Real-PG: clean + PINT defect + PO mismatch
  test_chase_integration.py          Real-PG: chase cadence + dedup
  test_reconcile_integration.py      Real-PG: full / partial / unmatched / review
  test_escalation_integration.py     Real-PG: overdue sweep + claim pack
  test_reporter_integration.py       Real-PG: KPIs + snapshot
  test_doc_collector_integration.py  Real-PG: VALIDATION_FAILED → DOCS → SENT
  test_end_to_end_integration.py     Real-PG: full lifecycle + failure matrix
  test_phase4a_api_integration.py    Real-PG: all new endpoints + verifications

Total: 136 passing tests. Ruff: clean.
```

## Config knobs

`app/core/policy_defaults.py` holds the per-tenant defaults:
- `auto_send_internal_requests`: True (doc collection auto-sends internal asks)
- `auto_send_chase_levels`: `[]` (MVP: every chase waits for a human)
- `escalation`: `{l1_days_overdue: 7, l2_days_overdue: 21, l3_days_overdue: 45}`
- `max_messages_per_buyer_per_week`: 2
- `quiet_hours`: 18:00–08:00 Asia/Dubai
- `working_days`: Mon–Fri
- `language_fallback`: en
