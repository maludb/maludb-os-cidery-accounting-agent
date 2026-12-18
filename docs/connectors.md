# Connectors

A connector is one class (`cidery_ledger/connectors/base.py`, `Ledger`) with six methods. Everything else is shared
and is not a connector's business: reading the outbox, the order, the mapping and its approval, what a failure means,
writing the ledger's answer back.

| Method | Does |
|---|---|
| `check()` | reaches the ledger with the credential; says its name and currency, warnings, and problems that stop a sync |
| `accounts()` | the chart as `code, name, type, control` — `type` one of asset, liability, equity, income, expense; `[]` when the ledger cannot be asked |
| `upsert_party(payload)` | a vendor (the Cidery's supplier) or a customer, keyed by `party.ref`: made once, updated after; inactive when the Cidery's is inactive or deleted |
| `post_journal(payload, accounts, premises)` | one entry keyed by `payload.key` — sent twice, made once. `accounts` is role → account code; `premises` the mapping's dimensions for the event's premises |
| `reverse_journal(payload, original)` | takes back the entry made for `original` |
| `find(payload)` | what the ledger holds for an event, for reconciling |

Rules every connector keeps:

- **The amounts are the event's.** Lines are passed through: the same debits and credits, the same date. Nothing is
  recomputed, netted or rounded.
- **Idempotent by the event's key**, using whatever the ledger offers (an external reference, an external id), looked
  up before creating when the ledger does not enforce it.
- **Journals, vendors, customers** (later: bills, invoices). Never the ledger's inventory documents or items.
- **Raise `Refused`** when the ledger understood and said no (the event is marked failed with that sentence);
  **`Unavailable`** when there is no answer worth acting on, a rejected credential included (the pass stops, nothing
  is marked). `cidery_ledger/http.py` sorts HTTP statuses that way.
- A line on a control account (payables, receivables) names the event's party.

To add a ledger: a module in `cidery_ledger/connectors/`, a line in `AVAILABLE` (`connectors/__init__.py`), its
settings in `config/ledger.env.example`, a fake and a section in `tests/run.sh`, a row in the README — and, before
anyone relies on it, a run against the real ledger's sandbox.

## What each ledger gets

| | MaluOS General Ledger | Oracle NetSuite | Export |
|---|---|---|---|
| Party | `POST /api/v1/vendors` / `customers`, `external_ref` = `supplier:4`; a new reference whose name matches a live vendor adopts it | `PUT …/record/v1/vendor/eid:cidery-supplier-4` (upsert); name, email, phone, inactive; subsidiary when made. No address | `parties.csv`, rewritten whole |
| Journal | `POST /api/v1/journal-entries`, `external_ref` = the key, posted at once (a drafts-only token leaves a draft) | `POST …/record/v1/journalEntry` with `externalId` = `cidery-<key>`, after looking for it; subsidiary on the entry, location / department / class on each line | rows appended to `journals.csv` |
| Reversal | `POST /api/v1/journal-entries/reverse` by the original's reference | the original's `reversalDate` is set; NetSuite makes the reversing entry | the original's lines turned round, as a new entry |
| Mapping keeps | the account's code | the account's number (`id:<internal id>` when it has none) | whatever the bookkeeper's chart calls it |
| Closed period | 422, the ledger's sentence → failed | 400, NetSuite's sentence → failed | not known to the files |

## The mapping file

`mapping.json`, beside `ledger.env`: `accounts` (role → `account`, its `name`, `how` it was chosen: code, name,
suggested, set), `premises` (a Cidery premises id → the ledger's dimensions), and `approved` (`by`, `at`, and a digest
of the accounts and premises — any change to either makes the approval stale). It is written only by
`cidery-ledger mapping …`.
