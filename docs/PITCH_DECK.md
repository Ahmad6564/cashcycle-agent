# Pitch deck outline (10 slides, 5 minutes)

---

### Slide 1 · Title

> **CashCycle Agent**
> Autonomous SME receivables for the UAE, on PINT AE.
> Ahmad Khalid · Create AI Agents Championship

---

### Slide 2 · The pain, in one line

> UAE SMEs sit on tens of billions of AED in unpaid receivables while rolling
> out mandatory Peppol PINT AE e-invoicing. Finance teams spend three days a
> week on validation, chasing and reconciliation. All three are repetitive
> enough for agents to handle, but important enough that a human must stay
> in the loop.

---

### Slide 3 · The idea in one sentence

> Seven agents + one deterministic state machine + one Approval Gate = a
> finance team that moves 3x faster on receivables without losing control.

---

### Slide 4 · How the loop closes (diagram)

Use the agent workflow diagram from `docs/AGENT_WORKFLOW.md` — show the
full cycle on one slide: DRAFT → Validator → Doc Collector → SENT →
Collector → Promise/Dispute → Reconciler → PAID, with Escalation branching off.

---

### Slide 5 · The hard rules we wouldn't bend

- Only the state machine writes state.
- Only the Approval Gate performs side effects.
- LLM = narrative only; every number is deterministic.
- Events append-only, idempotent, PII-masked.
- Every chase waits for a human by default.

These are the reasons an operator can trust the thing.

---

### Slide 6 · What we built (metrics that are real)

- 136 tests passing · Ruff clean · full real-Postgres integration suite.
- 7 agents · 14 FSM transitions · 7 API routers · 9 dashboard pages.
- One-command demo: reset DB, seed 15 UAE buyers + 200 invoices, drive one
  invoice through the whole lifecycle in under 15 seconds.
- UAE-realistic seed: Al Noor Interiors LLC supplier, Marina Towers / Emaar
  / DAMAC / Nakheel / Majid Al Futtaim / Aldar / Jumeirah buyers.

---

### Slide 7 · Live demo (90–120 seconds)

Open the dashboard, pick the demo invoice (INV-2026-xxxx), show:
- Validation failed with missing PO
- Supply PO → re-validate → SENT
- Advance clock → chase appears in Approvals → approve it
- Record inbound promise → PROMISED
- Upload bank CSV → reconcile → PAID
- Reports page: aging table + 13-week forecast + narrative

---

### Slide 8 · Why UAE now

- PINT AE mandate is live; SMEs need compliance *and* automation at once.
- DIFC Small Claims Tribunal covers invoices up to AED 500k — our escalation
  agent drafts the right pack for the right forum automatically.
- Arabic + English PII masking, right-to-left aware (the mask operates on
  strings, not on language assumptions).

---

### Slide 9 · Honest limits

- Multi-tenant auth is a header hook; a real JWT dependency replaces it in
  a single place without touching routers (and without a migration).
- No scheduler daemon; sweeps run through API endpoints the UI drives for
  the demo. Production needs a cron / arq job around the two sweep functions.
- SMTP egress is wired to a real adapter but not connected to a relay in the
  demo — chase messages land in the DB with masked body ready to send.

---

### Slide 10 · Ask

> Judge us on the finish, not the bells.
> Everything you see is reproducible from a fresh database in one command.
> If PINT AE is mandatory and receivables are the SME working-capital
> bottleneck, this is how the compliance tool becomes the automation tool.

> *End with the GitHub link, the deploy link if live, and contact.*
