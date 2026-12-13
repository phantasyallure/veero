"""SQLite event log (local history, reports). One row per detected / resolved / escalated event."""
import sqlite3
import threading
import time


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        # table risk_events (an older "events" table in the same file is left alone)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS risk_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                wall REAL, type TEXT, domain TEXT, risk_type TEXT, level TEXT,
                zone TEXT, responder TEXT, seconds REAL, notify TEXT, ref TEXT)"""
        )
        self.db.commit()

    def add(self, ev):
        with self.lock:
            self.db.execute(
                "INSERT INTO risk_events(wall,type,domain,risk_type,level,zone,responder,seconds,notify,ref) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (time.time(), ev["type"], ev.get("domain"), ev.get("risk_type"), ev.get("level"), ev.get("zone"),
                 ev.get("responder"), ev.get("seconds"), ev.get("notify"), ev.get("ref")),
            )
            self.db.commit()

    def since(self, wall):
        cols = ("wall", "type", "domain", "risk_type", "level", "zone", "responder", "seconds")
        with self.lock:
            cur = self.db.execute(f"SELECT {','.join(cols)} FROM risk_events WHERE wall>=? ORDER BY wall", (wall,))
            return [dict(zip(cols, r)) for r in cur.fetchall()]
