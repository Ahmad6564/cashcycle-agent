# CashCycle Agent — End-to-End MVP Blueprint

> **Purpose of this document:** This is the complete build specification for the CashCycle Agent MVP, an autonomous SME receivables agent for the UAE built on top of mandatory e-invoicing (Peppol PINT AE). It is written so an AI coding agent (Claude Code) can execute it phase by phase with minimal clarification. Read the whole file before writing code. Follow the phases in order. Each phase ends with acceptance criteria; do not start the next phase until they pass.

---

## 0. Context and constraints

### 0.1 What we are building
An AI agent that owns the "last mile" of B2B receivables for UAE SMEs:

1. **Pre-send validation** — checks an invoice against UAE PINT AE rules and against its purchase order (PO) / delivery note (DN) before it is sent, so it is accepted first time.
2. **Document collection** — asks internal staff for anything missing.
3. **Buyer AP navigation** — remembers each buyer's accounts-payable process and predicts when payment will actually land.
4. **Adaptive chasing** — sends polite, escalating, bilingual (English/Arabic) follow-ups timed to each buyer's behaviour; parses replies for promises and disputes.
5. **Reconciliation** — matches bank receipts (full, partial, short, retention) to invoices.
6. **Escalation** — for overdue invoices, proposes options (early-payment discount, invoice financing, small-claims pack) and drafts the paperwork. **A human approves every external action.**
7. **Reporting** — cash forecast, aging, buyer reliability score, KPIs.

### 0.2 Why it exists (for README and pitch copy)
- Roughly two in five UAE B2B invoices are paid late (Atradius Payment Practices Barometer UAE 2026); a large share of delay is administrative (missing docs, rejections, stalled approvals), not buyer insolvency.
- UAE has ~1.33m SMEs (Ministry of Economy and Tourism, Jan 2026).
- Mandatory e-invoicing Phase 2 (businesses < AED 50m revenue): appoint an Accredited Service Provider by 31 March 2027, go live 1 July 2027. E-invoices make receivables machine-readable, but nobody owns what happens after the invoice is sent.

### 0.3 Competition constraints that shape the code
- Must be a genuine agent: plans multi-step, uses tools, acts, learns from results.
- Must protect personal/confidential data and prevent leakage → PII masking before LLM calls, tenant isolation, audit log.
- Must be original code (no forking an existing AR product).
- Finalists must demo a **fully working agent live** → everything must run end-to-end locally with `docker compose up`.

### 0.4 Non-goals for MVP (do NOT build these)
- Live Peppol transmission through a real ASP (simulate with a stub "ASP gateway").
- Real bank API integrations (ingest CSV/PDF statements).
- Multi-tenant SaaS billing/onboarding.
- More than one accounting integration (Zoho Books sandbox is the single optional connector, Phase 7).
- Auto-filing anything with a court or authority. Escalation produces **drafts only**.

### 0.5 Hard design rules
1. **Deterministic state machine owns the lifecycle.** The LLM never changes invoice state directly; it returns structured proposals that the state machine validates and applies.
2. **Every external side-effect goes through the Approval Gate.** Internal (same-tenant) messages may auto-send if the tenant policy allows; anything to a buyer, bank, court, or financier requires an approved `Action`.
3. **Every LLM call is logged** (prompt hash, model, masked input, output, cost) to `audit_events`.
4. **PII is masked before any LLM call** and unmasked only when rendering to the human.
5. **All LLM outputs are structured** (JSON validated with Pydantic). If validation fails, retry once with the error; then fall back to a safe default and flag for human review.
6. **Rules are data, not code.** PINT AE rule versions, chase cadences, escalation thresholds, templates live in config/DB so they can change without redeploy.
7. **Idempotent event processing.** Every event has an id; handlers must be safe to re-run.

---

## 1. Tech stack

| Layer | Choice | Notes |
|---|---|---|
| Language | Python 3.12 | Backend, agents, workers |
| API | FastAPI + Pydantic v2 | REST + SSE for live demo updates |
| Agent orchestration | LangGraph | Graph per sub-agent; state machine is plain Python (not LangGraph) |
| LLM | Anthropic Claude (default `claude-sonnet-4-5` for drafting/parsing; configurable via env) | Abstract behind `LLMClient` so any provider can be swapped |
| Embeddings (optional) | `voyage-3` or OpenAI `text-embedding-3-small` | Only for buyer-email retrieval; can be skipped in MVP |
| DB | PostgreSQL 16 | SQLAlchemy 2.x + Alembic migrations |
| Queue/timers | Redis 7 + `arq` (or Celery) | Chase cadence timers, event bus |
| Validation | Official PINT AE Schematron (XSLT) via `saxonche` (Saxon-HE python) | Fallback: `lxml` + pre-compiled XSLT |
| XML | `lxml` | UBL 2.1 generation |
| PDF parsing | `pdfplumber` | Bank statements |
| Frontend | Next.js 14 (App Router) + TypeScript + Tailwind + shadcn/ui | Approval inbox + dashboard |
| Charts | Recharts | Aging, forecast |
| Auth (MVP) | Single tenant, simple JWT, two roles: `finance_user`, `approver` | |
| Email (sim) | Local SMTP sink (Mailpit) in docker; `EmailAdapter` interface | Real SMTP/IMAP in Phase 7 |
| WhatsApp (sim) | `MessagingAdapter` with a console/DB sink | Real WhatsApp Cloud API in Phase 7 |
| Tests | pytest, pytest-asyncio, factory_boy | ≥ 70% coverage on `core/` |
| Containers | Docker Compose: api, worker, web, postgres, redis, mailpit | One command to run |
| Lint/format | ruff, mypy (strict on `core/`), prettier, eslint | |

