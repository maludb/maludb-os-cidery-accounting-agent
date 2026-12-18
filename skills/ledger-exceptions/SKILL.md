---
name: ledger-exceptions
description: Work through the accounting events the ledger refused (failed) or that are stuck, one by one, to a decision — find the cause, say who fixes it where, requeue once fixed, or take a skip to the owner. Use when `cidery-ledger status` or a sync shows failed or held events, or someone asks why a Cidery document is not in the ledger.
---

# Exceptions

`cidery-ledger status` lists every failed event with the ledger's sentence. For each, in id order (a party before
the documents that name it):

1. **Read it**: `cidery-ledger event ID` — the document (number, link), the date, the party, the lines by role, the
   attempts, the last error.
2. **Find the cause.** The usual ones:

   | The ledger says something like | It means | Who fixes it, where |
   |---|---|---|
   | the period is closed / locked | the event's date falls in a closed period | the accountant: reopen it in the ledger, or decide the entry is skipped and booked by them another way. Never re-date |
   | no account … / account is inactive / is the wrong type | the mapping points somewhere the ledger will not take | the accountant names the account; `mapping set`, then their approval again |
   | a control account's line needs its vendor / customer | the role is mapped to a payable/receivable control account but the event names no party | usually the mapping (a non-control account for that role); otherwise a Cidery defect — report it |
   | no vendor / customer for the reference | the party's own event failed or was skipped | fix the party's event first |
   | a duplicate name / number | the ledger already holds a record the event collides with | the accountant merges or renames in the ledger |
   | a right / permission is missing | the ledger's credential cannot do this | the ledger's admin; never ask for more than journals, vendors, customers |
   | must balance / an unknown field | a defect in a connector or the Cidery | stop; report with the event's JSON. Do not skip, do not retry |

3. **Say it** to the person who can act: the document, the amount, the ledger's sentence quoted, what it means, the
   one thing needed. Wait for it to be done — you do not do it in the ledger yourself.
4. **Then** `cidery-ledger requeue ID --note "what was fixed"` and `cidery-ledger sync`. If it fails again with the
   same sentence, the fix did not take; do not requeue a third time without new information.
5. **Skipping** is for an event the books should not have through this door (test data, history already booked by
   hand). Put the question to the owner or accountant with the amount and what will be missing from the ledger. Only
   on their explicit answer: `cidery-ledger skip ID --reason "their reason, their name"`. A skipped journal whose
   reversal is also in the outbox: decide the two together.

Held events need no decision of their own — clear what holds them and they go on the next sync.

Close with a list: fixed and delivered; waiting, on whom, for what; skipped, by whom, why.
