"""Camera frame -> detections for the RiskEngine.

Several detectors can run on the same frame:
  * the general model (yolo11n.pt, shipped with the app): people, vehicles, everyday objects;
  * any number of specialised models you add in config.yaml (fire/smoke, PPE, dirt, pests...). Their class names are
    mapped to Veero risk types:  map: {NO-Hardhat: no_ppe, fire: fire}   (see MODELS.md).

Privacy-first: faces are always blurred (upper part of every person box) BEFORE anything is drawn or saved.
No face recognition, no identity. Only numbers and events leave the computer.
"""
from __future__ import annotations

import cv2
import numpy as np

PERSON = "person"


class YoloDetector:
    """One Ultralytics model. Imported late so the rest of the app (and the tests) do not need ultralytics."""

    def __init__(self, name, weights, confidence=0.4, mapping=None, imgsz=None, model=None):
        self.name, self.conf, self.map, self.imgsz = name, float(confidence), dict(mapping or {}), imgsz
        if model is None:
            from ultralytics import YOLO
            model = YOLO(weights)
        self.model = model

    @property
    def class_names(self):
        n = getattr(self.model, "names", {}) or {}
        return list(n.values()) if isinstance(n, dict) else list(n)

    def run(self, frame):
        kw = {"conf": self.conf, "verbose": False}
        if self.imgsz:
            kw["imgsz"] = int(self.imgsz)
        res = self.model.predict(frame, **kw)[0]
        names = res.names
        out = []
        for b in res.boxes:
            out.append((names[int(b.cls[0])], float(b.conf[0]), tuple(float(v) for v in b.xyxy[0].tolist())))
        return out


def detector_specs(cfg):
    """config 'detectors' list -> normalized specs. The general model is always first."""
    cam = cfg.get("camera") or {}
    specs = [{"name": "general", "weights": cam.get("model", "yolo11n.pt"), "confidence": cam.get("confidence", 0.4), "map": {}}]
    for d in cfg.get("detectors") or []:
        if d.get("weights"):
            specs.append({"name": d.get("name") or str(d["weights"]), "weights": d["weights"], "confidence": d.get("confidence", 0.5),
                          "map": d.get("map") or {}, "imgsz": d.get("imgsz")})
    return specs


def load_detectors(cfg, resolve=lambda w: w, progress=None):
    """Loads every detector. A custom model that fails to load is skipped (and reported), the others keep working."""
    out, problems = [], []
    for i, sp in enumerate(detector_specs(cfg)):
        try:
            if progress:
                progress(sp["name"])
            out.append(YoloDetector(sp["name"], resolve(sp["weights"]), sp["confidence"], sp["map"], sp.get("imgsz")))
        except Exception as e:
            if i == 0:
                raise
            problems.append(f"{sp['name']}: {e}")
    return out, problems


def available_types(detectors):
    """Risk types the loaded detectors can report (built-in rules + mapped custom classes)."""
    from .risks import BUILTIN
    types = set(BUILTIN)
    for d in detectors:
        types |= set(getattr(d, "map", {}).values())
    return types


class Vision:
    """One instance per camera."""

    def __init__(self, site, detectors):
        self.detectors = detectors
        self.blur = (site.get("privacy") or {}).get("blur_faces", True)
        self.zones = site.get("zones") or []
        self.last_people = []     # [(x1, y1, x2, y2)] pixels of the last processed frame
        self.last_signals = []    # [(x1, y1, x2, y2, label, conf, risk_type|None)] custom-model hits and other objects

    def process(self, frame, draw=False):
        """-> (detections for RiskEngine, annotated frame or None)."""
        H, W = frame.shape[:2]
        dets, people, signals = [], [], []
        for det in self.detectors:
            for name, conf, (x1, y1, x2, y2) in det.run(frame):
                w, h = max(1.0, x2 - x1), max(1.0, y2 - y1)
                risk = det.map.get(name)
                dets.append({"cls": "risk:" + risk if risk else name, "label": name, "conf": conf, "ar": w / h,
                             "box": (x1 / W, y1 / H, x2 / W, y2 / H), "source": det.name})
                if name == PERSON and not risk:
                    people.append((x1, y1, x2, y2))
                else:
                    signals.append((x1, y1, x2, y2, name, conf, risk))
        self.last_people, self.last_signals = people, signals
        view = None
        if draw:
            view = frame.copy()
            if self.blur:
                pixelate_heads(view, people)
            for x1, y1, x2, y2 in people:
                cv2.rectangle(view, (int(x1), int(y1)), (int(x2), int(y2)), (255, 255, 255), 2)
            for x1, y1, x2, y2, name, conf, risk in signals:
                col = (0, 140, 255) if risk else (200, 160, 40)
                cv2.rectangle(view, (int(x1), int(y1)), (int(x2), int(y2)), col, 2)
                cv2.putText(view, f"{name} {conf:.0%}", (int(x1), max(12, int(y1) - 5)), cv2.FONT_HERSHEY_SIMPLEX, .5, col, 1)
            for z in self.zones:
                pts = np.array([[int(x * W), int(y * H)] for x, y in z["polygon"]], np.int32)
                cv2.polylines(view, [pts], True, (75, 162, 201), 2)
                cv2.putText(view, z.get("name", z["id"]), tuple(int(v) for v in pts[0]), cv2.FONT_HERSHEY_SIMPLEX, .6, (75, 162, 201), 2)
        return dets, view


def pixelate_heads(img, people, ratio=0.3, block=9):
    """Pixelate the head area of every person box, in place."""
    for x1, y1, x2, y2 in people:
        X1, X2, Y1, Y2 = max(0, int(x1)), int(x2), max(0, int(y1)), int(y1 + ratio * (y2 - y1))
        roi = img[Y1:Y2, X1:X2]
        if roi.size:
            rh, rw = roi.shape[:2]
            img[Y1:Y2, X1:X2] = cv2.resize(cv2.resize(roi, (max(1, rw // block), max(1, rh // block))), (rw, rh), interpolation=cv2.INTER_NEAREST)