---

## 2. Repository layout

```
cashcycle/
├── README.md
├── docker-compose.yml
├── .env.example
├── Makefile                      # make up / make test / make seed / make demo
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── main.py               # FastAPI app factory
│   │   ├── config.py             # pydantic-settings
│   │   ├── api/                  # routers (invoices, buyers, actions, bank, kpi, demo, events)
│   │   ├── core/
│   │   │   ├── models/           # SQLAlchemy models
│   │   │   ├── schemas/          # Pydantic schemas (API + LLM contracts)
│   │   │   ├── state_machine.py  # Invoice lifecycle FSM
│   │   │   ├── events.py         # Event types + bus
│   │   │   ├── approval.py       # Approval Gate
│   │   │   ├── audit.py          # audit_events writer
│   │   │   ├── pii.py            # masking/unmasking
│   │   │   └── policy.py         # tenant policy (auto-send rules, thresholds)
│   │   ├── agents/
│   │   │   ├── base.py           # BaseAgent, LLMClient, structured-output helper
│   │   │   ├── validator/        # PINT AE + PO/DN matching
│   │   │   ├── doc_collector/
│   │   │   ├── ap_navigator/
│   │   │   ├── collector/        # chasing + inbound parsing
│   │   │   ├── reconciler/
│   │   │   ├── escalation/
│   │   │   └── reporter/
│   │   ├── adapters/
│   │   │   ├── email.py          # EmailAdapter (Mailpit / SMTP+IMAP)
│   │   │   ├── messaging.py      # MessagingAdapter (console / WhatsApp)
│   │   │   ├── asp_gateway.py    # Simulated Peppol ASP (accept/reject)
│   │   │   ├── bank.py           # CSV/PDF statement ingestion
│   │   │   └── accounting/zoho.py (Phase 7)
│   │   ├── rules/
│   │   │   ├── pint_ae/          # schematron + samples (downloaded, version-pinned)
│   │   │   ├── chase_cadence.yaml
│   │   │   ├── escalation.yaml
│   │   │   └── templates/        # Jinja2 message + document templates (en, ar)
│   │   ├── workers/
│   │   │   ├── worker.py         # arq worker entry
│   │   │   └── jobs.py           # timers, event handlers
│   │   └── seed/
│   │       ├── generate.py       # synthetic SME generator
│   │       └── scenarios.py      # named demo scenarios
│   └── tests/
├── frontend/
│   ├── package.json
│   ├── app/
│   │   ├── (dashboard)/page.tsx
│   │   ├── invoices/[id]/page.tsx
│   │   ├── approvals/page.tsx
│   │   ├── buyers/[id]/page.tsx
│   │   ├── bank/page.tsx
│   │   └── demo/page.tsx         # scripted demo control panel
│   ├── components/
│   └── lib/api.ts
└── docs/
    ├── ARCHITECTURE.md
    ├── DEMO_SCRIPT.md
    └── KPI_DEFINITIONS.md
```

---

## 3. Domain model

All tables carry `tenant_id`, `created_at`, `updated_at`. UUID primary keys. Amounts in `NUMERIC(18,2)`, currency `AED` default.

### 3.1 Tables

**tenants**
- `id`, `name`, `trn` (VAT TRN, 15 digits), `tin` (corporate-tax reg no, first 10 digits used in e-invoice), `policy` JSONB (see §3.3), `locale_default` (`en`|`ar`)

**users**
- `id`, `tenant_id`, `email`, `name`, `role` (`finance_user`|`approver`), `password_hash`

**buyers**
- `id`, `tenant_id`, `name`, `trn`, `tin`, `contact_email`, `contact_phone`, `preferred_language`, `payment_terms_days` (contractual)
- `ap_profile` JSONB — learned: `{approvers:[{name,email,role}], portal:{name,url,requires_po:bool}, payment_run:{weekday|day_of_month}, avg_days_to_pay, dispute_rate, promise_kept_rate, last_updated_by:'agent'|'user', evidence:[message_ids]}`
- `reliability_score` NUMERIC(5,2) (0–100, computed)

