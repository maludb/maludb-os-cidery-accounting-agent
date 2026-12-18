---
name: ledger-reconcile
description: Reconcile the ledger against the Cidery — confirm every delivered event is really in the ledger as sent, list what is not there, and tie the inventory and accrual accounts to the Cidery at period end. Use for month-end or period-end close, an audit question, a suspected mismatch between the Cidery and the books, or a routine weekly check.
---

# Reconciling

`cidery-ledger reconcile` only reads. It reports:

- **Findings** — a delivered event whose record the ledger no longer has, or has differently: an entry reversed,
  voided, left as a draft, re-dated or with another total; a vendor or customer renamed or deactivated there. Each
  means someone changed the ledger by hand. For each: read the event (`cidery-ledger event ID`), say what differs,
  and ask the accountant which side is right.
  - The ledger is right (the entry was deliberately taken back there) → the Cidery's document needs the matching
    correction in the Cidery, which writes its own reversal event. You do not "re-send".
  - The Cidery is right → the accountant restores the ledger's record. A reversed entry's reference is free again in
    the MaluOS ledger, but an event already delivered is not sent twice: report it; the correction is theirs.
- **Not in the ledger** — pending, failed, skipped counts. Failed → the ledger-exceptions skill. Pending older than a
  sync interval → run the ledger-sync skill and find out why.
- **Net per account** — what the Cidery's delivered entries have put in each mapped account.

## Period end

1. Sync first; clear or explain every failed event dated in the period. Nothing dated in the period may be pending.
2. `cidery-ledger reconcile` — zero findings, or each one explained in the close notes.
3. Have the accountant read the ledger's balance for each inventory account and the goods-received-not-invoiced
   account, and the Cidery's own inventory valuation by class. Compare, and explain differences from: entries made in
   the ledger by hand, events skipped, events not yet written by the Cidery (its docs/23 lists which postings write
   events today), and vendor bills that cleared the accrual. You report the comparison; you do not post anything to
   make it agree.
4. State plainly: reconciled as of which date, by which evidence, with which open items.
