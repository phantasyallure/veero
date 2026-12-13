"""Runs one site (demo simulator or live camera) and publishes its state."""
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("VEERO_DATA") or ROOT / "data")


def site_dir(sid):
    d = DATA / sid
    d.mkdir(parents=True, exist_ok=True)
    return d


def publish(engine, meta, path, sink=None):
    snap = engine.snapshot()
    snap["meta"] = {**meta, "generated_at": time.time()}
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(snap))
    os.replace(tmp, path)
    if sink:  # e.g. the platform publisher
        sink(snap)


def run_demo(engine, sim, meta, stop, speed, state_path, sink=None):
    base = time.time()
    last_pub = 0.0
    tick = 0.25
    per_tick = max(1, int(speed * tick))
    while not stop.is_set():
        for _ in range(per_tick):
            sim.step(1.0)
            engine.update(base + sim.t, sim.detections())
            sim.react(engine)
        if time.time() - last_pub >= 0.5:
            publish(engine, meta, state_path, sink)
            last_pub = time.time()
        time.sleep(tick)


def run_camera(engine, vision, cam, meta, stop, state_path, live_path, sink=None, acks=None, lock=None, infer_lock=None, interval=1.0, max_width=1280):
    """One camera of a site (headless). Several of these run side by side and share the engine (under `lock`) and the models (under `infer_lock`)."""
    import contextlib

    import cv2

    from .desktop import CameraError, _limit, open_camera

    lock, infer_lock = lock or contextlib.nullcontext(), infer_lock or contextlib.nullcontext()
    is_file = cam.get("kind") == "file"

    def opener():
        return open_camera(cam)[1]

    cap, last, last_pub = None, 0.0, 0.0
    while not stop.is_set():
        if cap is None:
            try:
                cap = opener()
                fps = cap.get(cv2.CAP_PROP_FPS) or 25
            except CameraError as e:
                print(f"[{cam['id']}] {e} - retrying in 10 s", flush=True)
                stop.wait(10)
                continue
        if not cap.grab():
            if is_file:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)  # loop test videos
            else:
                cap.release()
                cap = None                         # reconnect (RTSP / recorder / phone stream)
                stop.wait(3)
            continue
        if is_file:
            time.sleep(1 / fps)
        now = time.time()
        if now - last < interval:
            continue
        last = now
        ok, frame = cap.retrieve()
        if not ok:
            continue
        frame = _limit(frame, max_width)
        with infer_lock:
            dets, view = vision.process(frame, draw=True)
        with lock:
            if acks:
                engine.set_acks(acks())
            engine.update(now, dets, camera=cam["id"])
        if now - last_pub >= 1.0:
            cv2.imwrite(str(live_path), view)  # only the blurred view is ever written
            with lock:
                publish(engine, meta, state_path, sink)
            last_pub = now
