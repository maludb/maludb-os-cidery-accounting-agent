"""No API at all: files a bookkeeper imports into whatever ledger the company keeps (or hands to its accountant).

EXPORT_DIR    where the files go (default: <the settings directory>/export)
EXPORT_CHART  optional: a CSV of the ledger's chart (code,name,type) so the mapping can be checked against it

journals.csv  one row per line of each entry:   key,date,reference,description,account,debit,credit,memo,party,currency
parties.csv   one row per vendor/customer as it now stands (rewritten whole):   ref,record,name,email,phone,address,active
exported.json what has been written, so an event sent twice is written once."""
import csv
import json
from pathlib import Path

from .. import config
from ..errors import Refused
from .base import Ledger, Record


class JournalExport(Ledger):
    name, title = "journal-export", "Journal export (files)"

    def __init__(self, settings):
        super().__init__(settings)
        self.dir = Path(settings.get("EXPORT_DIR") or config.home() / "export")
        self.chart = settings.get("EXPORT_CHART", "").strip()

    def _state(self):
        path = self.dir / "exported.json"
        return json.loads(path.read_text()) if path.exists() else {"journals": {}, "parties": {}}

    def _save(self, state):
        self.dir.mkdir(parents=True, exist_ok=True)
        temporary = self.dir / "exported.json.tmp"
        temporary.write_text(json.dumps(state, indent=1, sort_keys=True))
        temporary.replace(self.dir / "exported.json")

    def check(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        return {"name": f"files in {self.dir}", "currency": None, "problems": [],
                "warnings": ["nothing reaches a ledger until someone imports journals.csv; reconciling checks only the files"]}

    def accounts(self):
        if not self.chart:
            return []
        with open(self.chart, newline="") as handle:
            return [{"code": r["code"].strip(), "name": r.get("name", "").strip(), "type": (r.get("type") or "").strip().lower() or None, "control": False}
                    for r in csv.DictReader(handle) if r.get("code", "").strip()]

    def upsert_party(self, payload):
        party, state = payload["party"], self._state()
        state["parties"][party["ref"]] = {"record": party["ledger_record"], "name": party["name"], "email": party.get("email") or "", "phone": party.get("phone") or "",
                                          "address": party.get("address") or "", "active": bool(party.get("active")) and not party.get("deleted")}
        self._save(state)
        with open(self.dir / "parties.csv", "w", newline="") as handle:
            out = csv.writer(handle)
            out.writerow(["ref", "record", "name", "email", "phone", "address", "active"])
            for ref in sorted(state["parties"]):
                p = state["parties"][ref]
                out.writerow([ref, p["record"], p["name"], p["email"], p["phone"], p["address"], "yes" if p["active"] else "no"])
        return Record(party["ref"], party["ledger_record"], None)

    def _write(self, state, key, payload, rows):
        new = not (self.dir / "journals.csv").exists()
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / "journals.csv", "a", newline="") as handle:
            out = csv.writer(handle)
            if new:
                out.writerow(["key", "date", "reference", "description", "account", "debit", "credit", "memo", "party", "currency"])
            out.writerows(rows)
        state["journals"][key] = {"date": payload["date"], "total": payload.get("total"), "status": "posted", "lines": [r[4:7] for r in rows]}
        self._save(state)
        return Record(key, "journal", None)

    def post_journal(self, payload, accounts, premises):
        state, key = self._state(), payload["key"]
        if key in state["journals"]:
            return Record(key, "journal", None)
        party = (payload.get("party") or {}).get("ref", "")
        return self._write(state, key, payload, [[key, payload["date"], payload.get("reference") or "", payload.get("description") or "", accounts[l["role"]],
                                                  l["debit"], l["credit"], l.get("memo") or "", party, payload.get("currency") or ""] for l in payload["lines"]])

    def reverse_journal(self, payload, original):
        state, key = self._state(), payload["key"]
        if key in state["journals"]:
            return Record(key, "journal", None)
        was = state["journals"].get(original["key"])
        if was is None:
            raise Refused(f"{original['key']} was never exported, so there is nothing to reverse.")
        rows = [[key, payload.get("date") or was["date"], original["key"], payload.get("description") or f"Reverses {original['key']}", account, credit, debit, "", "", payload.get("currency") or ""]
                for account, debit, credit in was["lines"]]
        payload = dict(payload, date=payload.get("date") or was["date"], total=was["total"])
        record = self._write(state, key, payload, rows)
        state["journals"][original["key"]]["status"] = "reversed"
        self._save(state)
        return record

    def find(self, payload):
        state = self._state()
        if payload["kind"] == "party":
            got = state["parties"].get(payload["party"]["ref"])
            return None if got is None else {"record_id": payload["party"]["ref"], "name": got["name"], "active": got["active"]}
        got = state["journals"].get(payload["key"])
        return None if got is None else {"record_id": payload["key"], "status": got["status"], "total": str(got["total"]), "date": got["date"]}
