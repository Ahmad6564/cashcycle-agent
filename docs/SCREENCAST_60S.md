# 60-second screencast script

Target: 60 seconds flat. Record at 1920×1080. Keep the mouse calm; stop at
each key frame for a second so the judge can read what's on screen.

| Time | Action on screen | Voice-over |
|---|---|---|
| 0:00–0:05 | CashCycle Overview page with KPIs filled in. Cursor idle. | "CashCycle is an autonomous receivables agent for UAE SMEs on PINT AE." |
| 0:05–0:12 | Click Invoices → filter VALIDATION_FAILED → open the demo invoice INV-2026-xxxx. Highlight the "no_po" issue in the Validation section. | "This invoice failed validation because its purchase order is missing — the Validator flagged it, the Doc Collector asked finance for it." |
| 0:12–0:20 | Click back to the terminal, run `python -m app.seed.demo_scenario --reset --walk`. Let it stream the 8 steps. | "One command resets the database and walks a complete invoice through all seven agents." |
| 0:20–0:28 | Switch back to the dashboard, refresh Approvals. One `send_chase` action is proposed. Click Approve. | "The Collector proposed a chase. A human approved it in the Approvals inbox — that human is the only path out of the system." |
| 0:28–0:36 | Open the same invoice. Show thread with the auto-sent internal "missing docs" request, the outbound chase, and the promise buyer reply. State is now PAID. | "The buyer promised, the bank confirmed, the invoice is paid — and every step is in the thread, PII-masked, audited." |
| 0:36–0:46 | Click Reports. Aging buckets, 13-week forecast table, narrative paragraph. | "The Reporter writes a weekly narrative — but every number here is deterministic Python. The LLM only writes the paragraph." |
| 0:46–0:55 | Click Activity. Scroll through the event stream showing `invoice.validate_requested`, `validator.failed`, `docs.collected`, `bank.match_applied`. | "Every event is append-only, idempotent, and tenant-scoped." |
| 0:55–1:00 | Back to the terminal: `pytest` running, finishing at 136 passed. Cut. | "136 tests passing against real Postgres. Thanks for watching." |

**Preparation checklist**

- `docker compose up -d postgres redis`
- `python -m app.seed.demo_scenario --reset`
- `uvicorn app.main:app --port 8000` running
- `npm run dev` on the frontend
- Browser at `localhost:5173/overview`
- Second terminal ready with the walk command and the test command
