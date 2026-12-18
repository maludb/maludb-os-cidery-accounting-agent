---
name: ledger-sync
description: Send the Cidery's pending accounting events to the ledger now and report what happened — what was delivered, what failed, what is held and why. Use when asked to sync, post, push or update the books from the Cidery, or to say whether the ledger is up to date.
---

# Syncing

1. `cidery-ledger check` — if it says not set up, use the ledger-setup skill; if not reachable, report which end and stop.
2. `cidery-ledger sync`
   - `delivered …` lines: in the ledger, with the ledger's record.
   - `held …`: not sent, nothing wrong with the event. "the mapping is not approved / has no account for the role X"
     → the mapping needs the accountant (ledger-setup §2). "its party's event … failed" → fix that party first
     (ledger-exceptions).
   - `FAILED …`: the ledger refused; go to the ledger-exceptions skill for each.
   - `STOPPED at …`: the ledger or the Cidery stopped answering; nothing was marked failed. Say so and try later —
     do not loop.
3. `cidery-ledger status` and report: delivered this pass (count, the documents by number), and everything still
   waiting with its reason and whose move it is.

Never re-run a sync to "make sure". Once is enough: delivered events are recorded in the Cidery with the ledger's id.
