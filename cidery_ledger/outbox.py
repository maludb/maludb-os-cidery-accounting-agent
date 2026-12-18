"""The Cidery's side: its accounting outbox API (the Cidery's docs/23-accounting-outbox.md)."""
from urllib.parse import urlencode

from . import config
from .http import call

PAYLOAD_VERSION = 1


class Outbox:
    def __init__(self, settings):
        self.base = config.need(settings, "CIDERY_URL").rstrip("/") + "/api/v1/accounting"
        self.headers = {"Authorization": "Bearer " + config.need(settings, "CIDERY_TOKEN")}

    def _get(self, path, **query):
        query = {k: v for k, v in query.items() if v not in (None, "")}
        return call("GET", self.base + path + ("?" + urlencode(query) if query else ""), headers=self.headers).body

    def _post(self, path, body):
        return call("POST", self.base + path, body, headers=self.headers).body

    def whoami(self):
        return self._get("/whoami")

    def roles(self):
        return self._get("/roles")

    def events(self, status=None, kind=None, after=0, limit=200):
        """Every matching event, oldest first, however many pages it takes."""
        while True:
            page = self._get("/events", status=status, kind=kind, after=after, limit=limit)
            yield from page["events"]
            if not page.get("next_after"):
                return
            after = page["next_after"]

    def event(self, event_id):
        return self._get(f"/events/{int(event_id)}")["event"]

    def delivered(self, event_id, ledger, record):
        return self._post(f"/events/{int(event_id)}/delivered", {"ledger": ledger, "record_id": str(record.record_id),
                                                                 "record_type": record.record_type, "url": record.url})

    def failed(self, event_id, error, final):
        return self._post(f"/events/{int(event_id)}/failed", {"error": str(error)[:1000], "final": bool(final)})

    def requeue(self, event_id, note=None):
        return self._post(f"/events/{int(event_id)}/requeue", {"note": note} if note else {})

    def skip(self, event_id, reason):
        return self._post(f"/events/{int(event_id)}/skip", {"reason": reason})
