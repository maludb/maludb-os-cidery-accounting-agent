# Oracle NetSuite

**State: written from Oracle's SuiteTalk REST documentation and proven only against `tests/fake_netsuite.py`.** The
request signing, the flow and the refusals are tested; NetSuite's own behaviour is not. Before production, on a
**sandbox** account: `cidery-ledger check`, the mapping, `cidery-ledger sync --limit 1` for a party and again for a
journal, look at both in NetSuite, then `cidery-ledger reconcile`. Expect to adjust field names for your account's
configuration (custom mandatory fields, approval routing, OneWorld) — those adjustments belong in
`cidery_ledger/connectors/netsuite.py`, not in workarounds.

## What it uses

- **Token-based authentication** (OAuth 1.0a, HMAC-SHA256) — every request signed.
- **SuiteQL** (`POST /services/rest/query/v1/suiteql`) to read the chart of accounts.
- **The REST record API** (`/services/rest/record/v1/`) for `journalEntry`, `vendor`, `customer`, each addressed by
  an external id (`eid:cidery-supplier-4`, `eid:cidery-goods_receipt-15`).

It never creates item receipts, inventory adjustments, items, purchase orders or bills. The Cidery holds the stock;
NetSuite gets the general-ledger effect as journal entries. (Vendor bills that clear the goods-received accrual are
entered in NetSuite as expense-line bills against the mapped accrual account — by people today; a later connector
version may send them.)

## In NetSuite (an administrator)

1. Setup → Company → Enable Features → SuiteCloud: **Token-Based Authentication**, **REST Web Services**.
2. An **integration record** (Setup → Integration → Manage Integrations) with token-based authentication → the
   consumer key and secret.
3. A **role** for the integration with: Transactions → *Make Journal Entry* (Full); Lists → *Vendors*, *Customers*
   (Full), *Accounts* (View); Setup → *REST Web Services*, *Log in using Access Tokens*, *SuiteAnalytics Workbook*
   (for SuiteQL). Nothing else — no inventory, no period management.
4. A user with that role, and an **access token** for user + role + integration → the token id and secret.
5. If journal entries need approval in your account, decide whether the integration's entries are exempt; an
   unapproved entry shows in `reconcile` as a draft.

## Settings (`ledger.env`)

`LEDGER=netsuite`, `NETSUITE_ACCOUNT` (e.g. `1234567_SB1`), `NETSUITE_CONSUMER_KEY`, `NETSUITE_CONSUMER_SECRET`,
`NETSUITE_TOKEN_ID`, `NETSUITE_TOKEN_SECRET`; `NETSUITE_SUBSIDIARY` (internal id; required for OneWorld) and
`NETSUITE_CURRENCY` (that subsidiary's ISO code — an event in another currency is then refused rather than posted).

## Dimensions

A Cidery premises becomes NetSuite's subsidiary / location / department / class through the mapping:

```
cidery-ledger mapping premises 1 subsidiary=2 location=7
```

`subsidiary` goes on the entry (else `NETSUITE_SUBSIDIARY`); `location`, `department`, `class` on every line. They
are part of what the accountant approves.

## What a refusal looks like

A closed period, an inactive account, a missing mandatory field: NetSuite answers 400 with its sentence, the event is
marked failed with it, and the agent's `ledger-exceptions` skill takes it from there. The connector does not re-date
into an open period.
