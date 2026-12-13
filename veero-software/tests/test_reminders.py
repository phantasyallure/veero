"""Register reminders: tell the right manager once a day about expired / soon-to-expire items."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.reminders import Reminders  # noqa: E402


class FakeCloud:
    def __init__(self, items):
        self.items = items

    def due(self, rid):
        return self.items


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def say(self, who, text):
        self.sent.append((who, text))


def test_each_item_is_announced_once_per_day_to_its_own_manager():
    items = [{"id": "a1", "name": "Extincteur 12", "domain": "hse", "days": -3}, {"id": "a2", "name": "Sonde S1", "domain": "quality", "days": 4},
             {"id": "a3", "name": "Autre", "domain": "weird", "days": 1}]
    now = [time.mktime((2026, 11, 20, 8, 0, 0, 0, 0, -1))]
    n = FakeNotifier()
    r = Reminders(FakeCloud(items), n, "u1", "fr", clock=lambda: now[0])
    assert r.check() == 3 and [w for w, _ in n.sent] == ["hse", "quality", "admin"]
    assert "expiré depuis 3 j" in n.sent[0][1] and "expire dans 4 j" in n.sent[1][1]
    assert r.check() == 0                                       # same day: nothing again
    now[0] += 86400
    assert r.check() == 3                                       # next day: reminded again
