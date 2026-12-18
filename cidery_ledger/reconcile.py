"""Is what the Cidery says it sent really in the ledger, as sent? Reads only.

For every delivered event: the ledger still has the record; a journal is posted, on the event's date, for the event's
amount (a reversed entry is right only when its reversal event was delivered too); a party carries the newest name and
state. Then, per account, the net of everything delivered — what the Cidery has put there — for a person to hold
against the ledger's own balance and the Cidery's inventory valuation."""
from decimal import Decimal


def run(outbox, ledger, mapping):
    findings, totals, checked = [], {}, 0
    events = list(outbox.events(status="delivered"))
    newest_party = {}
    reversed_keys = set()
    by_id = {e["id"]: e for e in events}
    for event in events:
        if event["kind"] == "party":
            newest_party[event["payload"]["party"]["ref"]] = event
        elif event.get("reverses_event_id") in by_id:
            reversed_keys.add(by_id[event["reverses_event_id"]]["key"])
    for event in events:
        payload, key = event["payload"], event["key"]
        if event["delivery"]["ledger"] != ledger.name:
            findings.append((key, f"was delivered to {event['delivery']['ledger']}, not {ledger.name}: not checked"))
            continue
        if event["kind"] == "party":
            if newest_party[payload["party"]["ref"]] is not event:
                continue
            found = ledger.find(payload)
            checked += 1
            party = payload["party"]
            if found is None:
                findings.append((key, f"the ledger has no {party['ledger_record']} for {party['ref']} ({party['name']})"))
                continue
            theirs, ours = (found["name"] or "").strip(), party["name"].strip()
            if theirs != ours and not (len(theirs) >= 80 and ours.startswith(theirs)):     # a ledger may keep a shorter name
                findings.append((key, f"the ledger calls it '{theirs}'; the Cidery '{ours}'"))
            wanted = bool(party.get("active")) and not party.get("deleted")
            if bool(found["active"]) != wanted:
                findings.append((key, f"the ledger has it {'active' if found['active'] else 'inactive'}; the Cidery {'active' if wanted else 'inactive'}"))
            continue
        if event.get("reverses_event_id"):
            continue                                    # checked through the entry it reverses
        found = ledger.find(payload)
        checked += 1
        if found is None:
            findings.append((key, f"the ledger has no entry for it (it was recorded as {event['delivery']['record_type']} {event['delivery']['record_id']})"))
            continue
        expected = "reversed" if key in reversed_keys else "posted"
        if found["status"] != expected:
            findings.append((key, f"the ledger's entry {found['record_id']} is {found['status']}; it should be {expected}"))
        if Decimal(found["total"]) != Decimal(event["amount"]):
            findings.append((key, f"the ledger's entry {found['record_id']} totals {found['total']}; the event {event['amount']}"))
        if found["date"] != payload["date"]:
            findings.append((key, f"the ledger's entry {found['record_id']} is dated {found['date']}; the event {payload['date']}"))
        if expected == "posted" and found["status"] == "posted":
            for line in payload["lines"]:
                code = (mapping["accounts"].get(line["role"]) or {}).get("account") or f"({line['role']}: unmapped)"
                totals[code] = totals.get(code, Decimal(0)) + Decimal(line["debit"]) - Decimal(line["credit"])
    waiting = {s: len(list(outbox.events(status=s))) for s in ("pending", "failed", "skipped")}
    return {"checked": checked, "findings": findings, "totals": totals, "waiting": waiting}
