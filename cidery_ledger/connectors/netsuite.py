"""Oracle NetSuite, through SuiteTalk REST (the record API and SuiteQL) with token-based authentication (OAuth 1.0a,
HMAC-SHA256). WRITTEN FROM ORACLE'S DOCUMENTATION AND PROVEN ONLY AGAINST tests/fake_netsuite.py — run
`cidery-ledger check` and a `sync --limit 1` against a NetSuite SANDBOX before production (docs/netsuite.md).

NETSUITE_ACCOUNT          1234567 or 1234567_SB1 (the realm; the host is derived from it)
NETSUITE_CONSUMER_KEY     the integration record's
NETSUITE_CONSUMER_SECRET
NETSUITE_TOKEN_ID         an access token for a role that may make journal entries, vendors and customers, and run SuiteQL
NETSUITE_TOKEN_SECRET
NETSUITE_SUBSIDIARY       optional: the internal id of the subsidiary (OneWorld accounts need one; the mapping's
                          premises section overrides it per Cidery premises, and adds location / department / class)
NETSUITE_CURRENCY         optional: the ISO code of that subsidiary's currency; when set, an event in another is refused
NETSUITE_URL              optional: overrides the derived https://<account>.suitetalk.api.netsuite.com

What it makes: journalEntry, vendor, customer — each with an externalId (`cidery-goods_receipt-15`,
`cidery-supplier-4`), which is how a second send finds the first. Never an item receipt, an inventory adjustment or an
item: NetSuite's inventory is not used for what the Cidery holds."""
import base64
import hashlib
import hmac
import secrets
import time
from urllib.parse import quote, urlencode

from .. import config
from ..errors import Refused
from ..http import call
from .base import Ledger, Record

# NetSuite's account types, as the five the roles use.
TYPES = {"Bank": "asset", "AcctRec": "asset", "OthCurrAsset": "asset", "FixedAsset": "asset", "OthAsset": "asset", "DeferExpense": "asset", "UnbilledRec": "asset",
         "AcctPay": "liability", "CredCard": "liability", "OthCurrLiab": "liability", "LongTermLiab": "liability", "DeferRevenue": "liability",
         "Equity": "equity", "Income": "income", "OthIncome": "income", "COGS": "expense", "Expense": "expense", "OthExpense": "expense"}
PARTY = {"supplier": "vendor", "customer": "customer"}


def external_id(ref):
    return "cidery-" + ref.replace(":", "-")


def _enc(value):
    return quote(str(value), safe="-._~")


def authorization(method, url, query, account, consumer_key, consumer_secret, token_id, token_secret, nonce=None, timestamp=None):
    """The OAuth 1.0a Authorization header for one request (RFC 5849 §3.4, HMAC-SHA256)."""
    oauth = {"oauth_consumer_key": consumer_key, "oauth_token": token_id, "oauth_signature_method": "HMAC-SHA256",
             "oauth_timestamp": str(timestamp or int(time.time())), "oauth_nonce": nonce or secrets.token_hex(12), "oauth_version": "1.0"}
    pairs = sorted((_enc(k), _enc(v)) for k, v in list(oauth.items()) + list((query or {}).items()))
    base = "&".join([method.upper(), _enc(url), _enc("&".join(f"{k}={v}" for k, v in pairs))])
    key = f"{_enc(consumer_secret)}&{_enc(token_secret)}".encode()
    oauth["oauth_signature"] = base64.b64encode(hmac.new(key, base.encode(), hashlib.sha256).digest()).decode()
    return f'OAuth realm="{account}", ' + ", ".join(f'{k}="{_enc(v)}"' for k, v in oauth.items())


