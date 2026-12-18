"""A stand-in for the parts of NetSuite's REST API the connector uses, AS ORACLE'S DOCUMENTATION DESCRIBES THEM — it
proves the connector's logic and its request signing, not NetSuite itself.
   python3 tests/fake_netsuite.py PORT      account TSTDRV1, consumer ck/cs, token tk/ts
Checks every request's OAuth 1.0a signature (HMAC-SHA256); SuiteQL answers the chart; records live by external id;
a journal must balance, name known accounts, carry an entity on a payable/receivable line, and not fall in 2025 (closed)."""
import base64
import hashlib
import hmac
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qsl, quote, unquote, urlparse

SECRETS = {"ck": "cs", "tk": "ts"}
CHART = [("101", "1410", "Raw Materials Inventory", "OthCurrAsset"), ("102", "1430", "Juice Inventory", "OthCurrAsset"), ("201", "2000", "Accounts Payable", "AcctPay"),
         ("202", "2050", "Goods Received Not Invoiced", "OthCurrLiab"), ("301", "5300", "Production Loss", "COGS"), ("302", None, "Unnumbered Suspense", "OthAsset")]
RECORDS, NEXT, LOG = {}, [1000], []
enc = lambda v: quote(str(v), safe="-._~")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def answer(self, status, body=None, headers=None):
        raw = b"" if body is None else json.dumps(body).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(raw)

    def refuse(self, status, detail):
        self.answer(status, {"type": "error", "title": "Bad Request", "status": status, "o:errorDetails": [{"detail": detail, "o:errorCode": "TEST"}]})

    def signed(self, url):
        header = self.headers.get("Authorization", "")
        if not header.startswith("OAuth "):
            return False
        got = {k: unquote(v) for k, v in re.findall(r'(\w+)="([^"]*)"', header)}
        if got.get("realm") != "TSTDRV1" or got.get("oauth_signature_method") != "HMAC-SHA256":
            return False
        params = [(k, v) for k, v in got.items() if k.startswith("oauth_") and k != "oauth_signature"] + parse_qsl(url.query, keep_blank_values=True)
        base = "&".join([self.command, enc(f"http://{self.headers['Host']}{url.path}"), enc("&".join(f"{k}={v}" for k, v in sorted((enc(k), enc(v)) for k, v in params)))])
        key = f"{enc(SECRETS.get(got.get('oauth_consumer_key'), '?'))}&{enc(SECRETS.get(got.get('oauth_token'), '?'))}".encode()
        return hmac.compare_digest(base64.b64encode(hmac.new(key, base.encode(), hashlib.sha256).digest()).decode(), got.get("oauth_signature", ""))

    def handle_any(self):
        url = urlparse(self.path)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        if url.path == "/_log":
            return self.answer(200, {"log": LOG, "records": {f"{k[0]}/{k[1]}": v for k, v in RECORDS.items()}})
        if not self.signed(url):
            return self.answer(401, {"type": "error", "title": "Unauthorized", "status": 401, "o:errorDetails": [{"detail": "Invalid login attempt.", "o:errorCode": "INVALID_LOGIN"}]})
        LOG.append([self.command, url.path])
        if url.path == "/services/rest/query/v1/suiteql":
            if self.headers.get("Prefer") != "transient" or "FROM account" not in body.get("q", ""):
                return self.refuse(400, "Unexpected query.")
            return self.answer(200, {"items": [{"id": i, "acctnumber": n, "fullname": f, "accttype": t} for i, n, f, t in CHART], "hasMore": False})
        m = re.match(r"^/services/rest/record/v1/(vendor|customer|journalEntry)(?:/eid:([\w.-]+))?$", url.path)
        if not m:
            return self.refuse(404, "No such resource.")
        kind, ext = m.groups()
        if self.command == "GET":
            return self.answer(200, RECORDS[(kind, ext)]) if (kind, ext) in RECORDS else self.refuse(404, "The record instance does not exist.")
        if kind == "journalEntry" and self.command == "PATCH":
            if (kind, ext) not in RECORDS:
                return self.refuse(404, "The record instance does not exist.")
            RECORDS[(kind, ext)].update(body)
            return self.answer(204)
        if kind == "journalEntry":
            if self.command != "POST" or ext:
                return self.refuse(405, "Journals are made with POST.")
            ext, items = body.get("externalId"), body.get("line", {}).get("items", [])
            if (kind, ext) in RECORDS:
                return self.refuse(400, "This record already exists.")
            ids = {i: t for i, n, f, t in CHART}
            if abs(sum(float(i.get("debit") or 0) - float(i.get("credit") or 0) for i in items)) > 0.004:
                return self.refuse(400, "The amounts in a journal entry must balance.")
            if any(i["account"]["id"] not in ids for i in items):
                return self.refuse(400, "Invalid account reference.")
            if any(ids[i["account"]["id"]] in ("AcctPay", "AcctRec") and "entity" not in i for i in items):
                return self.refuse(400, "Please enter a value for Name on the payable line.")
            if body["tranDate"].startswith("2025"):
                return self.refuse(400, "The posting period for 2025 is closed.")
            NEXT[0] += 1
            RECORDS[(kind, ext)] = dict(body, id=str(NEXT[0]), approved=True)
            return self.answer(204, headers={"Location": f"http://{self.headers['Host']}/services/rest/record/v1/journalEntry/{NEXT[0]}"})
        if self.command != "PUT" or not ext:
            return self.refuse(405, "Parties are upserted with PUT …/eid:<external id>.")
        if (kind, ext) not in RECORDS:
            NEXT[0] += 1
            RECORDS[(kind, ext)] = {"id": str(NEXT[0])}
        RECORDS[(kind, ext)].update(body)
        return self.answer(204)

    do_GET = do_POST = do_PUT = do_PATCH = handle_any


HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
