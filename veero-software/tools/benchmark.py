"""How many cameras can THIS PC follow?  Measures how long one picture takes with your models, then does the arithmetic.

  python tools/benchmark.py                    # a synthetic picture
  python tools/benchmark.py --image photo.jpg  # a real picture from your camera (more accurate: models are faster on empty pictures)
  python tools/benchmark.py --cameras 90       # also: what happens with 90 cameras on this PC

Run it on the PC that will be installed on site, with the same config.yaml (same detection models) as the real installation.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))

from engine import capacity  # noqa: E402
from engine.desktop import find_weights, load_defaults  # noqa: E402
from engine.vision import Vision, load_detectors  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--image")
ap.add_argument("--cameras", type=int, default=0)
ap.add_argument("--runs", type=int, default=30)
a = ap.parse_args()

defaults, _ = load_defaults()
detectors, problems = load_detectors(defaults, resolve=find_weights)
for p in problems:
    print("! skipped:", p)
print("models:", ", ".join(d.name for d in detectors))
if a.image:
    frame = cv2.imread(a.image)
    if frame is None:
        raise SystemExit("cannot read that image")
else:
    rng = np.random.default_rng(1)
    frame = (rng.random((720, 1280, 3)) * 255).astype(np.uint8)
mw = int(defaults["camera"].get("max_width", 1280) or 0)
if mw and frame.shape[1] > mw:
    frame = cv2.resize(frame, (mw, int(frame.shape[0] * mw / frame.shape[1])))
vision = Vision({"privacy": defaults["privacy"], "zones": []}, detectors)
print(f"measuring {a.runs} pictures of {frame.shape[1]}x{frame.shape[0]} ...")
r = capacity.measure_ms(lambda: vision.process(frame), runs=a.runs)
ms = max(r["median"], r["p90"] * 0.85)          # a little pessimistic on purpose
print(f"\none picture takes about {r['median']:.0f} ms (slowest 10%: {r['p90']:.0f} ms)\n")
print("cameras this PC can follow, by how often each camera is analysed:")
for iv in (1, 2, 5, 10):
    print(f"  every {iv:>2} s  ->  about {capacity.cameras_supported(ms, iv)} cameras")
if a.cameras:
    iv = capacity.revisit_interval(a.cameras, ms, float(defaults["camera"].get("sample_interval", 1.0)))
    print(f"\nwith {a.cameras} cameras on this PC: each camera would be analysed about every {iv:.0f} s (Veero adjusts this by itself).")
    if iv > 10:
        print("  That is slow for fire or falls. Options: a PC with an NVIDIA graphics card, several PCs (one site ID each), or fewer cameras per PC.")
print("\nVideo decoding comes on top of this (it grows with the number of streams): use sub-streams, lower their frame rate on the recorder, and watch the CPU in Task Manager.")
