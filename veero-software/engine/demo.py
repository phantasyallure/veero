"""Site simulator so the whole system can be tried without a camera (python run.py --demo).
It produces the same detections a camera would, then lets a simulated manager take some risks in charge."""
import random

SIGNAL = {   # built-in rules: what the camera would see
    "restricted": [{"cls": "person", "ar": 0.4}],
    "fall": [{"cls": "person", "ar": 1.7}],
    "vehicle": [{"cls": "person", "ar": 0.4}, {"cls": "truck", "ar": 1.6, "dx": 0.05}],
    "exit_blocked": [{"cls": "chair", "ar": 1.0}],
    "foreign": [{"cls": "bottle", "ar": 0.5}],
}


class Sim:
    def __init__(self, engine, seed=7, activity=1.0):
        self.rng = random.Random(seed)
        self.e = engine
        self.t = 0.0
        self.activity = activity
        self.episodes = []                 # {"zone", "type", "until"}

    def step(self, dt=1.0):
        self.t += dt
        self.episodes = [e for e in self.episodes if e["until"] > self.t]
        busy = {(e["zone"].id, e["type"]) for e in self.episodes}
        if len(self.episodes) < 3 and self.rng.random() < 0.06 * self.activity * dt:
            z = self.rng.choice(self.e.zones)
            if z.watch:
                typ = self.rng.choice(z.watch)
                if (z.id, typ) not in busy:
                    self.episodes.append({"zone": z, "type": typ, "until": self.t + self.rng.uniform(40, 220)})

    def detections(self):
        out = []
        for ep in self.episodes:
            cx, cy = ep["zone"].center
            for s in SIGNAL.get(ep["type"]) or [{"cls": "risk:" + ep["type"], "ar": 1.0}]:
                x = cx + s.get("dx", 0)
                w, h = 0.05 * s["ar"] ** 0.5, 0.1 / s["ar"] ** 0.5
                out.append({"cls": s["cls"], "label": s["cls"], "conf": 0.9, "ar": s["ar"], "box": (x - w / 2, cy - h / 2, x + w / 2, cy + h / 2)})
        return out

    def react(self, engine):
        """A simulated manager takes about half of the open risks in charge after a while."""
        who = {"hse": "Responsable HSE", "quality": "Responsable Qualité"}
        acks = {}
        for t in engine.tracks.values():
            if t.opened is not None and t.ack_by is None and engine.now - t.opened > 15 and self.rng.random() < 0.05:
                acks[t.id] = who[t.domain]
        if acks:
            engine.set_acks(acks)
