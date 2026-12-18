"""cidery-ledger — the tools the Cidery accounting agent works with, and what a timer runs.

  check                           both ends reachable, the currencies agree, the mapping stands
  mapping propose|show            fill in / read the account mapping (roles -> this ledger's accounts)
  mapping set ROLE ACCOUNT        correct one row            mapping premises ID key=value …   a premises' dimensions
  mapping approve --by "NAME"     a PERSON's approval, recorded with their name
  sync [--limit N] [--dry-run]    send every pending event, oldest first
  status                          how the outbox stands and what is waiting for a decision
  events [--status S] | event ID  read events
  requeue ID [--note …] | skip ID --reason …    a decision on a failed event
  reconcile                       is everything delivered really in the ledger, as sent
Exit: 0 clean; 1 something needs a person (a failure, a held event, a finding); 2 not set up or not reachable."""
import argparse
import datetime
import json
import sys

from . import __version__, config, mapping as mapping_, reconcile as reconcile_, sync as sync_
from .connectors import AVAILABLE, open_ledger
from .errors import LedgerError, Refused, Setup, Unavailable
from .outbox import Outbox


def out(line=""):
    print(line)


def _log(line):
    try:
        with open(config.home() / "sync.log", "a") as handle:
            handle.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except OSError:
        pass


def _table(rows, heads):
    widths = [max(len(str(r[i])) for r in rows + [heads]) for i in range(len(heads))]
    for row in [heads] + rows:
        out("  " + "  ".join(str(c).ljust(w) for c, w in zip(row, widths)).rstrip())


def cmd_check(args, settings):
    outbox, ledger = Outbox(settings), open_ledger(settings)
    me = outbox.whoami()
    counts = me["outbox"]["counts"]
    out(f"Cidery   {me['client']} — {me['currency']}, {me['timezone']}; outbox: {counts['pending']} pending, {counts['delivered']} delivered, {counts['failed']} failed, {counts['skipped']} skipped")
    there = ledger.check()
    out(f"Ledger   {there['name']}" + (f" — {there['currency']}" if there["currency"] else ""))
    problems = list(there["problems"])
    if there["currency"] and there["currency"] != me["currency"]:
        problems.append(f"the Cidery keeps its books in {me['currency']}; the ledger in {there['currency']}")
    data = mapping_.load()
    rows = mapping_.review(data, outbox.roles()["roles"], ledger.accounts())
    missing = [r["role"] for r in rows if r["problems"]]
    state = "approved by {by} on {at}".format(**data["approved"]) if mapping_.approved(data) else ("CHANGED since it was approved" if data.get("approved") else "not approved")
    out(f"Mapping  {len(rows) - len(missing)} of {len(rows)} roles have an account; {state}")
    needed = [r["role"] for r in rows if r["problems"] and r["used"]]
    if needed:
        problems.append("roles already used by events have no account: " + ", ".join(needed))
    if not mapping_.approved(data):
        problems.append("the mapping is not approved: journals are held (parties are still sent)")
    for warning in there["warnings"]:
        out(f"  note: {warning}")
    for problem in problems:
        out(f"  PROBLEM: {problem}")
    return 1 if problems else 0


