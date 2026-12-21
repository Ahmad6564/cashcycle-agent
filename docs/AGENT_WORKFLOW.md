# Agent workflow

Every agent is a pure function of its context: it reads the invoice, buyer,
supplier and policy, and returns an `AgentResult` of proposed events and
proposed actions. Agents never write state; the orchestrator does.

## End-to-end lifecycle

```mermaid
flowchart TD
  Draft[DRAFT invoice] -->|validate_requested| V{Validator}
  V -- clean --> Sent[SENT via ASP accept]
  V -- fixable_by:staff --> DC[Doc Collector]
  DC -->|internal 'missing docs' request| Staff[(Finance team)]
  Staff -->|supplies PO/DN/signoff| Re[docs.collected → re-validate]
  Re --> V
  Sent --> APN[AP-Navigator predicts expected_payment_date + reliability]
  Sent -->|timer.chase_due| COL{Collector L0..L3}
  COL -->|SEND_CHASE proposal| Gate{Approval Gate}
  Gate -->|approve| Email
  Gate -->|needs review| Inbox
  Email -->|buyer replies promise| Promise[PROMISED]
  Email -->|buyer replies dispute| Dispute[DISPUTED]
  Promise -->|timer.promise_check unpaid| Chasing[CHASING]
  Dispute -->|rerun_against_dispute| V
  Chasing -->|bank_line matches| REC{Reconciler}
  REC -->|APPLY_MATCH proposal| Gate
  Gate -->|confident full match auto| Paid[PAID]
  Gate -->|partial/ambiguous| Inbox
  Chasing -->|timer.overdue_check| ESC{Escalation L1..L3}
  ESC -->|FILE_CLAIM_DRAFT proposal| Gate
  Gate -->|approve| Claim[Claim pack / DIFC SCT]
  Paid --> Report[Reporter KPIs + narrative]
  ESC --> Report
```

## Chase cadence (Collector)

| Level | When | Tone | Channel | Risk | CC approver |
|---|---|---|---|---|---|
| L0 | due_date − 3 | friendly | email | low | no |
| L1 | due_date + 1 | polite | email | low | no |
| L2 | due_date + 7 | firm | email | medium | yes |
| L3 | due_date + 14 | formal | email | high | no |

Cadence index comes from `count_actions(invoice, SEND_CHASE)`. The chase sweep
dedup guard skips the invoice if the latest chase is still `proposed` or
`approved`, so a second sweep in the same window won't flood the inbox.

## Escalation thresholds (Escalation agent, policy-driven)

| Level | Days overdue (default) | Options |
|---|---|---|
| L1 | 7 | discount offer / financing referral / final notice |
| L2 | 21 | formal demand / payment plan / mediation |
| L3 | 45 | small-claims pack / payment order / write-off recommendation |

Forum selection: DIFC Small Claims Tribunal for amounts ≤ AED 500,000,
otherwise an onshore payment order.

## Reconciler decision table

| Signal | Confidence | Policy says |
|---|---|---|
| Exact invoice ref in bank reference, single hit | 0.98 | auto-apply |
| Single amount match with strong counterparty | 0.9 | auto-apply full/retention |
| Single amount match, weak counterparty | 0.85 | auto-apply full/retention |
| Multiple amount matches | 0.6 | needs review |
| Counterparty-only match | 0.7 | needs review |
| No match | — | unmatched |

Partials, shorts and overpays all route through human review by design.

## Reporter outputs

Deterministic:
- KPIs (DSO, open count, outstanding total, overdue total)
- Aging buckets by day band
- 13-week cash-flow forecast with low/mid/high bands derived from buyer reliability
- Buyer scorecard (reliability, open amount, overdue, average days late)

LLM-written (and only this):
- The weekly narrative. One paragraph. PII-masked input. Never computes a figure.
