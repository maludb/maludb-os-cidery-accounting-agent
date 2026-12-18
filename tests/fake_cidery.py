"""A stand-in for the Cidery's outbox API (its docs/23-accounting-outbox.md), in memory, for the connector tests.
   python3 tests/fake_cidery.py PORT      token: cidacct_test"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

ROLES = [("inventory_raw_materials", "Raw materials inventory", "asset", "1410"), ("inventory_juice", "Juice inventory", "asset", "1430"),
         ("accounts_payable", "Accounts payable", "liability", "2000"), ("goods_received_not_invoiced", "Goods received not invoiced", "liability", "2050"),
         ("production_loss", "Production loss", "expense", "5300")]


def party(n, key, kind, ref, name, active=True):
    return {"id": n, "key": key, "kind": "party", "date": "2026-12-16", "currency": "USD", "amount": None, "reverses_event_id": None, "created_at": "2026-12-16T10:00:00Z",
            "payload": {"version": 1, "kind": "party", "key": key, "currency": "USD",
                        "party": {"type": kind, "ledger_record": "vendor" if kind == "supplier" else "customer", "ref": ref, "id": n, "name": name, "email": "office@example.invalid",
                                  "phone": None, "address": "1 Orchard Lane", "active": active, "deleted": False}}}


def journal(n, key, date, lines, ref="supplier:4", reverses=None):
    total = f"{sum(float(l[1]) for l in lines):.2f}"
    return {"id": n, "key": key, "kind": "journal", "date": date, "currency": "USD", "amount": total, "reverses_event_id": reverses, "created_at": "2026-12-16T10:00:00Z",
            "payload": {"version": 1, "kind": "journal", "key": key, "entry": "receipt", "date": date, "currency": "USD", "premises": {"id": 1, "name": "Main Warehouse"},
                        "party": {"type": "supplier", "ref": ref, "id": 4, "name": "Hill Farm"}, "reference": "PO-00009", "description": f"Test {key}", "total": total,
                        "lines": [{"role": r, "debit": d, "credit": c, "memo": f"{r} line"} for r, d, c in lines]}}


EVENTS = [party(1, "supplier:4:v1", "supplier", "supplier:4", "Hill Farm"),
          party(2, "customer:7:v1", "customer", "customer:7", "The Tap Room"),
          journal(3, "goods_receipt:15", "2026-12-16", [("inventory_raw_materials", "100.25", "0.00"), ("inventory_juice", "24.75", "0.00"), ("goods_received_not_invoiced", "0.00", "125.00")]),
          journal(4, "test:payable", "2026-12-16", [("inventory_juice", "10.00", "0.00"), ("accounts_payable", "0.00", "10.00")]),
          journal(5, "test:closed", "2025-06-30", [("production_loss", "5.00", "0.00"), ("inventory_juice", "0.00", "5.00")]),
          party(6, "supplier:4:v2", "supplier", "supplier:4", "Hill Farm Ltd"),
          journal(7, "test:payable:reversal", "2026-12-17", [("accounts_payable", "10.00", "0.00"), ("inventory_juice", "0.00", "10.00")], reverses=4)]
for e in EVENTS:
    e["delivery"] = {"status": "pending", "attempts": 0, "last_attempt_at": None, "last_error": None, "ledger": None, "record_type": None, "record_id": None, "url": None, "delivered_at": None, "note": None}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def answer(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def handle_any(self):
        if self.headers.get("Authorization") != "Bearer cidacct_test":
            return self.answer(401, {"error": {"code": "unauthorized", "message": "A valid accounting token is required."}})
        url = urlparse(self.path); q = parse_qs(url.query); path = url.path.replace("/api/v1/accounting", "")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if path == "/whoami":
            counts = {s: sum(1 for e in EVENTS if e["delivery"]["status"] == s) for s in ("pending", "delivered", "failed", "skipped")}
            return self.answer(200, {"application": "cidery", "client": "Test Cidery", "token": {"id": 1, "label": "test"}, "currency": "USD", "timezone": "America/New_York", "payload_version": 1, "outbox": {"counts": counts}})
        if path == "/roles":
            used = {l["role"] for e in EVENTS if e["kind"] == "journal" for l in e["payload"]["lines"]}
            return self.answer(200, {"roles": [{"role": r, "name": n, "account_type": t, "is_inventory": r.startswith("inventory"), "suggested_code": c, "description": "", "used": r in used} for r, n, t, c in ROLES], "item_classes": []})
        if path == "/events":
            rows = [e for e in EVENTS if e["id"] > int(q.get("after", ["0"])[0]) and (not q.get("status") or e["delivery"]["status"] == q["status"][0]) and (not q.get("kind") or e["kind"] == q["kind"][0])]
            limit = int(q.get("limit", ["100"])[0])
            return self.answer(200, {"events": rows[:limit], "next_after": rows[limit - 1]["id"] if len(rows) > limit else None})
        m = re.match(r"^/events/(\d+)(?:/(\w+))?$", path)
        event = next((e for e in EVENTS if m and e["id"] == int(m.group(1))), None)
        if event is None:
            return self.answer(404, {"error": {"code": "not_found", "message": "There is no such event."}})
        d, verb = event["delivery"], m.group(2)
        if verb == "delivered":
            if d["status"] == "delivered" and d["record_id"] != body["record_id"]:
                return self.answer(409, {"error": {"code": "already_delivered", "message": "already delivered"}})
            d.update(status="delivered", ledger=body["ledger"], record_id=body["record_id"], record_type=body.get("record_type"), url=body.get("url"), attempts=d["attempts"] + 1)
        elif verb == "failed":
            d.update(status="failed" if body.get("final") else "pending", last_error=body["error"], attempts=d["attempts"] + 1)
        elif verb == "requeue":
            d.update(status="pending", note=body.get("note"))
        elif verb == "skip":
            d.update(status="skipped", note=body["reason"])
        return self.answer(200, {"event": event})

    do_GET = do_POST = handle_any


HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