def cmd_mapping(args, settings):
    outbox, ledger = Outbox(settings), open_ledger(settings)
    data, roles, chart = mapping_.load(), outbox.roles()["roles"], ledger.accounts()
    known = {r["role"] for r in roles}
    if args.action == "propose":
        if data.get("ledger") not in (None, ledger.name) and not args.force:
            raise Setup(f"the mapping on file is for {data['ledger']}, not {ledger.name}; --force starts over")
        if args.force:
            data = {"ledger": None, "accounts": {}, "premises": {}, "approved": None}
        filled = mapping_.propose(data, ledger.name, roles, chart)
        mapping_.save(data)
        out(f"Proposed {len(filled)} role(s); {len(roles) - len(filled)} were already set. Nothing is approved by proposing.")
    elif args.action == "set":
        if len(args.values) != 2 or args.values[0] not in known:
            raise Setup("mapping set ROLE ACCOUNT — ROLE is one of: " + ", ".join(sorted(known)))
        role, code = args.values
        account = next((a for a in chart if a["code"] == code), None)
        if chart and account is None:
            raise Setup(f"the ledger has no account {code}")
        data["ledger"] = ledger.name
        data["accounts"][role] = {"account": code, "name": (account or {}).get("name"), "how": "set"}
        mapping_.save(data)
        out(f"{role} -> {code}" + (f" {account['name']}" if account else "") + (". The mapping needs approving again." if data.get("approved") else ""))
    elif args.action == "premises":
        if len(args.values) < 2 or any("=" not in v for v in args.values[1:]):
            raise Setup("mapping premises ID key=value … (the keys a connector reads: subsidiary, location, department, class)")
        data["premises"][str(args.values[0])] = dict(v.split("=", 1) for v in args.values[1:])
        mapping_.save(data)
        out(f"premises {args.values[0]}: {data['premises'][str(args.values[0])]}")
    elif args.action == "approve":
        if not (args.by or "").strip():
            raise Setup('mapping approve --by "the name of the person who approved it"')
        bad = [r for r in mapping_.review(data, roles, chart) if r["problems"] and (r["used"] or (r["account"] and r["problems"]))]
        if bad:
            raise Setup("cannot be approved yet: " + "; ".join(f"{r['role']}: {', '.join(r['problems'])}" for r in bad))
        mapping_.approve(data, args.by.strip())
        mapping_.save(data)
        _log(f"mapping approved by {args.by.strip()} ({data['approved']['digest'][:12]})")
        out(f"Approved by {args.by.strip()}.")
    rows = mapping_.review(data, roles, chart)
    out()
    _table([[r["role"], r["type"], r["account"] or "—", r["account_name"] or "", "used" if r["used"] else "", "; ".join(r["problems"] + r["warnings"])] for r in rows],
           ["role", "type", "account", "account's name", "", "to look at"])
    if data["premises"]:
        out()
        for pid, dims in sorted(data["premises"].items()):
            out(f"  premises {pid}: " + ", ".join(f"{k}={v}" for k, v in sorted(dims.items())))
    out()
    out("  " + ("Approved by {by} on {at}.".format(**data["approved"]) if mapping_.approved(data) else
                ("CHANGED since {by} approved it on {at}: it needs approving again.".format(**data["approved"]) if data.get("approved") else "Not approved.")))
    return 0 if mapping_.approved(data) and not any(r["problems"] and r["used"] for r in rows) else 1


def cmd_sync(args, settings):
    outbox, ledger = Outbox(settings), open_ledger(settings)
    there = ledger.check()
    if there["problems"]:
        raise Setup("; ".join(there["problems"]))
    result = sync_.run(outbox, ledger, mapping_.load(), limit=args.limit, dry_run=args.dry_run, say=out)
    for event, why in result.held:
        out(f"held        {event['key']}  {why}")
    summary = f"{'would deliver' if args.dry_run else 'delivered'} {len(result.delivered)}, failed {len(result.failed)}, held {len(result.held)}" + (f"; STOPPED at {result.stopped}" if result.stopped else "")
    out(summary)
    if not args.dry_run:
        _log(f"sync to {ledger.name}: {summary}")
        for event, why in result.failed:
            _log(f"  failed {event['key']}: {why}")
    return 2 if result.stopped else (0 if result.clean else 1)


def _line(event):
    d = event["delivery"]
    where = f"{d['ledger']} {d['record_type']} {d['record_id']}" if d["status"] == "delivered" else (d["last_error"] or d["note"] or "")
    return [event["id"], event["key"], event["date"], event["amount"] or "", d["status"], d["attempts"], where[:110]]


def cmd_status(args, settings):
    outbox = Outbox(settings)
    me = outbox.whoami()
    counts = me["outbox"]["counts"]
    out(f"{me['client']}: {counts['pending']} pending, {counts['delivered']} delivered, {counts['failed']} failed, {counts['skipped']} skipped")
    failed = [_line(e) for e in outbox.events(status="failed")]
    if failed:
        out("\nFailed — each needs a decision (fix the cause and requeue, or skip with a reason):")
        _table(failed, ["id", "key", "date", "amount", "status", "tries", "the ledger said"])
    pending = list(outbox.events(status="pending"))
    if pending:
        out(f"\nPending — oldest {pending[0]['key']} since {pending[0]['created_at']}" + (f"; {sum(1 for e in pending if e['delivery']['attempts'])} already tried" if any(e["delivery"]["attempts"] for e in pending) else ""))
    return 1 if failed else 0


