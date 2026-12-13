"""Veero Solutions - HSE & quality engine, entry point (one process, one or many sites).

  python run.py --demo                 # simulated sites, no camera needed
  python run.py                        # live cameras from config.yaml
  python run.py --only usine-oran --source http://192.168.1.25:8080/video   # test one site with a phone (replaces its cameras)

Cloud: set VEERO_PAIR_CODE (or VEERO_PAIR_CODES=id=CODE,...) from the administration portal (Compte) and the numbers are
sent to the Veero platform: managers get their alerts and the administration sees everything.
For a single window with no command line, use the Windows app (gui_app.py / Veero.exe).
"""
import argparse
import json
import os
import threading
from pathlib import Path

from engine.config import load_config
from engine.notifier import Notifier
from engine.reminders import Reminders
from engine.risks import RiskEngine
from engine.runner import run_camera, run_demo, site_dir
from engine.storage import Store

ROOT = Path(__file__).resolve().parent


def load_env(path):
    """Tiny .env reader (KEY=value per line). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def start_site(r, demo, speed, stop, cloud=None, detectors=None):
    d = site_dir(r["id"])
    store = Store(str(d / "veero.db"))
    notifier = Notifier(r.get("telegram"), r["language"], r["name"])

    def on_event(ev):
        store.add(ev)
        notifier.handle(ev)
        if cloud:
            cloud.push_event(r["id"], ev)

    first_cam = (r["cameras"][0]["id"] if r.get("cameras") else "CAM-01")
    engine = RiskEngine([{**z, "camera": z.get("camera") or first_cam} for z in r["zones"]], r.get("thresholds"), on_event, camera=first_cam)
    meta = {"id": r["id"], "site": r["name"], "mode": "demo" if demo else "live", "speed": speed if demo else 1, "language": r["language"]}
    state_path = d / "state.json"
    sink = (lambda snap: cloud.push_state(r["id"], r["name"], snap)) if cloud else None
    if cloud:
        Reminders(cloud, notifier, r["id"], r["language"]).start()
    if demo:
        from engine.demo import Sim
        dm = r["demo"]
        sim = Sim(engine, seed=dm.get("seed", 7), activity=dm.get("activity", 1.0))
        target = lambda: run_demo(engine, sim, meta, stop, speed, state_path, sink)
    else:
        from engine.vision import Vision
        cams = r["cameras"]
        if not cams:
            raise SystemExit(f"site {r['id']}: no camera defined (add  cameras:  in config.yaml, or use --demo)")
        lock, infer_lock = threading.Lock(), threading.Lock()
        acks = (lambda: cloud.acks.get(r["id"], {})) if cloud else None
        first = cams[0]["id"]
        for cam in cams:
            zones = [{**z, "camera": z.get("camera") or first} for z in r["zones"]]
            vision = Vision({**r, "zones": [z for z in zones if z["camera"] == cam["id"]]}, detectors)
            threading.Thread(target=run_camera, name=f"{r['id']}-{cam['id']}", daemon=True,
                             args=(engine, vision, cam, meta, stop, d / f"state-{cam['id']}.json", d / f"live-{cam['id']}.jpg", sink, acks, lock, infer_lock,
                                   (r.get("camera") or {}).get("sample_interval", 1.0), (r.get("camera") or {}).get("max_width", 1280))).start()
        return
    threading.Thread(target=target, daemon=True, name=r["id"]).start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--demo", action="store_true", help="run with simulated risks (no camera needed)")
    ap.add_argument("--speed", type=int, default=20, help="demo time acceleration")
    ap.add_argument("--only", help="run only this site id")
    ap.add_argument("--source", help="camera source override (use with --only)")
    ap.add_argument("--headless", action="store_true", help="accepted for compatibility: the engine always runs without a window")
    a = ap.parse_args()

    load_env(ROOT / ".env")
    cfg = load_config(a.config)
    if cfg["platform_url"] and not os.environ.get("VEERO_SITE"):
        os.environ["VEERO_SITE"] = cfg["platform_url"]       # where the platform lives (config.yaml: platform_url)
    sites = [r for r in cfg["sites"] if not a.only or r["id"] == a.only]
    if not sites:
        raise SystemExit(f"no site with id {a.only!r}")
    if a.source:
        if len(sites) != 1:
            raise SystemExit("--source needs --only <site id>")
        from engine import cameras
        sites[0]["cameras"] = cameras.normalize({"camera": {"source": int(a.source) if a.source.isdigit() else a.source}})

    cloud = None
    if os.environ.get("VEERO_PAIR_CODE") or os.environ.get("VEERO_PAIR_CODES"):
        from engine.cloud import Cloud
        cloud = Cloud.from_env()
        print(f"  cloud: publishing to {cloud.url}", flush=True)
    detectors = {}
    stop = threading.Event()
    for r in sites:
        if cloud and not cloud.register(r["id"], r["name"]):
            print("  ! check the site ID and its pairing code (administration portal > Compte)", flush=True)
        dets = None
        if not a.demo:
            from engine.vision import available_types, load_detectors
            key = json.dumps([r["camera"].get("model"), r.get("detectors")], sort_keys=True, default=str)
            if key not in detectors:
                detectors[key], problems = load_detectors(r)
                for p in problems:
                    print(f"  ! detection model skipped - {p}", flush=True)
                print(f"  detection models: {', '.join(d.name for d in detectors[key])}", flush=True)
            dets = detectors[key]
            missing = {w for z in r["zones"] for w in (z.get("watch") or [])} - available_types(dets)
            if missing:
                print(f"  ! {r['name']}: no model yet for {', '.join(sorted(missing))} (see MODELS.md) - those risks will not be detected", flush=True)
        start_site(r, a.demo, a.speed, stop, cloud, dets)
        print(f"  started: {r['name']} ({r['id']})", flush=True)

    print("\n  Veero engine running. Ctrl+C to stop.\n", flush=True)
    try:
        stop.wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
