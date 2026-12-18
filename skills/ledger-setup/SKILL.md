---
name: ledger-setup
description: Set up the Cidery accounting agent for a company, or move it to a different ledger — connect the Cidery and the ledger (MaluOS General Ledger, Oracle NetSuite, or a file export), build and review the account mapping with the accountant, get it approved, and make the first sync. Use when asked to install, configure, connect or onboard the Cidery's accounting sync, or when `cidery-ledger check` says "Not set up".
---

# Setting up a ledger

Tool: `${CLAUDE_PLUGIN_ROOT}/bin/cidery-ledger` (or `bin/cidery-ledger` in the repository). Read `AGENTS.md` first if
you have not: the eight rules there bind every step below.

## 1. The settings

Settings live in `ledger.env` (see `config/ledger.env.example` for every key) in `$CIDERY_LEDGER_HOME`, else the
repository's `config/`, else `~/.config/cidery-ledger/`. Ask the person which ledger the company keeps, then have
**them** put the secrets in the file (mode 600) — do not ask for a token in the conversation and do not echo one.

- The Cidery: `CIDERY_URL`, and `CIDERY_TOKEN` from `php scripts/accounting-token.php mint "Cidery accounting agent"`
  run on the Cidery's server.
- `LEDGER=maluos`: `MALUOS_GL_URL` and a `MALUOS_GL_TOKEN` minted by the ledger's admin (Settings → Applications,
  application `cidery`, default rights).
- `LEDGER=netsuite`: follow `docs/netsuite.md` — always a **sandbox** account first.
- `LEDGER=export`: nothing more; optionally `EXPORT_CHART`.

Then `cidery-ledger check`. Resolve every `PROBLEM` except "the mapping is not approved" before going on. A currency
mismatch between the Cidery and the ledger is a stop: tell the owner; do not proceed.

## 2. The mapping

1. `cidery-ledger mapping propose` — fills each role from the ledger's chart (the suggested account number when the
   ledger has it under a fitting type, else a like-named account) and prints the table.
2. Go through the table with the accountant, row by row for anything in the "to look at" column:
   - *no account* — the ledger needs an account for that role, or an existing one named. Creating an account is done
     in the ledger by its people, not by you. A role no event uses yet may stay empty for now; say which.
   - *matched by name only*, *the ledger keeps X as …*, *shares its account*, *is a control account* — ask; do not
     assume. Inventory roles sharing one account is a legitimate choice; say what it costs (the ledger cannot tell
     raw materials from juice).
   - Correct a row with `cidery-ledger mapping set ROLE ACCOUNT`.
3. Ledgers with dimensions (NetSuite): for each Cidery premises, `cidery-ledger mapping premises ID subsidiary=…
   location=…` with the ids the accountant gives.
4. Show the final table (`mapping show`) and ask for approval in so many words. Only then:
   `cidery-ledger mapping approve --by "Their Name"`.

## 3. The first sync

1. `cidery-ledger sync --dry-run` — say how many parties and journals would go and from what date. If the outbox
   holds history the ledger already has by other means (an opening balance, entries keyed by hand), stop and ask: those
   events may need skipping by the owner's decision, not sending.
2. With the person's go-ahead: `cidery-ledger sync --limit 5`, look at the five in the ledger together, then
   `cidery-ledger sync`.
3. `cidery-ledger reconcile`.
4. Offer the timer (`deploy/cidery-ledger-sync.*`) for the unattended pass; it sends, it never decides.

Finish by stating: the ledger, who approved the mapping and when, what was sent, anything still waiting and on whom.

## Moving to a different ledger

Events already delivered stay recorded against the old ledger; they are not sent again. Agree the cut-over date with
the accountant, change `LEDGER`, run `mapping propose --force`, and go through section 2 again from the start.