def cmd_events(args, settings):
    rows = [_line(e) for e in Outbox(settings).events(status=args.status, kind=args.kind)]
    if rows:
        _table(rows[-args.last:] if args.last else rows, ["id", "key", "date", "amount", "status", "tries", "where / why"])
    out(f"{len(rows)} event(s)")
    return 0


def cmd_event(args, settings):
    out(json.dumps(Outbox(settings).event(args.id), indent=2))
    return 0


def cmd_requeue(args, settings):
    event = Outbox(settings).requeue(args.id, args.note)["event"]
    _log(f"requeued {event['key']}: {args.note or ''}")
    out(f"{event['key']} is pending again.")
    return 0


def cmd_skip(args, settings):
    event = Outbox(settings).skip(args.id, args.reason)["event"]
    _log(f"skipped {event['key']}: {args.reason}")
    out(f"{event['key']} is skipped: {args.reason}")
    return 0


def cmd_reconcile(args, settings):
    outbox, ledger = Outbox(settings), open_ledger(settings)
    report = reconcile_.run(outbox, ledger, mapping_.load())
    out(f"Checked {report['checked']} delivered record(s) against {ledger.title}: {len(report['findings'])} finding(s).")
    for key, what in report["findings"]:
        out(f"  FINDING  {key}: {what}")
    waiting = report["waiting"]
    out(f"Not in the ledger: {waiting['pending']} pending, {waiting['failed']} failed, {waiting['skipped']} skipped.")
    if report["totals"]:
        out("\nWhat the Cidery's delivered entries have put in each account (debit +, credit −):")
        _table([[code, f"{amount:,.2f}"] for code, amount in sorted(report["totals"].items())], ["account", "net"])
    _log(f"reconcile against {ledger.name}: {report['checked']} checked, {len(report['findings'])} finding(s)")
    return 1 if report["findings"] or waiting["failed"] else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cidery-ledger", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check").set_defaults(run=cmd_check)
    p = sub.add_parser("mapping"); p.add_argument("action", choices=["propose", "show", "set", "premises", "approve"]); p.add_argument("values", nargs="*")
    p.add_argument("--by"); p.add_argument("--force", action="store_true"); p.set_defaults(run=cmd_mapping)
    p = sub.add_parser("sync"); p.add_argument("--limit", type=int); p.add_argument("--dry-run", action="store_true"); p.set_defaults(run=cmd_sync)
    sub.add_parser("status").set_defaults(run=cmd_status)
    p = sub.add_parser("events"); p.add_argument("--status", choices=["pending", "delivered", "failed", "skipped"]); p.add_argument("--kind", choices=["party", "journal"])
    p.add_argument("--last", type=int); p.set_defaults(run=cmd_events)
    p = sub.add_parser("event"); p.add_argument("id", type=int); p.set_defaults(run=cmd_event)
    p = sub.add_parser("requeue"); p.add_argument("id", type=int); p.add_argument("--note"); p.set_defaults(run=cmd_requeue)
    p = sub.add_parser("skip"); p.add_argument("id", type=int); p.add_argument("--reason", required=True); p.set_defaults(run=cmd_skip)
    sub.add_parser("reconcile").set_defaults(run=cmd_reconcile)
    sub.add_parser("ledgers").set_defaults(run=lambda a, s: [out(f"  {k:<9} {v[2]}") for k, v in sorted(AVAILABLE.items())] and 0)
    args = parser.parse_args(argv)
    try:
        return args.run(args, config.load())
    except Setup as error:
        out(f"Not set up: {error}")
    except Unavailable as error:
        out(f"Not reachable: {error}")
    except Refused as error:
        out(f"Refused: {error}")
        return 1
    except LedgerError as error:
        out(str(error))
    return 2


if __name__ == "__main__":
    sys.exit(main())
