"""The MaluOS General Ledger, through its application API (that repository's docs/gl-application-api.md).

MALUOS_GL_URL    https://gl.example.com   (or http://127.0.0.1:8184 on the same server)
MALUOS_GL_TOKEN  glapp_…  minted by the ledger's admin under Settings → Applications for the application `cidery`,
                 with parties.view, documents.view, journal.write, ap.write, ar.write (the default rights)

The ledger keeps one record per external reference, so the event's key is the idempotency key as it stands."""
from urllib.parse import urlencode

from .. import config
from ..errors import Refused
from ..http import call
from .base import Ledger, Record

NEEDS = ("parties.view", "documents.view", "journal.write", "ap.write", "ar.write")
PARTY = {"supplier": ("vendors", "vendor", "remit_address", "vendor_ref"),
         "customer": ("customers", "customer", "billing_address", "customer_ref")}


class MaluOS(Ledger):
    name, title = "maluos-gl", "MaluOS General Ledger"

    def __init__(self, settings):
        super().__init__(settings)
        self.base = config.need(settings, "MALUOS_GL_URL").rstrip("/") + "/api/v1"
        self.headers = {"Authorization": "Bearer " + config.need(settings, "MALUOS_GL_TOKEN")}
        self._control = None

    def _get(self, path, **query):
        return call("GET", f"{self.base}/{path}" + ("?" + urlencode(query) if query else ""), headers=self.headers).body

    def _post(self, path, body):
        return call("POST", f"{self.base}/{path}", body, headers=self.headers).body

    def check(self):
        me = self._get("whoami")
        problems = [f"the ledger's token lacks the right {r}" for r in NEEDS if r not in me.get("rights", [])]
        warnings = []
        if me.get("drafts_only"):
            warnings.append("the token only drafts: every entry waits in the ledger for a person to post it")
        ledger = me.get("ledger", {})
        return {"name": f"{ledger.get('name', self.title)} (as the application {me.get('application')})",
                "currency": ledger.get("base_currency"), "warnings": warnings, "problems": problems}

    def accounts(self):
        return [{"code": a["code"], "name": a["name"], "type": a["type"], "control": bool(a["is_control"])}
                for a in self._get("accounts")["accounts"]]

    def upsert_party(self, payload):
        party = payload["party"]
        path, record, address, _ = PARTY[party["type"]]
        body = {"external_ref": party["ref"], "name": party["name"][:120], "archived": bool(party.get("deleted")) or not party.get("active", True)}
        for ours, theirs in (("email", "email"), ("phone", "phone"), ("address", address)):
            if (party.get(ours) or "").strip():   # an empty one here leaves the ledger's alone
                body[theirs] = party[ours].strip()
        got = self._post(path, body)[record]
        return Record(got["id"], record, got.get("url"))

    def post_journal(self, payload, accounts, premises):
        if self._control is None:
            self._control = {a["code"] for a in self.accounts() if a["control"]}
        party = payload.get("party") or {}
        lines = []
        for line in payload["lines"]:
            code = accounts[line["role"]]
            row = {"account": code, "description": (line.get("memo") or "")[:200]}
            side = "debit" if float(line["debit"]) > 0 else "credit"
            row[side] = line[side]                       # the event's own string, two decimals
            if code in self._control and party.get("type") in PARTY:   # a control account's line names its party
                row[PARTY[party["type"]][3]] = party["ref"]
            lines.append(row)
        got = self._post("journal-entries", {"external_ref": payload["key"], "entry_date": payload["date"], "currency": payload.get("currency") or "",
                                             "memo": (payload.get("description") or "")[:300], "lines": lines})["journal_entry"]
        return Record(got["id"], "journal_entry", got.get("url"))

    def reverse_journal(self, payload, original):
        got = self._post("journal-entries/reverse", {"external_ref": original["key"], "date": payload.get("date"),
                                                     "reason": (payload.get("description") or f"Reverses {original['key']}")[:500]})
        entry = got.get("reversal") or got["journal_entry"]     # a draft is voided: there is no reversing entry
        return Record(entry["id"], "journal_entry", entry.get("url"))

    def find(self, payload):
        try:
            if payload["kind"] == "party":
                path, record, _, _ = PARTY[payload["party"]["type"]]
                got = self._get(path, external_ref=payload["party"]["ref"])[record]
                return {"record_id": got["id"], "name": got["name"], "active": not got["archived"]}
            got = self._get("journal-entries", external_ref=payload["key"])["journal_entry"]
            return {"record_id": got["id"], "status": got["status"], "total": str(got.get("total_debit") or got.get("debits")), "date": str(got["entry_date"])[:10]}
        except Refused as error:
            if getattr(error, "answer", None) is not None and error.answer.status in (404, 422):
                return None
            raise
