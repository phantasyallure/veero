"""Tiny stand-in for the Veero server's app endpoints (d_register / d_push), to test the Windows app without internet.
Mirrors the real rules: the ID + pairing code must match, a wrong code is 401, and writes go only to that site."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class FakeSite:
    def __init__(self, codes=None):
        self.codes = codes or {}          # site id -> {"name": ..., "code": ...}
        self.acks, self.due = [], []      # what the platform answers: acknowledged risks / register items due
        self.state, self.events, self.requests = {}, [], []
        self.raw_events = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                op = parse_qs(urlparse(self.path).query).get("op", [""])[0]
                b = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                fake.requests.append((op, b, dict(self.headers)))
                rec = fake.codes.get(str(b.get("id", "")).lower())
                norm = lambda c: "".join(ch for ch in str(c).upper() if ch.isalnum())
                if not rec or norm(b.get("code")) != norm(rec["code"]):
                    return self._send(401, {"error": "bad_pairing"})
                if op == "d_register":
                    return self._send(200, {"ok": True, "name": rec["name"]})
                if op == "d_push":
                    rid = b["id"].lower()
                    if isinstance(b.get("state"), dict):
                        fake.state[rid] = {"state": b["state"], "summary": b.get("summary", {})}
                    for e in b.get("events") or []:
                        fake.raw_events.append(e)
                        fake.events.append({**e, "site_id": rid})
                    return self._send(200, {"ok": True, "acks": fake.acks if (b.get("state") or {}).get("risks") else []})
                if op == "d_due":
                    return self._send(200, {"ok": True, "due": fake.due})
                self._send(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
