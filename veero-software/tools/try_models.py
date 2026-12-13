"""Try your detection models on a picture or a video BEFORE using them on a site.

  python tools/try_models.py --source photo.jpg
  python tools/try_models.py --source video.mp4 --every 15        # analyse one frame out of 15
  python tools/try_models.py --source http://192.168.1.25:8080/video --frames 20

It loads the same detectors as the app (general model + the `detectors:` of config.yaml), prints what each one sees,
and writes the annotated picture to tools/try_models_out.jpg (faces pixelated). Use it to check three things:
  1. the class names of your model (they are what you put in `map:`),
  2. that the model really sees the danger on YOUR camera angle and light,
  3. how often it is wrong (count the false alarms on a quiet minute before you trust an alert).
"""
import argparse
import sys
from pathlib import Path

import cv2

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))

from engine.desktop import find_weights, load_defaults  # noqa: E402
from engine.vision import Vision, available_types, load_detectors  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--source", required=True)
ap.add_argument("--every", type=int, default=15, help="video: analyse one frame out of N")
ap.add_argument("--frames", type=int, default=10, help="video / stream: how many frames to analyse")
a = ap.parse_args()

defaults, _ = load_defaults()
detectors, problems = load_detectors(defaults, resolve=find_weights)
for p in problems:
    print("! skipped:", p)
for d in detectors:
    names = getattr(d, "class_names", [])
    print(f"model {d.name!r}: {len(names)} classes" + (f" -> {', '.join(names[:12])}{' …' if len(names) > 12 else ''}" if names else ""))
    if d.map:
        print("   mapped to risks:", ", ".join(f"{k} -> {v}" for k, v in d.map.items()))
        unknown = [k for k in d.map if names and k not in names]
        if unknown:
            print("   ! these mapped names do not exist in the model:", ", ".join(unknown), "(class names are case-sensitive)")
print("risk types you can watch:", ", ".join(sorted(available_types(detectors))), "\n")

src = a.source
img = cv2.imread(src)
frames = []
if img is not None:
    frames = [img]
else:
    cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
    i = 0
    while len(frames) < a.frames:
        ok, f = cap.read()
        if not ok:
            break
        if i % a.every == 0:
            frames.append(f)
        i += 1
    cap.release()
if not frames:
    raise SystemExit("could not read anything from the source")

vision = Vision({"privacy": {"blur_faces": True}, "zones": []}, detectors)
seen = {}
view = None
for n, f in enumerate(frames, 1):
    dets, view = vision.process(f, draw=True)
    line = ", ".join(f"{d['label']} {d['conf']:.0%}" for d in dets) or "nothing"
    print(f"frame {n}: {line}")
    for d in dets:
        seen[d["label"]] = seen.get(d["label"], 0) + 1
out = Path(__file__).with_name("try_models_out.jpg")
cv2.imwrite(str(out), view)
print(f"\nin {len(frames)} frame(s): " + (", ".join(f"{k} x{v}" for k, v in sorted(seen.items(), key=lambda kv: -kv[1])) or "nothing detected"))
print("annotated picture:", out)
