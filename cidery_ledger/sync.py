"""One pass over the outbox: every pending event, oldest first, into the ledger; the ledger's answer written back.

- A party event is sent as it is. A journal needs the approved mapping; without it the journal is HELD (left pending,
  nothing recorded against it) and the parties still go.
- The ledger refusing an event is final for that event: it is marked failed with the ledger's own sentence and waits
  for a decision (the agent's ledger-exceptions skill). The pass goes on — except that a journal naming a party whose
  own event failed is held, so nothing is posted against a vendor the ledger does not have.
- The ledger (or the Cidery) not answering stops the pass; the attempt is counted and the event stays pending.
Nothing here computes or changes an amount."""
from . import mapping as mapping_
from .errors import Refused, Setup, Unavailable
from .outbox import PAYLOAD_VERSION


class Result:
    def __init__(self):
        self.delivered, self.failed, self.held, self.stopped = [], [], [], None

    @property
    def clean(self):
        return not self.failed and not self.held and self.stopped is None


def _send(outbox, ledger, mapping, event):
    payload = event["payload"]
    if event["kind"] == "party":
        return ledger.upsert_party(payload)
    if event.get("reverses_event_id"):
        original = outbox.event(event["reverses_event_id"])
        state = original["delivery"]["status"]
        if state != "delivered":
            raise Setup(f"it reverses {original['key']}, which is {state}: decide the two together")
        return ledger.reverse_journal(payload, original["payload"])
    accounts, premises = mapping_.resolve(mapping, payload)
    return ledger.post_journal(payload, accounts, premises)


def run(outbox, ledger, mapping, limit=None, dry_run=False, say=lambda line: None):
    result = Result()
    # A party the ledger refused holds every document that names it, in this pass and the next.
    blocked = {e["payload"]["party"]["ref"]: e["key"] for e in outbox.events(status="failed", kind="party")}
    done = 0
    for event in outbox.events(status="pending"):
        if limit is not None and done >= limit:
            break
        payload, key = event["payload"], event["key"]
        ref = (payload.get("party") or {}).get("ref")
        if payload.get("version", 1) > PAYLOAD_VERSION:
            result.held.append((event, f"its payload is version {payload['version']}; this agent reads {PAYLOAD_VERSION} — update the agent"))
            continue
        if event["kind"] == "journal" and ref in blocked:
            result.held.append((event, f"its party's event {blocked[ref]} failed"))
            continue
        if event["kind"] == "party":
            blocked.pop(ref, None)          # a newer event for the same party gets its own try
        if dry_run:
            try:
                if event["kind"] == "journal" and not event.get("reverses_event_id"):
                    mapping_.resolve(mapping, payload)
                say(f"would send  {key}  {event['amount'] or ''}".rstrip())
                result.delivered.append((event, None))
            except Setup as error:
                result.held.append((event, str(error)))
            done += 1
            continue
        try:
            record = _send(outbox, ledger, mapping, event)
            outbox.delivered(event["id"], ledger.name, record)
            result.delivered.append((event, record))
            say(f"delivered   {key}  -> {record.record_type} {record.record_id}")
        except Setup as error:
            result.held.append((event, str(error)))
        except Refused as error:
            outbox.failed(event["id"], error, final=True)
            result.failed.append((event, str(error)))
            say(f"FAILED      {key}  {error}")
            if event["kind"] == "party":
                blocked[ref] = key
        except Unavailable as error:
            try:
                outbox.failed(event["id"], error, final=False)
            except (Unavailable, Refused):
                pass
            result.stopped = f"{key}: {error}"
            break
        done += 1
    return result
