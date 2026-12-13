"""Sends the engine's numbers to the Veero platform, so the manager's dashboard can show them.

The app never talks to the database and never holds a database key. It proves itself to the Veero
server with the site ID + the pairing code the administration sees in "Compte"; the server then
saves the numbers for that one site only.

Only numbers and events are sent - never camera images. Runs in a background thread: a slow or broken
connection never blocks detection.

The platform answers each state push with the risks the managers acknowledged ("pris en charge"): they are kept in `acks`.
Headless use (run.py): VEERO_PAIR_CODE=XXXX-XXXX-XXXX   or   VEERO_PAIR_CODES=id1=CODE1,id2=CODE2
(VEERO_SITE, or platform_url in config.yaml, tells it where your platform lives).
"""
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request

from .summary import summarize

DEFAULT_SITE = ""   # address of YOUR platform (Cloudflare / Vercel): set  platform_url:  in config.yaml, or the VEERO_SITE environment variable


class Refused(Exception):
    """The server did not accept the ID / pairing code (wrong, or the administration created a new code)."""


class Cloud:
    def __init__(self, site, codes, interval=2.0, post=None):
        self.url = (site or DEFAULT_SITE).rstrip("/")
        self.codes = codes if isinstance(codes, dict) else {None: str(codes or "").strip()}
        self.interval = interval
        self._post = post or self._http
        self.events = queue.Queue(maxsize=2000)
        self._retry = []
        self._latest = {}
        self._lock = threading.Lock()
        self._last_warn = 0.0
        self.refused = False
        self.acks = {}                  # site id -> {risk id: manager name}
        self.sent_states = 0
        self.sent_events = 0
        threading.Thread(target=self._loop, daemon=True, name="cloud").start()

    @classmethod
    def from_env(cls):
        site = os.environ.get("VEERO_SITE", "").strip() or DEFAULT_SITE
        one = os.environ.get("VEERO_PAIR_CODE", "").strip()
        many = {}
        for part in os.environ.get("VEERO_PAIR_CODES", "").split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                many[k.strip().lower()] = v.strip()
        if many:
            return cls(site, many)
        return cls(site, one) if one else None

    def _code(self, rid):
        return self.codes.get(rid) or self.codes.get(None) or ""

    # ------------------------------------------------------------------ http
    def _http(self, op, payload):
        req = urllib.request.Request(f"{self.url}/api?op={op}", data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "Veero-Desktop"})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=10).read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise Refused() from None
            raise

    def _send(self, op, rid, **extra):
        res = self._post(op, {"id": rid, "code": self._code(rid), **extra})
        self.refused = False
        return res

    def _warn(self, msg):
        if time.time() - self._last_warn > 30:
            self._last_warn = time.time()
            print(f"[cloud] {msg}", flush=True)

    # ------------------------------------------------------------------- api
    def register(self, rid, name):
        """Synchronous, so a wrong ID / code is visible right at startup."""
        try:
            self._send("d_register", rid)
            return True
        except Refused:
            self.refused = True
            print(f"[cloud] the platform refused the ID or pairing code for {rid}", flush=True)
        except Exception as e:
            print(f"[cloud] cannot reach the platform for {rid}: {e}", flush=True)
        return False

    def push_state(self, rid, name, snap):
        with self._lock:
            self._latest[rid] = (name, snap)

    def push_event(self, rid, ev):
        """ev comes from RiskEngine; sent as { type, domain, risk_type, level, zone, ref, responder, seconds, notify }."""
        try:
            self.events.put_nowait({"site_id": rid, "type": ev["type"], "domain": ev.get("domain"), "risk_type": ev.get("risk_type"),
                                    "level": ev.get("level"), "zone": ev.get("zone"), "ref": ev.get("ref"),
                                    "responder": ev.get("responder"), "seconds": ev.get("seconds"), "notify": ev.get("notify")})
        except queue.Full:
            pass

    def due(self, rid):
        """Expired / soon-expiring items of the manual register (extinguishers, lots, calibrations...). [] when unreachable."""
        try:
            return list((self._send("d_due", rid) or {}).get("due") or [])
        except Exception as e:
            self._warn(f"register deadlines not read: {e}")
            return []

    # ---------------------------------------------------------------- worker
    def _loop(self):
        last = 0.0
        while True:
            time.sleep(0.5)
            self._flush_events()
            if time.time() - last >= self.interval:
                last = time.time()
                self._flush_state()

    def _fail(self, what, e):
        if isinstance(e, Refused):
            self.refused = True
            self._warn(f"{what} not sent: the platform refused the ID or pairing code")
        else:
            self._warn(f"{what} not sent, will retry: {e}")

    def _flush_events(self):
        batch, self._retry = self._retry, []
        while len(batch) < 200:
            try:
                batch.append(self.events.get_nowait())
            except queue.Empty:
                break
        if not batch:
            return
        by = {}
        for ev in batch:
            by.setdefault(ev["site_id"], []).append(ev)
        for rid, evs in by.items():
            try:
                self._send("d_push", rid, events=[{k: v for k, v in e.items() if k != "site_id"} for e in evs])
                self.sent_events += len(evs)
            except Exception as e:
                self._retry = (self._retry + evs)[:1000]
                self._fail("events", e)

    def _flush_state(self):
        with self._lock:
            latest, self._latest = self._latest, {}
        for rid, (name, snap) in latest.items():
            try:
                res = self._send("d_push", rid, state=snap, summary=summarize(rid, name, snap))
                self.acks[rid] = {a["ref"]: a.get("by") for a in (res or {}).get("acks") or [] if a.get("ref")}
                self.sent_states += 1
            except Exception as e:
                self._fail("state", e)
