<div align="center">

# CashCycle Agent

**Autonomous SME receivables agent for the UAE — built on PINT AE e-invoicing.**

Create AI Agents Championship · Dubai Chamber of Digital Economy

</div>

---

## The problem

UAE SMEs sit on tens of billions of AED in unpaid receivables. Finance teams
spend their week on three repetitive chores that machines do well: checking
invoices against PINT AE rules, chasing buyers who went quiet, and matching
bank deposits back to invoices. In the same window the UAE is rolling out
mandatory Peppol PINT AE e-invoicing, which adds a hard compliance deadline
to the workload. SMEs need a compliant *and* autonomous solution.

## The solution

CashCycle is an event-driven backend that pairs seven deterministic agents
with a deterministic state machine. Agents propose, a human approves, the
system acts — and every step is PII-masked, audited and idempotent.

| Agent | Responsibility |
|---|---|
| Validator | PINT AE rules + PO / DN / sign-off match. Returns rule findings, mismatches, and `fixable_by: staff` issues. |
| Doc Collector | Turns the validator's staff-fixable gaps into one internal "missing docs" request through the Approval Gate. |
| AP-Navigator | Learns each buyer's AP rhythm; predicts expected payment date and reliability score. |
| Collector | Cadenced chase composition (L0 friendly → L3 formal); risk-aware. |
| Reconciler | Matches bank lines to open invoices by reference / amount / counterparty; auto-applies confident full matches. |
| Escalation | Composes L1–L3 claim-pack drafts (DIFC SCT vs onshore) when invoices age past thresholds. |
| Reporter | Deterministic KPIs, aging, 13-week cash-flow forecast + an LLM narrative, nothing else from the LLM. |

Underpinnings:

- A pure **invoice state machine** owns every transition — no agent writes state.
- An **Approval Gate** is the single egress: every outbound action flows through it, policy decides whether it auto-executes.
- **Events** are persisted and idempotent by key.
- **PII masking** runs on every write that an LLM could ever see.

## Repository layout

```
backend/     FastAPI + SQLAlchemy async + Postgres + arq; 136 tests
frontend/    React + Vite + TypeScript + Tailwind dashboard
docs/        Architecture + agent workflow + pitch + demo scripts
```

## One-command demo

```powershell
# in the backend/ folder with Postgres + Redis up
docker compose up -d postgres redis
python -m app.seed.demo_scenario --reset --walk
```

That wipes the DB, loads the UAE demo tenant (Al Noor Interiors LLC, 15 buyers,
200 invoices), and drives one invoice all the way through: VALIDATION_FAILED →
Doc Collector → re-validate → SENT → chase sweep → approve → PROMISED → PAID.
Then it fires the escalation sweep across the rest of the book.

The frontend dashboard runs beside it on port 5173.

## Docs

- [Architecture](docs/ARCHITECTURE.md) — components, data flow, state machine
- [Agent workflow](docs/AGENT_WORKFLOW.md) — what each agent does and how they chain
- [Technical overview](docs/TECHNICAL_OVERVIEW.md) — stack, invariants, hard rules
- [Business problem](docs/BUSINESS_PROBLEM.md) — why UAE, why now
- [Pitch deck outline](docs/PITCH_DECK.md)
- [60-second screencast script](docs/SCREENCAST_60S.md)
- [5-minute live demo script](docs/DEMO_5MIN.md)
- [Limitations](docs/LIMITATIONS.md) — honest list

## Championship deliverables

- One-command reproducible demo (seed + walk)
- 136 passing tests · Ruff clean · Frontend: typecheck + lint + build clean
- End-to-end integration tests against real Postgres
- Architecture + agent workflow diagrams
- Pitch outline + screencast + live demo scripts
