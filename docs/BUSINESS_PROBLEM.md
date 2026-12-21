# Business problem

## Who

UAE SMEs — the construction fit-out contractors, the interior designers, the
MEP shops, the F&B fit-outs — who invoice large corporate buyers on credit
terms and wait 60–120 days to get paid.

## What hurts

1. **Receivables are the biggest working-capital drag for UAE SMEs.** When a
   fit-out contractor finishes a mall unit they wait on Emaar or Majid Al
   Futtaim or Marina Towers' AP team to validate, process and pay. One
   missing purchase order or a mismatched delivery note holds the invoice
   for weeks. Staff still chase by email, one buyer at a time.
2. **Peppol PINT AE is now mandatory.** The UAE's Peppol-based PINT AE
   e-invoicing standard has to be met for every B2B invoice. Rules are
   specific and unforgiving. Most SMEs cannot afford an in-house compliance
   function.
3. **Bank reconciliation is manual.** Payments arrive with free-text
   references ("Payment 1035", "Marina Towers Nov settlement") that humans
   match to invoices by eye, which is slow and error-prone at the end of
   every month.

## Why agents

The same three chores — validation, chasing, reconciliation — repeat every
day with high variance in detail but low variance in process. That makes them
perfect for agentic automation: the agents handle the 80% they can, humans
stay in the loop on everything that matters (signing off on who to dun, how
hard to push, when to file a claim).

## What we built

An autonomous receivables platform that:

- Produces PINT AE-compliant XML and validates every invoice against UAE
  rule packs (AE-R-001 through AE-R-014) at creation.
- Spots missing POs / DNs / sign-offs, asks internal staff for them through
  an Approval Gate, and re-validates automatically when the documents land.
- Predicts each buyer's payment date, scores reliability, times chases to
  that buyer's AP rhythm, and asks a human before anything leaves the system.
- Reconciles bank statements against open invoices with fuzzy counterparty
  matching and amount-and-reference heuristics, auto-applying only confident
  full matches.
- Escalates the right invoices to the right forum (DIFC SCT for ≤ AED 500k,
  onshore payment order otherwise), with a draft claim pack ready to file.
- Produces a weekly cash-flow report that cuts through aging tables with a
  13-week forecast and a short narrative written by an LLM — from
  deterministic numbers, not the other way around.

## What we deliberately didn't build

- An LLM-driven decision maker. Every reported number is deterministic;
  the LLM writes narrative only.
- A fully autonomous collections flow. Every buyer-facing message routes
  through a human approval by default.
- A payments engine. We integrate with bank statement ingestion, not with
  payment execution.
- Real-world PII storage outside UAE. The platform runs in-region by design.

## Who wins

**The SME finance team.** Three days a week of invoice checking and chasing
becomes one, and that one day is spent on the judgement calls — disputes,
escalations, who gets a discount to clear a stuck balance — not the mechanics.

**The buyer's AP team.** They stop getting duplicate chase emails and
mismatched POs from a human under pressure; they get one clear request at
the right time.

**The UAE economy.** Faster paid invoices mean more working capital for the
SME base, which is where UAE employment and GDP growth are.
