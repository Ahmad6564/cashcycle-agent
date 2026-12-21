# 5-minute live demo script

Target: 5 minutes including setup. Rehearse once at full speed before the
judges; keep the terminal and browser side-by-side.

## Setup (before the clock starts)

```powershell
cd C:\Users\LENOVO\Desktop\UAE agent_project\backend
docker compose up -d postgres redis
python -m app.seed.demo_scenario --reset    # a few seconds
uvicorn app.main:app --reload --port 8000   # in one terminal

cd ..\frontend
npm run dev                                 # in a second terminal
```

Open `http://localhost:5173/overview` in the browser.

## The 5-minute pitch

### Minute 1 — the problem

> "UAE SMEs sit on tens of billions of dirhams in unpaid receivables while
> the Peppol PINT AE e-invoicing mandate is rolling out. The finance team
> spends three days a week on validation, chasing and bank reconciliation.
> All three are repetitive enough for agents, but important enough that a
> human must stay in the loop."

Show the Overview page: KPI tiles populated, buyer list at the bottom. Zoom
in on the overdue total and the DSO.

### Minute 2 — one invoice, from DRAFT to SENT

> "Let's take one invoice through the system."

Click **Invoices**. Filter by **DRAFT**. Pick `INV-2026-1023` (the demo's
chosen invoice; we reset earlier so it's deterministic).

Click **Re-run validation** at the top. Show the invoice landing in
**VALIDATION_FAILED** and the Validation panel listing a `no_po` mismatch.

> "The Validator flagged a missing purchase order. The Doc Collector agent
> picked that up and sent an internal request to the finance team — PII
> masked, through the Approval Gate, auto-sent because tenant policy allows."

Open the Thread section and read the one internal message. Then run the
walk script in the terminal:

```powershell
python -m app.seed.demo_scenario --walk
```

Narrate as the eight steps stream.

### Minute 3 — the Approval Gate at work

> "Every buyer-facing message in this system waits for a human by default.
> Here's that policy in action."

Click **Approvals**. Show one `send_chase` proposal (if the walk completed,
flip the filter to **approved** or **executed**). Click into the payload
with the "Payload" disclosure — show the drafted body.

> "The Collector composed the chase. The gate wouldn't execute it without a
> human. One click approves it."

Show the invoice page thread: outbound chase, then the inbound promise
reply that the walk recorded.

### Minute 4 — bank reconciliation

Click **Bank & reconcile**. Show the bank lines table with one matched row.

> "The Reconciler took the bank line, fuzzy-matched the counterparty, and
> because the amount was a confident full match, the Approval Gate let it
> auto-apply. The invoice closed to PAID in the same transaction."

Open the invoice again, show state **PAID**.

### Minute 5 — the money view

Click **Reports**. Walk through:

- **Aging** table — buckets by days overdue.
- **13-week forecast** table — expected, low, high from buyer reliability.
- **Narrative** paragraph at the top.

> "The numbers are deterministic Python. The paragraph is the only thing the
> LLM writes — and it only sees masked data. This is the hard rule: LLMs
> narrate; they don't compute."

Click **Activity**. Scroll the event feed.

> "Every event is here, append-only, idempotent. This is the audit trail the
> operator will show their bank when it asks why that chase went out."

Click **Demo controls**. Advance the clock 30 days and run the escalation
sweep live to show invoices moving to ESCALATED.

Close with:

> "One command resets and seeds. 136 tests pass against real Postgres.
> Everything you saw is reproducible from a fresh database. That's the
> entry."

## Judges' questions — prepared answers

- **"How do you handle disputes?"** Inbound dispute → DISPUTED, dispute
  re-validator produces a fresh snapshot marked `dispute_review: true`
  without leaving the state. Operator reviews, then publishes
  `dispute.resolved`.
- **"What stops a chase loop?"** The dedup guard: the sweep skips any
  invoice whose last chase is still `proposed` or `approved`. L0–L3
  advances only after the current one is executed or declined.
- **"Why not fully autonomous collections?"** Policy. `auto_send_chase_levels`
  is empty by default; operators opt in per level. They see every message
  before it goes.
- **"What's the LLM for exactly?"** The weekly narrative paragraph, nothing
  else. All chases, claim packs, validation reasons and bank match
  decisions are deterministic.
