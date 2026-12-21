# CashCycle Finance Dashboard

A thin, fast React UI over the CashCycle backend API. No state-management
library, no server components — just React Router + fetch wrappers. Reuses
every backend endpoint without duplicating any business logic.

## Pages

| Route | What it does |
|---|---|
| `/overview` | KPI tiles (DSO, open, overdue, outstanding) + narrative + recent invoices |
| `/invoices` | Filterable list of invoices; link to detail or create |
| `/invoices/new` | Create an invoice; `validate_now` runs the FSM cascade in one call |
| `/invoices/:id` | Detail with PINT findings, mismatches, issues, lines, message thread, inbound reply recorder |
| `/approvals` | Approvals inbox — propose/approve/reject chase and escalation actions |
| `/bank` | Upload a CSV bank statement, reconcile, inspect bank lines |
| `/reports` | Aging table, 13-week cash-flow forecast, buyer scorecard |
| `/events` | Activity timeline with type filter |
| `/demo` | Virtual clock controls — advance, reset, run chase + escalation sweeps |

A tenant selector in the header sets `X-Tenant-ID` (saved in `localStorage`).
Leave it empty to use the default seeded tenant.

## Run it

Requires Node 18+ and the backend running on `http://localhost:8000` (the Vite
dev server proxies `/api/*` there).

```powershell
cd frontend
npm install
npm run dev     # http://localhost:5173
```

Production:
```powershell
npm run build   # tsc && vite build → dist/
npm run preview
```

Checks:
```powershell
npm run typecheck
npm run lint
```
