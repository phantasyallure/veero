"""Vision layer with fake detectors (no ultralytics needed): class mapping, privacy blur, coordinates."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
pytest.importorskip("cv2")

from engine.risks import RiskEngine  # noqa: E402
from engine.vision import Vision, available_types, detector_specs, load_detectors, pixelate_heads  # noqa: E402


class Fake:
    def __init__(self, name, hits, mapping=None):
        self.name, self.hits, self.map = name, hits, mapping or {}

    def run(self, frame):
        return self.hits


def frame():
    f = np.zeros((100, 200, 3), np.uint8)
    f[:, :, :] = np.arange(200, dtype=np.uint8)[None, :, None]            # gradient so blurring changes pixels
    return f


def test_custom_classes_are_mapped_to_risk_types_and_boxes_are_normalized():
    general = Fake("general", [("person", .9, (20, 10, 40, 90)), ("bottle", .8, (100, 50, 110, 70))])
    ppe = Fake("ppe", [("NO-Hardhat", .7, (20, 10, 40, 30)), ("Hardhat", .9, (60, 10, 80, 30))], {"NO-Hardhat": "no_ppe"})
    v = Vision({"zones": []}, [general, ppe])
    dets, view = v.process(frame())
    by = {d["label"]: d for d in dets}
    assert by["NO-Hardhat"]["cls"] == "risk:no_ppe" and by["Hardhat"]["cls"] == "Hardhat" and by["person"]["cls"] == "person"
    assert by["person"]["box"] == (0.1, 0.1, 0.2, 0.9) and abs(by["person"]["ar"] - 20 / 80) < 1e-9
    assert view is None and len(v.last_people) == 1
    assert {s[4] for s in v.last_signals} == {"bottle", "NO-Hardhat", "Hardhat"}


def test_end_to_end_detections_feed_the_engine():
    zones = [{"id": "A", "name": "Atelier", "domain": "hse", "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]], "watch": ["no_ppe", "restricted"]}]
    v = Vision({"zones": zones}, [Fake("g", [("person", .9, (20, 10, 40, 90))]), Fake("p", [("NO-Hardhat", .7, (20, 10, 40, 30))], {"NO-Hardhat": "no_ppe"})])
    ev = []
    e = RiskEngine(zones, None, ev.append)
    for t in range(8):
        e.update(t, v.process(frame())[0])
    assert {(x["type"], x["risk_type"]) for x in ev} == {("detected", "no_ppe"), ("detected", "restricted")}


def test_faces_are_blurred_before_anything_is_drawn():
    f = frame()
    v = Vision({"zones": [], "privacy": {"blur_faces": True}}, [Fake("g", [("person", .9, (50, 10, 90, 90))])])
    _, view = v.process(f, draw=True)
    head = (slice(12, 30), slice(55, 85))
    assert not np.array_equal(view[head], f[head])                          # head pixelated
    body = (slice(60, 85), slice(55, 85))
    assert np.array_equal(view[body][2:-2, 2:-2], f[body][2:-2, 2:-2])      # body untouched (inside the box outline)
    _, raw = Vision({"zones": [], "privacy": {"blur_faces": False}}, [Fake("g", [("person", .9, (50, 10, 90, 90))])]).process(f, draw=True)
    assert np.array_equal(raw[head][3:-3, 3:-3], f[head][3:-3, 3:-3])
    img = f.copy()
    pixelate_heads(img, [])
    assert np.array_equal(img, f)


def test_detector_specs_and_available_types():
    cfg = {"camera": {"model": "yolo11n.pt", "confidence": .4},
           "detectors": [{"name": "fire", "weights": "fire.pt", "map": {"fire": "fire", "smoke": "smoke"}}, {"name": "broken"}]}
    specs = detector_specs(cfg)
    assert [s["name"] for s in specs] == ["general", "fire"] and specs[1]["confidence"] == 0.5     # entries without weights are ignored
    types = available_types([Fake("g", []), Fake("f", [], {"fire": "fire", "smoke": "smoke"})])
    assert {"restricted", "fall", "vehicle", "exit_blocked", "foreign", "fire", "smoke"} <= types and "no_ppe" not in types


def test_a_broken_custom_model_is_skipped_but_a_broken_general_model_is_fatal(monkeypatch):
    import engine.vision as vis

    class Boom:
        def __init__(self, name, weights, *a, **k):
            if weights == "bad.pt" or name == "general-bad":
                raise RuntimeError("cannot load " + weights)
            self.name, self.map = name, {}

    monkeypatch.setattr(vis, "YoloDetector", Boom)
    dets, problems = load_detectors({"camera": {"model": "yolo11n.pt"}, "detectors": [{"name": "x", "weights": "bad.pt"}, {"name": "ok", "weights": "ok.pt"}]})
    assert [d.name for d in dets] == ["general", "ok"] and "cannot load bad.pt" in problems[0]
    with pytest.raises(RuntimeError):
        load_detectors({"camera": {"model": "bad.pt"}})


def test_yolo_adapter_reads_the_ultralytics_result_format():
    class T(list):                      # tensor-like: indexable, has tolist()
        def tolist(self):
            return list(self)

    class Box:
        def __init__(self, c, conf, xyxy):
            self.cls, self.conf, self.xyxy = [c], [conf], [T(xyxy)]

    class Res:
        names = {0: "person", 1: "fire"}
        boxes = [Box(0, .91, (10, 20, 30, 80)), Box(1, .5, (1, 2, 3, 4))]

    class Model:
        names = {0: "person", 1: "fire"}
        seen = None

        def predict(self, frame, **kw):
            Model.seen = kw
            return [Res()]

    from engine.vision import YoloDetector
    d = YoloDetector("x", "x.pt", 0.45, {"fire": "fire"}, imgsz=800, model=Model())
    assert d.run(None) == [("person", .91, (10.0, 20.0, 30.0, 80.0)), ("fire", .5, (1.0, 2.0, 3.0, 4.0))]
    assert Model.seen == {"conf": 0.45, "verbose": False, "imgsz": 800} and d.class_names == ["person", "fire"]