**invoices**
- `id`, `tenant_id`, `buyer_id`, `number` (unique per tenant), `issue_date`, `due_date`, `currency`, `subtotal`, `vat_amount`, `total`, `retention_amount`
- `state` (enum, §4), `state_updated_at`
- `pint_ae_xml` TEXT (generated UBL), `pint_ae_version`
- `validation_result` JSONB (last run)
- `po_number`, `dn_number`
- `asp_status` (`not_sent`|`accepted`|`rejected`), `asp_response` JSONB
- `expected_payment_date` (agent prediction), `promised_date`
- `paid_amount` (sum of matches), `short_amount`
- `escalation_level` INT default 0
- `lines` JSONB — `[{description, qty, unit_price, vat_rate, line_total}]`

**supporting_docs**
- `id`, `invoice_id`, `type` (`po`|`dn`|`signoff`|`contract`|`other`), `number`, `data` JSONB (parsed lines), `file_path`, `source` (`seed`|`upload`|`collected`)

**messages**
- `id`, `tenant_id`, `invoice_id` NULL, `buyer_id` NULL, `direction` (`outbound`|`inbound`|`internal`), `channel` (`email`|`whatsapp`|`portal`), `language`, `subject`, `body`, `body_masked`, `intent` (`promise`|`dispute`|`query`|`paid_claim`|`ack`|`ooo`|`unknown`), `intent_confidence`, `extracted` JSONB (promise date/amount, dispute reason, etc.), `sent_at`, `action_id` NULL, `thread_id`

**promises**
- `id`, `invoice_id`, `buyer_id`, `amount`, `promised_date`, `source_message_id`, `status` (`open`|`kept`|`broken`)

**bank_lines**
- `id`, `tenant_id`, `statement_id`, `txn_date`, `value_date`, `amount`, `currency`, `reference`, `counterparty_raw`, `raw` JSONB, `match_status` (`unmatched`|`matched`|`needs_review`)

**matches**
- `id`, `bank_line_id`, `invoice_id`, `amount_applied`, `confidence` NUMERIC(4,3), `method` (`exact_ref`|`amount_date`|`llm`|`manual`), `match_type` (`full`|`partial`|`short`|`retention`|`overpay`|`duplicate`), `approved_by` NULL

