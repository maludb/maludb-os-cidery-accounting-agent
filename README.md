# Cidery accounting agent

Keeps a company's ledger in step with its [Cidery](https://github.com/maludb/maludb-os-cidery) — whatever ledger the
company keeps.

The Cidery writes every record and transaction the books need into its **accounting outbox** as an immutable event:
a vendor or customer as it now stands, or a balanced journal against account *roles* (the Cidery names no ledger and
no account number). This repository is the other two layers:

| Layer | What | Where |
|---|---|---|
| **Connectors** | A small deterministic adapter per ledger: maps roles to that ledger's accounts, posts each event with its key as the idempotency reference, writes the ledger's record id back to the Cidery | `cidery_ledger/`, `bin/cidery-ledger` |
| **The agent** | Instructions and skills for an AI agent that runs the connectors as its tool and does what needs judgement: setup and the account mapping, exceptions, reconciliation, reporting. It never carries or computes an amount | `AGENTS.md`, `skills/` |

| Ledger | `LEDGER=` | State |
|---|---|---|
| MaluOS General Ledger | `maluos` | proven end to end against both applications (`tests/prove-maluos.sh`) |
| Oracle NetSuite | `netsuite` | written from Oracle's documentation, proven against a fake (`tests/run.sh`) — **prove it on a NetSuite sandbox before production** (`docs/netsuite.md`) |
| Files to import (any other ledger) | `export` | proven (`tests/run.sh`) |
| QuickBooks Online, Xero | — | not built; `docs/connectors.md` says what a connector is |

Journals, vendors and customers only — never a ledger's own inventory documents. The Cidery is the only system that
holds stock.

## Install

Needs Python 3.9+ (standard library only) and network access to the Cidery and the ledger.

```
git clone https://github.com/maludb/maludb-os-cidery-accounting-agent.git
cd maludb-os-cidery-accounting-agent
cp config/ledger.env.example config/ledger.env && chmod 600 config/ledger.env     # then fill it in
bin/cidery-ledger check
```

**As an agent in Claude Code** — the repository is a plugin (and its own marketplace):

```
/plugin marketplace add maludb/maludb-os-cidery-accounting-agent
/plugin install cidery-accounting@maludb-cidery
```

then ask it to "set up the Cidery's ledger" (the `ledger-setup` skill), "sync the books", "why isn't GR-00015 in the
ledger", "reconcile for month end". Any other agent runtime: give it `AGENTS.md` as its instructions and the
`skills/` directory, with a shell.

**Unattended** — `deploy/cidery-ledger-sync.service` and `.timer` run `cidery-ledger sync` every five minutes. That
pass is plain code: it sends, it never decides. What it cannot send waits for the agent or a person.

## Setting up, in short

1. On the Cidery's server: `php scripts/accounting-token.php mint "Cidery accounting agent"` → `CIDERY_TOKEN`.
2. A credential for the ledger (`config/ledger.env.example` lists each ledger's settings).
3. `bin/cidery-ledger mapping propose`, review it with the accountant, `mapping set …` where needed, and when **they**
   approve it: `bin/cidery-ledger mapping approve --by "Their Name"`. No journal is sent on an unapproved mapping.
4. `bin/cidery-ledger sync --dry-run`, then `sync`, then `reconcile`.

## The tool

```
cidery-ledger check                          both ends reachable, currencies agree, the mapping stands
cidery-ledger mapping propose|show|set ROLE ACCOUNT|premises ID k=v …|approve --by "NAME"
cidery-ledger sync [--limit N] [--dry-run]   every pending event, oldest first
cidery-ledger status                         the outbox, and what waits for a decision
cidery-ledger events [--status S] [--kind K] [--last N]      cidery-ledger event ID
cidery-ledger requeue ID [--note …]          cidery-ledger skip ID --reason …
cidery-ledger reconcile                      is everything delivered really in the ledger, as sent (reads only)
```

Exit 0: clean. 1: something needs a person. 2: not set up, or not reachable.

What happens to an event: **delivered** (the ledger has it; its id and link are on the event in the Cidery);
**held** (not sent, nothing wrong with it — the mapping is unapproved or lacks a role, or its party's event failed);
**failed** (the ledger refused — its sentence is kept, and it waits for a decision: fix and `requeue`, or `skip`
with a reason); or the pass **stops** (no answer, or a rejected credential — nothing is marked, the next pass retries).

## Tests

```
tests/run.sh                                                         # the export and NetSuite connectors, against fakes
PROVE_CIDERY_DIR=… PROVE_GL_DIR=… tests/prove-maluos.sh              # scratch checkouts on scratch databases only
```