class NetSuite(Ledger):
    name, title = "netsuite", "Oracle NetSuite"

    def __init__(self, settings):
        super().__init__(settings)
        self.account = config.need(settings, "NETSUITE_ACCOUNT").upper().replace("-", "_")
        self.keys = [config.need(settings, k) for k in ("NETSUITE_CONSUMER_KEY", "NETSUITE_CONSUMER_SECRET", "NETSUITE_TOKEN_ID", "NETSUITE_TOKEN_SECRET")]
        self.host = (settings.get("NETSUITE_URL") or f"https://{self.account.lower().replace('_', '-')}.suitetalk.api.netsuite.com").rstrip("/")
        self.subsidiary = settings.get("NETSUITE_SUBSIDIARY", "").strip()
        self.currency = settings.get("NETSUITE_CURRENCY", "").strip().upper()
        self._accounts = None
        self._ids = {}

    def _call(self, method, path, body=None, query=None, headers=None, **kw):
        url = self.host + path
        sent = {"Authorization": authorization(method, url, query, self.account, *self.keys)}
        sent.update(headers or {})
        return call(method, url + ("?" + urlencode(query) if query else ""), body, headers=sent, **kw)

    def _suiteql(self, q):
        rows, offset = [], 0
        while True:
            page = self._call("POST", "/services/rest/query/v1/suiteql", {"q": q}, {"limit": "1000", "offset": str(offset)}, {"Prefer": "transient"}).body
            rows += page.get("items", [])
            if not page.get("hasMore"):
                return rows
            offset += 1000

    def _record(self, kind, ext, query=None):
        """The record with this external id, or None."""
        try:
            return self._call("GET", f"/services/rest/record/v1/{kind}/eid:{ext}", query=query).body
        except Refused as error:
            if getattr(error, "answer", None) is not None and error.answer.status == 404:
                return None
            raise

    def _chart(self):
        if self._accounts is None:
            self._accounts = self._suiteql("SELECT id, acctnumber, fullname, accttype FROM account WHERE isinactive = 'F' ORDER BY acctnumber")
        return self._accounts

    def check(self):
        chart = self._chart()
        warnings = [] if self.subsidiary else ["NETSUITE_SUBSIDIARY is not set: a OneWorld account refuses a transaction without a subsidiary"]
        if any(not a.get("acctnumber") for a in chart):
            warnings.append("some accounts have no number; the mapping names those as id:<internal id>")
        return {"name": f"NetSuite account {self.account} ({len(chart)} accounts)", "currency": self.currency or None, "warnings": warnings, "problems": []}

    def accounts(self):
        return [{"code": a.get("acctnumber") or f"id:{a['id']}", "name": a.get("fullname") or "", "type": TYPES.get(a.get("accttype")),
                 "control": a.get("accttype") in ("AcctRec", "AcctPay")} for a in self._chart()]

    def _dimensions(self, premises):
        subsidiary = str(premises.get("subsidiary") or self.subsidiary or "")
        return subsidiary, {k: {"id": str(premises[k])} for k in ("location", "department", "class") if premises.get(k)}

    def upsert_party(self, payload):
        party = payload["party"]
        kind, ext = PARTY[party["type"]], external_id(party["ref"])
        body = {"externalId": ext, "companyName": party["name"][:83], "isPerson": False, "isInactive": bool(party.get("deleted")) or not party.get("active", True)}
        for field in ("email", "phone"):
            if (party.get(field) or "").strip():
                body[field] = party[field].strip()
        existing = self._record(kind, ext, {"fields": "id"})
        if existing is None and self.subsidiary:     # a party's subsidiary is set when it is made and not changed after
            body["subsidiary"] = {"id": self.subsidiary}
        self._call("PUT", f"/services/rest/record/v1/{kind}/eid:{ext}", body)      # upsert by external id
        record_id = (existing or self._record(kind, ext, {"fields": "id"}) or {}).get("id")
        if record_id is None:
            raise Refused(f"NetSuite took the {kind} {ext} but does not show it.")
        self._ids[(kind, ext)] = str(record_id)
        return Record(record_id, kind, self._link(kind, record_id))

    def _entity(self, party):
        kind, ext = PARTY[party["type"]], external_id(party["ref"])
        if (kind, ext) not in self._ids:
            got = self._record(kind, ext, {"fields": "id"})
            if got is None:
                raise Refused(f"NetSuite has no {kind} {ext} for the line that needs it.")
            self._ids[(kind, ext)] = str(got["id"])
        return {"id": self._ids[(kind, ext)]}

    def post_journal(self, payload, accounts, premises):
        ext = external_id(payload["key"])
        existing = self._record("journalEntry", ext, {"fields": "id"})
        if existing is not None:
            return Record(existing["id"], "journalEntry", self._link("journalEntry", existing["id"]))
        if self.currency and (payload.get("currency") or self.currency).upper() != self.currency:
            raise Refused(f"The event is in {payload['currency']}; this NetSuite subsidiary keeps {self.currency}.")
        by_code = {(a.get("acctnumber") or f"id:{a['id']}"): a for a in self._chart()}
        subsidiary, dimensions = self._dimensions(premises)
        party, items = payload.get("party") or {}, []
        for line in payload["lines"]:
            account = by_code.get(accounts[line["role"]])
            if account is None:
                raise Refused(f"NetSuite has no active account {accounts[line['role']]} (the mapping's for {line['role']}).")
            side = "debit" if float(line["debit"]) > 0 else "credit"
            row = {"account": {"id": str(account["id"])}, side: float(line[side]), "memo": (line.get("memo") or "")[:999]}
            row.update(dimensions)
            if account.get("accttype") in ("AcctRec", "AcctPay") and party.get("type") in PARTY:
                row["entity"] = self._entity(party)
            items.append(row)
        body = {"externalId": ext, "tranDate": payload["date"], "memo": (payload.get("description") or "")[:999], "line": {"items": items}}
        if subsidiary:
            body["subsidiary"] = {"id": subsidiary}
        answer = self._call("POST", "/services/rest/record/v1/journalEntry", body)
        location = next((v for k, v in answer.headers.items() if k.lower() == "location"), "")
        record_id = location.rstrip("/").rsplit("/", 1)[-1] if location else (self._record("journalEntry", ext, {"fields": "id"}) or {}).get("id")
        if not record_id:
            raise Refused(f"NetSuite took the journal {ext} but does not show it.")
        return Record(record_id, "journalEntry", self._link("journalEntry", record_id))

    def reverse_journal(self, payload, original):
        """NetSuite reverses an entry itself when it is given a reversal date."""
        ext = external_id(original["key"])
        existing = self._record("journalEntry", ext, {"fields": "id,reversalDate"})
        if existing is None:
            raise Refused(f"NetSuite has no journal {ext} to reverse.")
        if not existing.get("reversalDate"):
            self._call("PATCH", f"/services/rest/record/v1/journalEntry/eid:{ext}", {"reversalDate": payload.get("date") or original["date"]})
        return Record(existing["id"], "journalEntry", self._link("journalEntry", existing["id"]))

    def find(self, payload):
        if payload["kind"] == "party":
            kind = PARTY[payload["party"]["type"]]
            got = self._record(kind, external_id(payload["party"]["ref"]))
            return None if got is None else {"record_id": got["id"], "name": got.get("companyName") or got.get("entityId"), "active": not got.get("isInactive")}
        got = self._record("journalEntry", external_id(payload["key"]), {"expandSubResources": "true"})
        if got is None:
            return None
        total = sum(float(i.get("debit") or 0) for i in (got.get("line") or {}).get("items", []))
        status = "reversed" if got.get("reversalDate") else ("draft" if got.get("approved") is False else "posted")
        return {"record_id": got["id"], "status": status, "total": f"{total:.2f}", "date": str(got.get("tranDate"))[:10]}

    def _link(self, kind, record_id):
        if "suitetalk.api.netsuite.com" not in self.host:
            return None
        page = {"journalEntry": "accounting/transactions/journal.nl", "vendor": "common/entity/vendor.nl", "customer": "common/entity/custjob.nl"}[kind]
        return f"{self.host.replace('.suitetalk.api.', '.app.')}/app/{page}?id={record_id}"
