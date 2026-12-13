"""Draw HSE / quality zones on your camera image (picture is shrunk to fit your screen) and print them as YAML for config.yaml.

  py tools/zones.py --source http://PHONE_IP:8080/video

Left click = add a corner      N = finish this zone, start the next      D = switch the zone's type: hse <-> quality
U = undo last corner           R = grab a fresh camera picture
S = print the YAML             Q or Esc = quit (also prints the YAML)
"""
import argparse

import cv2
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--source", default="0")
a = ap.parse_args()
src = int(a.source) if a.source.isdigit() else a.source
cap = cv2.VideoCapture(src)


def grab():
    f, good = None, 0
    for _ in range(80):  # skip black / old frames
        ok, x = cap.read()
        if ok and x is not None and x.mean() > 10:
            f, good = x, good + 1
            if good >= 5:
                break
    return f


def fit(f):
    h, w = f.shape[:2]
    s = min(1.0, 1100 / w, 600 / h)
    return cv2.resize(f, (int(w * s), int(h * s))) if s < 1 else f


frame = grab()
assert frame is not None, "cannot read a picture from the camera (black or no frames)"
frame = fit(frame)
H, W = frame.shape[:2]
tables, cur, kinds, cur_kind = [], [], [], "hse"


def click(ev, x, y, *_):
    if ev == cv2.EVENT_LBUTTONDOWN:
        cur.append((round(x / W, 3), round(y / H, 3)))


def show_yaml():
    all_t = tables + ([cur[:]] if len(cur) >= 3 else [])
    print("\n--- copy these lines ---")
    ks = kinds + ([cur_kind] if len(cur) >= 3 else [])
    for i, (t, k) in enumerate(zip(all_t, ks), 1):
        print(f'      - {{id: Z{i}, name: "Zone {i}", domain: {k}, polygon: {[list(p) for p in t]}, watch: []}}   # fill watch: e.g. [restricted, fall]')
    print("--- end ---\n", flush=True)


cv2.namedWindow("zones", cv2.WINDOW_AUTOSIZE)
cv2.setMouseCallback("zones", click)
while True:
    v = frame.copy()
    for t, k in list(zip(tables, kinds)) + [(cur, cur_kind)]:
        pts = [(int(x * W), int(y * H)) for x, y in t]
        col = (0, 165, 255) if k == "hse" else (176, 168, 0)      # BGR: orange = hse, teal = quality
        for p in pts:
            cv2.circle(v, p, 5, col, -1)
        if len(pts) > 1:
            cv2.polylines(v, [np.array(pts)], t is not cur, col, 2)
    cv2.putText(v, f"click corners | N next zone | D type ({cur_kind}) | U undo | R refresh | S print | Q quit",
                (10, 22), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 2)
    cv2.imshow("zones", v)
    k = cv2.waitKey(30) & 0xFF
    if k == ord("n") and len(cur) >= 3:
        tables.append(cur[:])
        kinds.append(cur_kind)
        cur.clear()
    elif k == ord("d"):
        cur_kind = "quality" if cur_kind == "hse" else "hse"
    elif k == ord("u") and cur:
        cur.pop()
    elif k == ord("r"):
        f = grab()
        if f is not None:
            frame = cv2.resize(f, (W, H))
    elif k == ord("s"):
        show_yaml()
    elif k in (ord("q"), 27):
        break
    if cv2.getWindowProperty("zones", cv2.WND_PROP_VISIBLE) < 1:
        break
show_yaml()
cap.release()
cv2.destroyAllWindows()