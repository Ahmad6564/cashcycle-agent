# KPI definitions

Computed by the Reporter agent in Phase 4 and stored in `kpi_snapshots`.
Baseline figures come from the seed scenario's "pre-agent" period (the first
six months of synthetic history, during which no agent action is recorded);
`kpi_snapshots.series` distinguishes `baseline` from `current`.

| KPI | Definition |
|---|---|
| First-time acceptance rate | invoices with `asp_status = accepted` on first submission / invoices submitted |
| Disputes caught pre-send | validation mismatches resolved before SENT / total mismatches detected |
| DSO | (open receivables / credit sales in period) x days in period |
| Avg days late | mean(`paid_date - due_date`) over paid invoices, clipped at 0 |
| Promise-kept rate | kept / (kept + broken) |
| Auto-match rate | matches with `method != manual` and `confidence >= 0.9` / all bank lines |
| Reconciliation time | median hours from `bank_lines.created_at` to `matches.approved_at` |
| Chasing hours saved | outbound messages executed x 6 min + reconciled lines x 4 min + validation issues auto-explained x 3 min |
| Recovery without litigation | overdue amounts paid after escalation L1-L2 / total escalated |

## Assumptions behind "chasing hours saved"

The per-item minute figures are estimates of manual effort, not measurements:
six minutes to compose and send a chase and file it, four minutes to match a
bank line by hand, three minutes to read a rejection and explain it to the
person who must fix it. They are stated here so a reader can discount them;
the dashboard shows the underlying counts alongside the derived hours.
