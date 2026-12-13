"""Register reminders: expired or soon-to-expire items (extinguishers, lots, calibrations, certificates) -> Telegram.
The items are typed by hand in the platform (Registre). The software only reads them (d_due) and tells the right manager once a day."""
import threading
import time

from .notifier import format_due


class Reminders:
    def __init__(self, cloud, notifier, rid, lang="fr", every=6 * 3600, clock=time.time):
        self.cloud, self.notifier, self.rid, self.lang, self.every, self.clock = cloud, notifier, rid, lang, every, clock
        self.sent = set()               # (day, item id) already announced today
        self.stop_ev = threading.Event()
        self._thread = None

    def check(self):
        """One pass. Returns the number of messages sent."""
        day = time.strftime("%Y-%m-%d", time.localtime(self.clock()))
        self.sent = {k for k in self.sent if k[0] == day}
        n = 0
        for item in self.cloud.due(self.rid):
            key = (day, item.get("id") or item.get("name"))
            if key in self.sent:
                continue
            self.sent.add(key)
            self.notifier.say(item.get("domain") if item.get("domain") in ("hse", "quality") else "admin", format_due(item, self.lang))
            n += 1
        return n

    def start(self):
        def loop():
            self.stop_ev.wait(20)        # let the connection settle first
            while not self.stop_ev.is_set():
                try:
                    self.check()
                except Exception as e:
                    print(f"[reminders] {e}", flush=True)
                self.stop_ev.wait(self.every)
        self._thread = threading.Thread(target=loop, daemon=True, name="reminders")
        self._thread.start()

    def stop(self):
        self.stop_ev.set()