**actions** (the Approval Gate)
- `id`, `tenant_id`, `invoice_id` NULL, `buyer_id` NULL, `type` (`send_chase`|`send_internal_request`|`send_escalation_offer`|`send_financing_referral`|`file_claim_draft`|`apply_match`|`resend_invoice`|`update_ap_profile`)
- `payload` JSONB (fully rendered message/doc + metadata), `rationale` TEXT (agent's reasoning, masked)
- `risk_level` (`low`|`medium`|`high`), `requires_approval` BOOL
- `status` (`proposed`|`approved`|`rejected`|`edited`|`executed`|`failed`), `proposed_by` (`agent:<name>`), `decided_by` user NULL, `decided_at`, `executed_at`, `error`

**events**
- `id`, `tenant_id`, `type`, `payload` JSONB, `occurred_at`, `processed_at`, `handler`, `status`

**audit_events**
- `id`, `tenant_id`, `actor` (`agent:<name>`|`user:<id>`|`system`), `kind` (`llm_call`|`state_transition`|`action_decision`|`action_executed`|`data_access`), `ref_type`, `ref_id`, `details` JSONB (for llm_call: model, prompt_hash, input_masked, output, tokens_in/out, cost_usd, latency_ms), `created_at`

**kpi_snapshots**
- `id`, `tenant_id`, `as_of`, `metrics` JSONB (see §9)

### 3.2 Enum: invoice `state`
```
DRAFT → VALIDATED → SENT → ACKNOWLEDGED → CHASING → PROMISED → PARTIALLY_PAID → PAID
                 ↘ VALIDATION_FAILED ↗ (loops back to DRAFT after fixes)
         SENT → REJECTED_BY_BUYER → DRAFT (after fix) 
         any of {SENT, ACKNOWLEDGED, CHASING, PROMISED, PARTIALLY_PAID} → DISPUTED → (resolved) back to previous
         any overdue state → ESCALATED (L1, L2, L3 via escalation_level) → PAID | WRITTEN_OFF
```

### 3.3 Tenant policy JSON (defaults)
```json
{
  "auto_send_internal_requests": true,
  "auto_send_chase_levels": [],          // e.g. ["L0","L1"] to auto-send gentle reminders; MVP default: none
  "chase_cadence_profile": "default",
  "escalation": {"l1_days_overdue": 7, "l2_days_overdue": 21, "l3_days_overdue": 45},
  "early_payment_discount_pct_max": 2.0,
  "max_messages_per_buyer_per_week": 2,
  "quiet_hours": {"start": "18:00", "end": "08:00", "tz": "Asia/Dubai"},
  "working_days": ["Mon","Tue","Wed","Thu","Fri"],
  "language_fallback": "en"
}
```

---

## 4. State machine (`core/state_machine.py`)

Implement as an explicit transition table. Each transition has: `from_state`, `event`, `guard(ctx) -> bool`, `to_state`, `side_effects(ctx)` (which emit events/jobs, never call LLMs directly).

| From | Event | Guard | To | Side effects |
|---|---|---|---|---|
| DRAFT | `invoice.validate_requested` | — | (run Validator) | emit `validator.run` |
| DRAFT | `validator.passed` | no mismatches | VALIDATED | generate PINT AE XML; schedule `asp.submit` |
| DRAFT | `validator.failed` | — | VALIDATION_FAILED | emit `doc_collector.run` |
| VALIDATION_FAILED | `docs.collected` | — | DRAFT | emit `invoice.validate_requested` |
| VALIDATED | `asp.accepted` | — | SENT | set `expected_payment_date` via AP-Navigator; schedule first chase timer |
| VALIDATED | `asp.rejected` | — | VALIDATION_FAILED | attach ASP reasons; emit `doc_collector.run` |
| SENT | `buyer.ack` | — | ACKNOWLEDGED | — |
| SENT/ACKNOWLEDGED | `timer.chase_due` | not paid, not disputed | CHASING | emit `collector.propose_chase` |
| CHASING | `message.inbound(intent=promise)` | — | PROMISED | create promise; schedule `timer.promise_check` |
| PROMISED | `timer.promise_check` | not paid | CHASING | mark promise broken; reliability update; emit `collector.propose_chase(level+1)` |
| any active | `message.inbound(intent=dispute)` | — | DISPUTED | store reason; emit `validator.rerun_against_dispute`; create internal action |
| DISPUTED | `dispute.resolved` | — | previous state | emit `collector.propose_chase(level=0)` if resend needed |
| any active | `bank.match_applied(full)` | paid ≥ total − tolerance | PAID | close timers; KPI update |
| any active | `bank.match_applied(partial)` | — | PARTIALLY_PAID | reschedule chase for remainder |
| any active | `timer.overdue_check` | days_overdue ≥ l1 | ESCALATED (level 1) | emit `escalation.propose` |
| ESCALATED | `timer.overdue_check` | days_overdue ≥ l2/l3 | ESCALATED (level ++) | emit `escalation.propose` |
| ESCALATED | `bank.match_applied(full)` | — | PAID | — |
| ESCALATED | `user.write_off` | approver only | WRITTEN_OFF | — |

Tolerance for "paid in full": `max(1.00 AED, 0.5% of total)`. Retention: if `retention_amount` > 0 and paid ≥ total − retention, treat as PAID with `retention_outstanding` tracked separately.

Every transition writes an `audit_events` row of kind `state_transition`.

---

## 5. Agents

All agents extend `BaseAgent`:
```python
class BaseAgent:
    name: str
    async def run(self, ctx: AgentContext) -> AgentResult  # returns proposals, never mutates state
```
`AgentResult` = `{proposals: list[Action|StateEventProposal], facts: dict, confidence: float, rationale: str}`.

`BaseAgent.llm_structured(prompt, schema)` masks PII, calls LLM, validates against Pydantic schema, retries once with validation error, logs to audit.

### 5.1 Validator (`agents/validator`)
**Inputs:** invoice, supporting docs, tenant, buyer.
**Steps:**
1. **Build UBL 2.1 XML** for PINT AE from invoice fields (`pint_ae/ubl_builder.py`). Required elements include (verify against pinned spec version): `CustomizationID` (PINT AE identifier), `ProfileID`, invoice ID, issue date, invoice type code, document currency, supplier party (name, TRN, TIN scheme as per spec, address incl. emirate), customer party, payment means/terms, tax total with per-category breakdown (standard 5%, zero-rated, exempt, out of scope, reverse charge), legal monetary totals, invoice lines with item classification and tax category.
2. **Run Schematron** (official PINT AE rules, version pinned in `rules/pint_ae/VERSION`). Collect `{rule_id, severity, message, xpath}`.
3. **Deterministic PO/DN match:** for each invoice line, find PO line by item description similarity (rapidfuzz ≥ 85) and compare qty, unit_price, total. Compare DN quantities delivered. Produce `mismatches: [{type: qty|price|missing_line|extra_line|no_po|no_dn|no_signoff, line_ref, invoice_value, doc_value}]`.
4. **LLM explanation** (structured): given schematron errors + mismatches, produce `issues: [{code, severity, plain_english, plain_arabic, suggested_fix, fixable_by: 'system'|'staff'|'buyer', auto_fix: {field, new_value} | null}]`.
5. Apply `auto_fix` items only if `severity != error` and tenant policy allows (format normalisation like date formats, trailing spaces). Everything else → proposals for Doc Collector.
**Output:** `validation_result`, proposals (`docs.collected` event or `send_internal_request` actions), `validator.passed|failed` event.

**Prompt skeleton (system):** "You are a UAE e-invoicing compliance assistant. Explain each issue in one sentence a bookkeeper understands, in English and Arabic. Never invent rule numbers. Output JSON only matching the schema."

### 5.2 Doc Collector (`agents/doc_collector`)
- Takes `issues` with `fixable_by: staff`.
- Groups by owner (sales rep / ops / finance based on `tenant.policy.owners` map; default: finance_user).
- Drafts one internal message per owner (template + LLM polish), lists exactly what is needed, attaches invoice summary.
- If `auto_send_internal_requests` is true, action auto-executes; else proposed.
- Parses inbound replies with attachments: extracts PO/DN numbers and line data (LLM structured extraction from text/PDF), stores `supporting_docs`, emits `docs.collected`.

### 5.3 AP-Navigator (`agents/ap_navigator`)
- Purpose: maintain `buyers.ap_profile` and predict `expected_payment_date`.
- Inputs: buyer history (messages, promises, matches, past invoices' days-to-pay), contractual terms.
- Deterministic part: `avg_days_to_pay`, `promise_kept_rate`, `dispute_rate`, payment-run inference (cluster historical payment weekdays/day-of-month; if ≥ 60% fall on one weekday or ±1 day-of-month → set payment_run).
- LLM part (only when new inbound email contains process info): extract `{approvers, portal, requirements}` with evidence message ids → proposes `update_ap_profile` action (low risk, auto-applied unless it contradicts a user-set value).
- Prediction: `expected_payment_date = max(due_date, issue_date + avg_days_to_pay)` snapped to next payment run if known.
- Reliability score (0–100): `100 − 0.5*max(0, avg_days_late) − 30*(1−promise_kept_rate) − 20*dispute_rate`, clamped.

### 5.4 Collector (`agents/collector`)
**Outbound chasing**
- Cadence from `rules/chase_cadence.yaml`:
  ```yaml
  default:
    L0: {offset_days_from_due: -3, tone: friendly, channel: email}      # pre-due courtesy
    L1: {offset_days_from_due: 1,  tone: polite,   channel: email}
    L2: {offset_days_from_due: 7,  tone: firm,     channel: email, cc_approver: true}
    L3: {offset_days_from_due: 14, tone: formal,   channel: email+whatsapp}
  ```
- Timing adjusted by AP profile (skip L1 if payment run is within 3 days; send 1 business day before payment run instead), quiet hours, working days, and `max_messages_per_buyer_per_week` (batch multiple invoices for the same buyer into one message).
- Message generation: Jinja2 template per level/language → LLM "personalise and tighten" step with constraints (≤ 120 words, no threats, include invoice table, include promised-date reference if exists). Output both `en` and `ar` when buyer language is `ar` or unknown.
- Produces `send_chase` action with `risk_level = low (L0–L1) | medium (L2) | high (L3)`.

**Inbound parsing**
- Trigger: `message.inbound`.
- LLM structured classification: `{intent, confidence, promise:{date, amount}|null, dispute:{reason_code: qty|price|quality|missing_po|not_received|duplicate|other, free_text}|null, paid_claim:{date, reference}|null, needs_human: bool}`.
- Confidence < 0.7 → `needs_human`, create internal action.
- Emits the corresponding state event.

### 5.5 Reconciler (`agents/reconciler`)
- Ingest: CSV (configurable column map) and PDF (pdfplumber table extraction; fallback LLM extraction of rows to the same schema).
- Matching pipeline per bank line, stop at first confident match:
  1. **exact_ref**: invoice number (or normalised variant) in `reference` → confidence 0.98.
  2. **amount_date**: amount equals open balance of a single invoice for a counterparty-matched buyer within ±5 days of expected date → 0.9. Sum of 2–3 open invoices equals amount → 0.85 (subset-sum, cap combos at 4).
  3. **llm**: give the LLM the bank line + top 10 candidate invoices (masked) → `{invoice_ids, amounts, match_type, confidence}`; accept if ≥ 0.8 else `needs_review`.
- Classify `match_type`: `full`, `partial` (< total), `short` (within 5% under), `retention` (equals total − retention), `overpay`, `duplicate` (same amount+ref already matched).
- `apply_match` action: auto-approved if `confidence ≥ 0.9` and type in {full, retention}; otherwise proposed for review.
- Emits `bank.match_applied`.

### 5.6 Escalation Drafter (`agents/escalation`)
- Trigger: `escalation.propose(level)`.
- Reads `rules/escalation.yaml` for thresholds and allowed options per level.
- Builds a decision brief (LLM, structured):
  ```
  {summary, days_overdue, amount, buyer_reliability, dispute_history,
   options: [
     {type: early_payment_discount, discount_pct, expiry_date, expected_recovery_days, draft_message},
     {type: financing_referral, estimated_advance_pct, draft_internal_note},
     {type: small_claims_pack, forum: 'DIFC_SCT'|'onshore_payment_order', documents_included:[...], draft_cover_letter, draft_statement_of_claim}
   ],
   recommended: type, rationale}
  ```
- Options rendered from Jinja2 templates in `rules/templates/escalation/`; the LLM fills facts and tone, never legal thresholds (those come from yaml).
- All escalation actions are `risk_level = high`, `requires_approval = true`. The claims pack is a ZIP of PDFs generated with `weasyprint` (cover letter, statement, invoice, PO/DN, message timeline) — **drafts, clearly watermarked "DRAFT — review before filing"**.

### 5.7 Reporter (`agents/reporter`)
- Nightly (and on demand) computes `kpi_snapshots` (§9), aging buckets (current, 1–30, 31–60, 61–90, 90+), 13-week cash forecast (sum of open invoices by `expected_payment_date` weighted by reliability), buyer leaderboard.
- Generates a short weekly narrative (LLM, ≤ 150 words) from the numbers only.

---

## 6. Approval Gate (`core/approval.py`)

```
propose(action) -> if not action.requires_approval and policy allows: execute(); else status=proposed
approve(action_id, user) -> requires role 'approver' for risk_level high; executes; audit
edit(action_id, user, new_payload) -> status=edited then approve path
reject(action_id, user, reason) -> status=rejected; feed back to agent (store reason in buyer/invoice notes)
execute(action) -> adapter call; status executed/failed; emit `action.executed`
```
`requires_approval` is computed by `core/policy.py`: internal messages → false if `auto_send_internal_requests`; chase level in `auto_send_chase_levels` → false; everything else → true. Any action touching a buyer with `reliability_score < 40` is bumped to `high`.

---

## 7. PII masking (`core/pii.py`)
- Replace emails, phone numbers, Emirates-ID-like patterns, IBANs, person names (from `users`, `buyers.ap_profile.approvers`, and a spaCy/regex pass) with stable tokens `<<EMAIL_1>>`, `<<PERSON_2>>`, stored in a per-call map.
- Company names and invoice numbers are **not** masked (needed for reasoning).
- Unmask on the way back only when rendering to UI or adapters.
- Unit test: no raw email/phone/IBAN may appear in any `audit_events.details.input_masked`.

---

## 8. Adapters

- **`asp_gateway.py` (simulated ASP):** `submit(xml) -> {status: accepted|rejected, reasons:[...]}`. Re-runs Schematron; additionally rejects if buyer TIN unknown in a seeded "Peppol directory" table. Adds a 1–3 s delay for demo realism. Design the interface so a real ASP SDK can replace it.
- **`email.py`:** `send(to, subject, body_html, attachments)` → Mailpit in dev; `poll_inbox()` → in dev, inbound emails are injected through `POST /api/demo/inbound-email` and via seeded scenario scripts.
- **`messaging.py`:** same shape; dev sink writes to `messages` with channel `whatsapp`.
- **`bank.py`:** `ingest_csv(file, column_map)`, `ingest_pdf(file)`.

---

## 9. KPIs (`docs/KPI_DEFINITIONS.md`)

| KPI | Definition |
|---|---|
| First-time acceptance rate | invoices with `asp_status=accepted` on first submission ÷ invoices submitted |
| Disputes caught pre-send | validation issues of type mismatch resolved before SENT ÷ total mismatches detected |
| DSO | (open receivables ÷ credit sales in period) × days in period; show baseline (seed, pre-agent) vs current |
| Avg days late | mean(`paid_date − due_date`) for paid invoices, clipped at 0 |
| Promise-kept rate | kept ÷ (kept + broken) |
| Auto-match rate | matches with method ≠ manual and confidence ≥ 0.9 ÷ all bank lines |
| Reconciliation time | median hours from `bank_line.created_at` to `match.approved_at` |
| Chasing hours saved | outbound messages executed × 6 min + reconciled lines × 4 min + validation issues auto-explained × 3 min (document the assumptions) |
| Recovery without litigation | overdue amounts paid after escalation L1–L2 ÷ total escalated |

Baseline comes from the seed scenario's "pre-agent" period (first 6 months of synthetic history with no agent actions).

---

## 10. Synthetic data generator (`seed/generate.py`)

Tenant: **"Al Noor Interiors LLC"**, Dubai fit-out contractor, 12 months of history, ~200 invoices, 15 buyers, AED.

Buyer archetypes (assign 5 each):
- **Reliable** — pays at terms ±3 days, no disputes, 1 approver.
- **Slow-but-pays** — 45–90 day effective terms, payment run on a fixed weekday, needs PO on every invoice, occasionally asks for resend.
- **Disputer** — 30% dispute rate (qty/price/missing PO), breaks 40% of promises, 2 approvers + portal.

Planted defects (deterministic via seed):
- 20 invoices with PINT AE errors: missing TIN, wrong tax category code, invalid date format, missing emirate in address, VAT total mismatch, missing line item classification.
- 15 PO/DN mismatches: qty over-billed, price differs, line not on PO, no DN sign-off.
- Payments: 60% full, 15% partial, 10% short (bank charges / withholding), 10% retention (5–10%), 1 duplicate payment, 1 overpayment.
- Promises: 25, with 8 broken.
- Inbound emails: ~120 in EN and ~40 in AR covering ack, promise, dispute, query, OOO, "already paid".
- Bank statement: 12 monthly CSVs + 1 PDF (the same month) for the PDF parser.

Output: direct DB inserts + files under `seed/data/`. Must be reproducible (`--seed 42`). Provide `scenarios.py` with named, replayable flows used by the demo page:
1. `rejected_invoice_fixed` — invoice fails validation → staff supplies PO → passes → ASP accepts.
2. `payment_auto_reconciled` — new bank CSV lands → 3 lines auto-match (full, partial, retention) → 1 needs review.
3. `promise_broken_escalated` — buyer promises → date passes unpaid → L2 chase → L1 escalation brief → approver approves early-payment offer.
4. `dispute_detected` — Arabic email disputes quantity → state DISPUTED → validator finds DN shows lower qty → internal action to issue credit note.

---

## 11. API (FastAPI, prefix `/api`)

```
POST /auth/login
GET  /invoices?state=&buyer_id=&overdue=true        GET /invoices/{id}  (incl. timeline: messages, actions, events)
POST /invoices                                      POST /invoices/{id}/validate
POST /invoices/{id}/submit                          POST /invoices/{id}/docs (upload)
GET  /buyers  GET /buyers/{id}                      PATCH /buyers/{id}/ap-profile
GET  /actions?status=proposed                       POST /actions/{id}/approve | /reject | /edit
POST /bank/statements (upload csv|pdf)              GET /bank/lines?match_status=
POST /matches/{id}/approve
GET  /kpi/current   GET /kpi/history   GET /kpi/aging   GET /kpi/forecast
GET  /audit?ref_type=&ref_id=
GET  /events/stream   (SSE: state transitions, new actions, matches — drives the live demo)
POST /demo/scenario/{name}/run   POST /demo/inbound-email   POST /demo/advance-clock {days}
```
`advance-clock` moves a tenant-scoped virtual clock so timers fire instantly in the demo; all time logic must read `now()` from `core/clock.py`.

---

## 12. Frontend screens

1. **Dashboard** — KPI tiles (DSO, avg days late, first-time acceptance, auto-match rate, hours saved), aging bar chart, 13-week forecast line, buyer reliability table, "What the agent did this week" narrative, live activity feed (SSE).
2. **Approvals inbox** — list of proposed actions grouped by risk; each card shows rendered message/doc (EN/AR toggle), agent rationale, buyer score, one-click Approve / Edit / Reject (reject asks for a reason). Keyboard shortcuts A/E/R.
3. **Invoice detail** — header, state badge + timeline (events, messages, actions, matches), validation issues panel with fixes, supporting docs, "Run validation" / "Submit" buttons.
4. **Buyer detail** — AP profile (editable, shows which fields the agent learned and the evidence), payment behaviour chart, open invoices, message history.
5. **Bank** — upload statement, lines table with match status and confidence, review queue.
6. **Demo control panel** — buttons for the four scenarios, advance clock, reset to seed. (Hidden behind `?demo=1`.)

Design: clean, finance-tool aesthetic; dark/light support; Arabic text rendered RTL inside message previews.

---

## 13. Build phases and acceptance criteria

Work in this order. Commit after each phase with a tag `phase-N`.

### Phase 0 — Scaffold (½ day)
- Docker compose with all services; `make up` brings up API (`/health`), worker, web, Postgres, Redis, Mailpit.
- Alembic initial migration with all tables in §3.
- `.env.example` with `LLM_PROVIDER`, `ANTHROPIC_API_KEY`, `LLM_MODEL`, DB/Redis URLs.
- **Accept:** `make up && make test` passes with a smoke test; migration applies cleanly.

### Phase 1 — Core + Validator (Week 1)
- `core/state_machine.py`, `core/events.py`, `core/audit.py`, `core/pii.py`, `core/approval.py`, `core/clock.py`.
- `agents/base.py` with `LLMClient` (Anthropic) + structured output helper + audit logging.
- Download and pin PINT AE Schematron + samples into `rules/pint_ae/` (record version and source URL in `VERSION`). If network is unavailable, implement the 12 most important rules as a Python fallback and mark `SCHEMATRON_FALLBACK=true`.
- UBL builder, Schematron runner, PO/DN matcher, Validator agent, simulated ASP.
- Seed generator v1 (invoices, buyers, docs; no messages/bank yet).
- **Accept:** official PINT AE sample invoices pass; all 20 planted-defect invoices fail with correct rule ids; all 15 mismatches detected; LLM explanations validate against schema; no raw PII in audit inputs (test).

### Phase 2 — Collector + Doc Collector + AP-Navigator (Week 2, first half)
- Chase cadence engine with timers (arq), batching per buyer, quiet hours, weekly caps.
- Templates EN/AR for L0–L3; LLM personalisation with word limits.
- Inbound parsing + intent classification; promise tracking; dispute state.
- Doc Collector internal requests + reply/attachment extraction.
- AP-Navigator deterministic stats + LLM extraction + prediction + reliability score.
- Seed generator v2 adds messages and promises.
- **Accept:** scenario `promise_broken_escalated` runs up to L2 chase with `advance-clock`; intent classifier ≥ 90% on the seeded labelled emails; batching never exceeds weekly cap (test).

### Phase 3 — Reconciler (Week 2, second half)
- CSV + PDF ingestion, 3-stage matcher, match types, apply_match with auto-approval rules.
- Seed generator v3 adds bank statements.
- **Accept:** on seed data, auto-match rate ≥ 85% with zero false positives at confidence ≥ 0.9 (test asserts against ground truth labels in seed); duplicate and overpay flagged.

### Phase 4 — Escalation + Reporter (Week 3, first half)
- Escalation yaml, decision brief, three option drafts, claims-pack PDF ZIP with watermark.
- KPI computation, aging, forecast, weekly narrative, baseline vs current.
- **Accept:** scenario 3 completes through approver approval of an early-payment offer; KPI endpoint returns all §9 metrics; claims pack ZIP opens and is watermarked.

### Phase 5 — Frontend (Week 3, second half)
- All six screens; SSE live feed; EN/AR toggle; approve/edit/reject flows.
- **Accept:** a non-developer can run all four demo scenarios from the demo panel and see state changes live without refreshing; Lighthouse accessibility ≥ 90.

### Phase 6 — Hardening + Demo assets (Week 4)
- Coverage ≥ 70% on `core/` and `agents/validator`, `agents/reconciler`.
- `docs/DEMO_SCRIPT.md`: exact click path for a 3-minute video.
- `make demo` resets DB, seeds, runs scenarios 1–4 sequentially with pauses, prints KPI before/after.
- README with architecture diagram (Mermaid), setup, env vars, safety design, limitations.
- **Accept:** fresh clone → `make up && make seed && make demo` works on a clean machine in < 10 minutes.

### Phase 7 — Post-submission (for semi-final; optional now)
- Zoho Books sandbox connector (pull invoices/customers, push payment records).
- Real SMTP/IMAP email adapter; WhatsApp Cloud API adapter.
- Sandbox submission through one Accredited Service Provider or the OpenPeppol testbed.
- Pilot tenant onboarding (import CSV of invoices + buyers), multi-tenant guardrails.

---

## 14. LLM prompt conventions

- One system prompt per agent in `agents/<name>/prompts.py`, versioned (`PROMPT_VERSION = "1.0"` logged in audit).
- Always: "Respond with JSON only matching this schema: <schema>". Include 1–2 few-shot examples from seed data.
- Temperature 0 for classification/extraction/reconciliation; 0.4 for message drafting.
- Max tokens: 800 for messages, 2,000 for escalation briefs.
- Never put tenant policy thresholds or legal rules into prompts as facts the model must "know"; pass them as explicit inputs.
- Add a `test_prompts.py` that replays recorded LLM responses (VCR-style fixtures) so the test suite runs without API keys.

---

## 15. Security and data protection checklist
- [ ] Tenant id enforced in every query (SQLAlchemy `with_loader_criteria` or explicit filter + test).
- [ ] PII masked before LLM; masking map never persisted beyond the call.
- [ ] Secrets only via env; `.env` git-ignored.
- [ ] Approver role required for `risk_level=high`.
- [ ] Audit log immutable (no update/delete endpoints).
- [ ] Attachments scanned for size/type; stored under `data/<tenant>/`.
- [ ] Rate limits on outbound messages per buyer/week enforced in code, not just prompts.
- [ ] Escalation documents are drafts with watermark; no auto-filing path exists.

---

## 16. Definition of done for the MVP submission
1. `make up && make seed && make demo` works on a clean machine.
2. All four scenarios run live from the UI.
3. KPI dashboard shows baseline vs with-agent for the synthetic tenant.
4. README explains problem, agent loop, safety design, and limitations honestly (synthetic data; simulated ASP/bank).
5. 3-minute demo video recorded from `DEMO_SCRIPT.md`.
6. Repository is original; third-party code limited to libraries and the official PINT AE rule files (licensed by OpenPeppol), with attribution.

---

## Appendix A — Chase message template (EN, L1)
```
Subject: Invoice {{invoice.number}} — {{total_fmt}} due {{due_date_fmt}}

Dear {{buyer.contact_name or buyer.name}} team,

A quick note that invoice {{invoice.number}} for {{total_fmt}} (PO {{invoice.po_number}}) fell due on {{due_date_fmt}}.
{% if promise %}We noted your expected payment date of {{promise.date_fmt}}; thank you.{% endif %}
Could you confirm it is in your {{ap.payment_run_desc or "next payment run"}}? If anything is missing from our side, let us know and we will send it the same day.

Kind regards,
{{tenant.name}} Accounts
```
Arabic template mirrors this in formal MSA; the LLM may lightly adapt tone but must keep facts identical.

## Appendix B — Escalation yaml (default)
```yaml
levels:
  1: {days_overdue: 7,  options: [early_payment_discount, financing_referral]}
  2: {days_overdue: 21, options: [early_payment_discount, financing_referral, small_claims_pack]}
  3: {days_overdue: 45, options: [small_claims_pack, financing_referral]}
early_payment_discount: {max_pct: 2.0, validity_days: 7}
small_claims:
  forum_rules:
    DIFC_SCT: {max_amount_aed: 500000, note: "subject to opt-in / jurisdiction — confirm with counsel"}
    onshore_payment_order: {note: "undisputed, documented debts — confirm with counsel"}
```

## Appendix C — Mermaid architecture (for README)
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
