# Architecture

## System view

```mermaid
flowchart LR
  subgraph Frontend["React dashboard (Vite + Tailwind)"]
    UI[Overview / Invoices / Approvals / Bank / Reports / Events / Demo]
  end

  subgraph API["FastAPI (async)"]
    Invoices[/api/invoices/]
    Actions[/api/actions/]
    Bank[/api/bank/]
    Messages[/api/messages/]
    Reports[/api/reports/]
    Events[/api/events/]
    Demo[/api/demo/]
  end

  subgraph Core["Core services"]
    Bus[Event Bus]
    FSM[Invoice State Machine]
    Gate[Approval Gate]
    PII[PII Masker]
    Audit[Audit Logger]
    Clock[Virtual Clock]
  end

  subgraph Agents["Agents"]
    V[Validator]
    DC[Doc Collector]
    APN[AP-Navigator]
    COL[Collector]
    REC[Reconciler]
    ESC[Escalation]
    REP[Reporter]
  end

  subgraph Adapters
    ASP[Simulated ASP]
    SMTP[SMTP Email]
    BankCSV[Bank CSV]
    LLM[Anthropic LLM]
  end

  DB[(Postgres)]
  Worker[arq worker]

  UI <--> API
  API --> Core
  Core --> Agents
  Agents --> Adapters
  Core --> DB
  Worker --> Core
  Agents -.narrative only.-> LLM
```

## Invoice state machine (the single authority)

```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> VALIDATED : validator.passed
  DRAFT --> VALIDATION_FAILED : validator.failed
  VALIDATION_FAILED --> DRAFT : docs.collected
  VALIDATED --> SENT : asp.accepted
  VALIDATED --> VALIDATION_FAILED : asp.rejected
  SENT --> ACKNOWLEDGED : buyer.ack
  SENT --> REJECTED_BY_BUYER : buyer.rejected
  SENT --> CHASING : timer.chase_due
  ACKNOWLEDGED --> CHASING : timer.chase_due
  CHASING --> PROMISED : message.inbound (promise)
  PROMISED --> CHASING : timer.promise_check (not paid)
  CHASING --> DISPUTED : message.inbound (dispute)
  DISPUTED --> CHASING : dispute.resolved
  SENT --> PAID : bank.match_applied (full)
  CHASING --> PAID : bank.match_applied (full)
  PROMISED --> PAID : bank.match_applied (full)
  SENT --> PARTIALLY_PAID : bank.match_applied (partial)
  CHASING --> PARTIALLY_PAID : bank.match_applied (partial)
  PARTIALLY_PAID --> PAID : bank.match_applied (full)
  CHASING --> ESCALATED : timer.overdue_check
  ESCALATED --> WRITTEN_OFF : user.write_off
  REJECTED_BY_BUYER --> DRAFT : docs.collected
```

## Request lifecycle: POST /api/invoices + validate

```mermaid
sequenceDiagram
  participant UI
  participant API as /api/invoices
  participant Svc as orchestrator.service
  participant Bus as EventBus
  participant FSM
  participant Val as Validator
  participant ASP
  participant DB as Postgres
  UI->>API: POST invoice payload
  API->>Svc: create_invoice(validate_now)
  Svc->>DB: INSERT invoice + supporting_docs
  Svc->>Bus: publish invoice.validate_requested
  Bus->>FSM: apply(DRAFT, validate_requested) → fx: validator.run
  Bus->>Val: run(ctx)
  Val->>DB: save validation_result + PINT XML
  Val->>Bus: validator.passed | validator.failed
  Bus->>FSM: apply → DRAFT→VALIDATED | VALIDATION_FAILED
  FSM->>Bus: fx: asp.submit | doc_collector.run
  Bus->>ASP: submit_sync  (if passed)
  ASP->>Bus: asp.accepted → SENT  (triggers APNavigator predict)
  API->>UI: InvoiceDetail (final state)
```

## Data flow: approval + egress

Nothing leaves the system except through an `Action` created by an agent and
routed through the Approval Gate.

```mermaid
flowchart LR
  AgentProposal[Agent: ActionProposal] --> Gate{Approval Gate}
  Gate -- policy allows --> Executor
  Gate -- needs human --> Inbox[Approvals inbox]
  Inbox -- approve/reject --> Gate
  Executor --> SMTP
  Executor --> MessagesDB[(messages)]
  Executor --> MatchDB[(matches)]
```

## Hard rules (invariants)

1. **Only the state machine writes `invoices.state`.** Agents never do.
2. **Only the Approval Gate performs side effects.** Agents only propose.
3. **Events are append-only** and deduped by `(tenant_id, idempotency_key)`.
4. **PII masks every body** before it reaches an LLM or an LLM-adjacent log.
5. **LLMs produce narrative only.** Every number is deterministic.
6. **Policies are data**, not code — tenants can change them without a migration.
7. **Tenants scope every query** via `tenant_id`; no router skips it.
