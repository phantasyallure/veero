"""Desktop backend for the Veero app (no UI code here).

  * Settings      - remembered between launches (%APPDATA%/Veero/settings.json)
  * find_camera   - turns "192.168.1.25" into the right video stream, automatically
  * Monitor       - reads the camera, runs the detectors + the HSE / quality risk engine, sends its numbers to the Veero
                    platform and prepares a smooth, privacy-blurred live preview for the window
Only numbers and events are sent to the platform - never video or images.
"""
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import capacity, catalog, wall
from .notifier import Notifier
from .reminders import Reminders
from .risks import RiskEngine
from .storage import Store


# ----------------------------------------------------------------------------- paths / settings
def app_dir():
    """Folder of Veero.exe (or of the source tree when running from Python)."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def data_dir():
    base = os.environ.get("APPDATA")
    d = Path(base) / "Veero" if base else Path.home() / ".veero"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_weights(name="yolo11n.pt"):
    """Looks for a model file next to the program, in its models/ folder, or in %APPDATA%/Veero (also models/)."""
    if Path(name).is_absolute() and Path(name).exists():
        return str(name)
    for base in (Path(getattr(sys, "_MEIPASS", "") or "."), app_dir(), app_dir() / "_internal", Path.cwd(), data_dir()):
        for p in (base / name, base / "models" / name):
            if p.exists():
                return str(p)
    return name  # ultralytics downloads the stock model if missing


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "site"


class Settings:
    def __init__(self, path=None):
        self.path = Path(path) if path else data_dir() / "settings.json"
        try:
            self.d = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self.d = {}

    def get(self, key, default=None):
        return self.d.get(key, default)

    def update(self, **kw):
        self.d.update(kw)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


def site_url(settings=None):
    """Where the Veero platform lives. Not a secret: it is the public website."""
    from .cloud import DEFAULT_SITE
    return (os.environ.get("VEERO_SITE") or (settings.get("site_url") if settings else "") or DEFAULT_SITE).strip().rstrip("/")


def load_defaults():
    """Shared detection settings. A config.yaml next to the program overrides the built-in values."""
    d = {"language": "fr", "thresholds": {},
         "camera": {"sample_interval": 1.0, "model": "yolo11n.pt", "confidence": 0.4},
         "privacy": {"blur_faces": True}, "telegram": {}, "detectors": []}
    raw = {}
    p = app_dir() / "config.yaml"
    if p.exists():
        try:
            import yaml
            raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            for k, v in raw.items():
                if k in d:
                    d[k] = {**d[k], **v} if isinstance(d[k], dict) and isinstance(v, dict) else v
        except Exception:
            raw = {}
    return d, raw


def pair_check(site, rid, code):
    """The administration gets a site ID and a pairing code on the platform (Compte).
    Returns the site's name, or raises SetupError with a human message."""
    rid, code = (rid or "").strip().lower(), (code or "").strip()
    if not (site or "").strip():
        raise SetupError("The platform address is not set. Add  platform_url: https://your-site.example  to config.yaml next to the app, then restart.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,60}", rid):
        raise SetupError("Enter the site ID shown in the administration portal (Compte).")
    if not code:
        raise SetupError("Enter the pairing code shown in the administration portal (Compte).")
    req = urllib.request.Request(f"{site.rstrip('/')}/api?op=d_register", data=json.dumps({"id": rid, "code": code}).encode(),
                                 method="POST", headers={"Content-Type": "application/json", "User-Agent": "Veero-Desktop"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=10).read() or b"{}").get("name") or rid
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise SetupError("This ID and pairing code do not match. Copy both from the administration portal (Compte).")
        if e.code == 429:
            raise SetupError("Too many attempts. Wait a minute and try again.")
        raise SetupError(f"The platform answered with error {e.code}. Try again in a moment.")
    except Exception:
        raise SetupError("Cannot reach Veero. Check the internet connection.")


# ----------------------------------------------------------------------------- camera
class SetupError(Exception):
    """A problem the person can fix; the message is shown as is."""


class CameraError(SetupError):
    pass


def parse_camera(text):
    """What the person typed -> ordered list of stream candidates (int webcam index or URL)."""
    t = (text or "").strip()
    if not t:
        raise CameraError("Enter your camera's IP address.")
    if t.isdigit() and len(t) <= 2:
        return [int(t)]
    if "://" in t:
        return [t]
    creds = ""
    if "@" in t:
        creds, t = t.rsplit("@", 1)
        creds += "@"
    hostport, slash, path = t.partition("/")
    host, _, port = hostport.partition(":")
    if not re.fullmatch(r"[A-Za-z0-9.\-]+", host) or (port and not port.isdigit()):
        raise CameraError("That doesn't look like an IP address. Example: 192.168.1.25")
    if slash:  # the person gave the stream path themselves
        scheme = "rtsp" if port in ("554", "8554") else "http"
        return [f"{scheme}://{creds}{hostport}/{path}"]
    h = f"{creds}{host}"
    rtsp = lambda p: [f"rtsp://{h}:{p}/stream1", f"rtsp://{h}:{p}/Streaming/Channels/101",
                      f"rtsp://{h}:{p}/cam/realmonitor?channel=1&subtype=0", f"rtsp://{h}:{p}/h264Preview_01_main",
                      f"rtsp://{h}:{p}/live/ch0", f"rtsp://{h}:{p}/"]
    by_port = {
        "8080": [f"http://{h}:8080/video", f"http://{h}:8080/videofeed"],     # phone apps (IP Webcam)
        "4747": [f"http://{h}:4747/video"],                                    # DroidCam
        "554": rtsp(554),                                                      # standard IP cameras
        "8554": rtsp(8554),
        "80": [f"http://{h}/video", f"http://{h}/mjpg/video.mjpg", f"http://{h}/video.mjpg"],
    }
    if port:
        return by_port.get(port) or [f"http://{h}:{port}/video", f"rtsp://{h}:{port}/"]
    return [u for p in ("8080", "554", "80", "4747", "8554") for u in by_port[p]]


def open_capture(src, timeout_ms=6000):
    if isinstance(src, int):
        return cv2.VideoCapture(src, cv2.CAP_DSHOW) if os.name == "nt" else cv2.VideoCapture(src)
    try:
        return cv2.VideoCapture(src, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms,
                                                      cv2.CAP_PROP_READ_TIMEOUT_MSEC, timeout_ms])
    except Exception:
        return cv2.VideoCapture(src)


def _tcp_open(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout):
            return True
    except OSError:
        return False


def find_camera(text, progress=None):
    """Find the working video stream for what the person typed.
    Returns (source, opened_capture). Raises CameraError with a human message."""
    say = progress or (lambda m: None)
    cands = parse_camera(text)
    host, reachable_any = None, False
    pairs = {(urlparse(c).hostname, urlparse(c).port or (554 if urlparse(c).scheme == "rtsp" else 80))
             for c in cands if not isinstance(c, int)}
    reach = {}
    if pairs:
        say(f"Looking for the camera at {sorted(pairs)[0][0]}…")
        threads = [threading.Thread(target=lambda k=k: reach.__setitem__(k, _tcp_open(*k)), daemon=True) for k in pairs]
        for t in threads:  # all ports checked at the same time
            t.start()
        for t in threads:
            t.join()
    for c in cands:
        if isinstance(c, int):
            say("Opening the camera…")
            cap = open_capture(c)
            if cap.isOpened() and cap.read()[0]:
                return c, cap
            cap.release()
            raise CameraError(f"No camera found on this computer (index {c}).")
        u = urlparse(c)
        host = host or u.hostname
        port = u.port or (554 if u.scheme == "rtsp" else 80)
        if not reach.get((u.hostname, port)):
            continue
        reachable_any = True
        say("Camera found - opening its video…")
        cap = open_capture(c)
        if cap.isOpened():
            for _ in range(8):
                ok, frame = cap.read()
                if ok and frame is not None:
                    return c, cap
        cap.release()
    if not reachable_any:
        raise CameraError(f"Can't reach {host}. Check that the camera is on and connected to the same network as this computer.")
    raise CameraError("The camera answered, but its video didn't open. If it needs a login, type it like "
                      "user:password@192.168.1.25 — or paste the full stream address.")


# ----------------------------------------------------------------------------- live preview colours
_BGR = {"ok": (129, 185, 16), "warn": (11, 158, 245), "critical": (68, 68, 239)}


def zone_kind(z):
    """Zone state dict (from the snapshot) -> ok | warn | critical."""
    if z["state"] != "risk":
        return "ok"
    return "critical" if z["level"] == "critical" else "warn"


def fmt_clock(sec):
    sec = int(max(0, sec))
    return f"{sec // 60}:{sec % 60:02d}"


def _font(size):
    for p in ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/segoeui.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def open_camera(cam, progress=None):
    """Opens a camera entry saved by the app (see cameras.py). Returns (source, opened capture).
    Raises CameraError with a message that tells the person what to check."""
    kind = cam.get("kind", "auto")
    src = cam.get("url")
    if kind == "file":
        if not Path(str(src)).exists():
            raise CameraError(f"Video file not found: {src}")
        cap = cv2.VideoCapture(str(src))
        if not cap.isOpened():
            raise CameraError(f"This video file could not be opened: {src}")
        return str(src), cap
    if kind in ("auto", "phone") or src in (None, ""):
        return find_camera(cam.get("text", ""), progress)
    if isinstance(src, int):
        return find_camera(str(src), progress)
    say = progress or (lambda m: None)
    u = urlparse(str(src))
    host = u.hostname or ""
    port = u.port or (554 if u.scheme in ("rtsp", "rtsps") else 443 if u.scheme == "https" else 80)
    thing = "recorder" if kind == "recorder" else "camera"
    say(f"Reaching {host}…")
    if not _tcp_open(host, port):
        raise CameraError(f"Can't reach {host} on port {port}. Check that the {thing} is switched on, connected by cable (or its own WiFi) "
                          f"to the same network as this computer, and that the address is right.")
    say("Opening the video…")
    cap = open_capture(src)
    if cap.isOpened():
        for _ in range(8):
            ok, frame = cap.read()
            if ok and frame is not None:
                return src, cap
    cap.release()
    raise CameraError(f"{host} answered, but the video did not open. Check, in this order: the user name and password; the channel number; "
                      f"that RTSP is enabled on the {thing} (port {port}); and try the other stream (sub / main).")


def test_camera(cam, progress=None):
    """For the 'Add a camera' window: -> {ok, msg, width, height, tips}. Never raises."""
    from . import cameras
    try:
        src, cap = open_camera(cam, progress)
    except CameraError as e:
        return {"ok": False, "msg": str(e), "tips": []}
    except Exception as e:
        return {"ok": False, "msg": f"Could not test this camera: {e}", "tips": []}
    try:
        ok, frame = cap.read()
        if not ok or frame is None:
            return {"ok": False, "msg": "The camera opened but sent no picture.", "tips": []}
        h, w = frame.shape[:2]
        gray = float(np.mean(np.abs(frame[:, :, 0].astype(int) - frame[:, :, 2].astype(int)))) < 3
        return {"ok": True, "width": w, "height": h, "gray": gray, "tips": cameras.advice(w, h, bool(cam.get("sub", True)), gray),
                "msg": f"Works. Picture {w}×{h} ({cameras.mp_label(w, h)})."}
    finally:
        cap.release()


def _limit(frame, max_width):
    """Big pictures (5 MP, 8 MP) are shrunk once, right after reading: less memory and a lighter PC, same detection quality."""
    h, w = frame.shape[:2]
    if max_width and w > max_width:
        return cv2.resize(frame, (int(max_width), max(2, int(h * max_width / w))), interpolation=cv2.INTER_AREA)
    return frame


class Feed:
    """One camera: capture + reader thread (smooth preview) + analysis thread (detection ~1/s). Shares engine and models with the Monitor."""

    def __init__(self, mon, cam, cap, opener):
        self.mon, self.cam, self.cap, self.opener = mon, cam, cap, opener
        self.id = cam["id"]
        self.name = cam.get("name") or self.id
        self.state = "live" if cap is not None else "reconnecting"
        self.raw = None
        self.preview = (0, None)
        self.draft = []
        self.vision = None
        self.threads = []
        self.raw_n = 0            # counts pictures kept for analysis
        self._taken = 0.0
        self._last_view = 0.0

    def zones(self):
        return [z for z in self.mon.zones if z.get("camera") in (None, self.id)]

    def start(self):
        from .vision import Vision
        self.vision = Vision({"privacy": self.mon.defaults["privacy"], "zones": self.zones()}, self.mon.detectors)
        self.threads = [threading.Thread(target=self._reader, daemon=True, name=f"read-{self.id}"),
                        threading.Thread(target=self._analysis, daemon=True, name=f"ai-{self.id}")]
        for t in self.threads:
            t.start()

    def _reader(self):
        mon = self.mon
        while not mon.stop_ev.is_set():
            if self.cap is None:                       # not opened yet, or lost: try again every few seconds
                self.state = "reconnecting"
                if mon.stop_ev.wait(3.0):
                    break
                try:
                    self.cap = self.opener()
                except Exception:
                    self.cap = None
                continue
            ok = self.cap.grab()                       # the stream must be read all the time, but turning a picture into pixels costs CPU:
            if not ok and self.cam.get("kind") == "file":
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)           # a test video plays in a loop
                continue
            if ok and self.cam.get("kind") == "file":
                mon.stop_ev.wait(1.0 / (self.cap.get(cv2.CAP_PROP_FPS) or 25))      # and at its own speed, like a real camera
            if not ok:
                self.state = "reconnecting"
                self.cap.release()
                self.cap = None
                continue
            self.state = "live"
            now = time.time()
            on_screen = self.id in mon.visible_ids()
            view_gap = 0.04 if mon.view == "single" else 0.12            # 25 pictures/s for the big view, ~8/s for wall tiles
            need_view = on_screen and now - self._last_view >= view_gap
            need_ai = now - self._taken >= mon.revisit() * 0.8           # cameras nobody looks at are only decoded when it is their turn
            if not (need_view or need_ai):
                continue
            ok, frame = self.cap.retrieve()
            if not ok or frame is None:
                continue
            self.raw = _limit(frame, mon.max_width)
            if need_ai:
                self._taken = now
                self.raw_n += 1
            if need_view:
                self._last_view = now
                if mon.view == "single":
                    try:
                        self._compose(self.raw)
                    except Exception:
                        pass

    def _analysis(self):
        mon = self.mon
        import random
        if mon.stop_ev.wait(random.uniform(0, mon.revisit())):      # cameras start at different moments, not all at once
            return
        seen = -1
        while not mon.stop_ev.is_set():
            frame, n = self.raw, self.raw_n
            if frame is not None and n != seen:
                seen = n
                try:
                    with mon.infer_lock:               # the models are shared: one picture at a time
                        t0 = time.time()
                        dets, _ = self.vision.process(frame)
                        mon.note_infer(time.time() - t0)
                    mon.analysed(self, dets, time.time())
                except Exception as e:                 # never let one bad frame stop the monitor
                    print(f"[monitor {self.id}] {e}", flush=True)
            mon.stop_ev.wait(mon.revisit())

    def tile(self):
        """What the camera wall needs to draw this camera."""
        snap = self.mon.snap or {}
        zones = [z for z in snap.get("zones", []) if z.get("camera") == self.id]
        kind = "critical" if any(z["level"] == "critical" for z in zones) else "warn" if any(z["state"] == "risk" for z in zones) else "ok"
        risks = [r for r in snap.get("risks", []) if r.get("camera") == self.id]
        note = None
        if risks:
            r = max(risks, key=lambda r: (r["level"] == "critical", r["seconds"]))
            note = f"{catalog.label(r['type'], self.mon.defaults['language']).split(' (')[0].split(' /')[0]} · {fmt_clock(r['seconds'])}"
        return {"id": self.id, "name": self.name, "frame": self.raw, "state": self.state, "kind": kind, "note": note,
                "people": list(self.vision.last_people) if self.vision else []}

    def _compose(self, frame):
        mon = self.mon
        pw, ph = mon.preview_size
        H, W = frame.shape[:2]
        s = min(pw / W, ph / H)
        w, h = max(2, int(W * s)), max(2, int(H * s))
        img = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        sx, sy = w / W, h / H
        people = [(x1 * sx, y1 * sy, x2 * sx, y2 * sy) for x1, y1, x2, y2 in list(self.vision.last_people)]
        if mon.blur:                                   # faces are pixelated before anything is shown
            from .vision import pixelate_heads
            pixelate_heads(img, people)
        snap = mon.snap or {}
        states = {z["id"]: z for z in snap.get("zones", [])}
        worst = {}
        for r in snap.get("risks", []):                # the most urgent open risk of each zone is named on the zone label
            cur = worst.get(r["zone"])
            if cur is None or (r["level"] == "critical", r["seconds"]) > (cur["level"] == "critical", cur["seconds"]):
                worst[r["zone"]] = r
        lang = mon.defaults["language"]
        overlay, labels = img.copy(), []
        for z in self.zones():
            st = states.get(z["id"])
            kind = zone_kind(st) if st else "ok"
            pts = np.array([[int(x * w), int(y * h)] for x, y in z["polygon"]], np.int32)
            cv2.fillPoly(overlay, [pts], _BGR[kind])
            text = z["name"]
            r = worst.get(z["name"])
            if r:
                text += f"  ·  {catalog.label(r['type'], lang)[:26]}  ·  {fmt_clock(r['seconds'])}"
            labels.append((pts, kind, text))
        img = cv2.addWeighted(overlay, 0.22, img, 0.78, 0)
        for pts, kind, _ in labels:
            cv2.polylines(img, [pts], True, _BGR[kind], 2, cv2.LINE_AA)
        for x1, y1, x2, y2 in people:
            cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)), (255, 255, 255), 1, cv2.LINE_AA)
        for x1, y1, x2, y2, name, conf, risk in list(self.vision.last_signals):   # what the detectors flagged on this frame
            col = (0, 140, 255) if risk else (200, 160, 40)
            cv2.rectangle(img, (int(x1 * sx), int(y1 * sy)), (int(x2 * sx), int(y2 * sy)), col, 2, cv2.LINE_AA)
        draft = list(self.draft)
        if draft:
            dp = np.array([[int(x * w), int(y * h)] for x, y in draft], np.int32)
            if len(dp) > 1:
                cv2.polylines(img, [dp], False, (255, 255, 255), 2, cv2.LINE_AA)
            for p in dp:
                cv2.circle(img, tuple(int(v) for v in p), 5, (255, 255, 255), -1, cv2.LINE_AA)
                cv2.circle(img, tuple(int(v) for v in p), 7, (129, 185, 16), 2, cv2.LINE_AA)
        pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        dr = ImageDraw.Draw(pil)
        for pts, kind, text in labels:
            x, y = int(pts[:, 0].min()), int(pts[:, 1].min())
            tw = dr.textlength(text, font=mon._font)
            y = max(4, y - 28)
            dr.rounded_rectangle((x, y, x + tw + 18, y + 24), 12, fill=tuple(_BGR[kind][::-1]))
            dr.text((x + 9, y + 3), text, font=mon._font, fill=(11, 18, 32))
        self.preview = (self.preview[0] + 1, pil)


class Monitor:
    """One site, one or many cameras. Every camera has its own Feed; the risk engine, alerts and platform link are shared."""

    def __init__(self, detectors, defaults):
        self.detectors, self.defaults = detectors, defaults
        self.stop_ev = threading.Event()
        self.lock = threading.Lock()
        self.infer_lock = threading.Lock()
        self.registered = False
        self.cloud = None
        self.reminders = None
        self.snap = None
        self.feeds = {}
        self.selected = None
        self.preview_size = (960, 540)
        self.zones = []
        self.last_sync = 0.0
        self.max_width = int(defaults["camera"].get("max_width", 1280) or 0)
        self.view = "single"                          # single | grid
        self.wall_cfg = {"page": 0, "cols": 3, "rows": 3, "only_risks": False}
        self.wall = (0, None, {}, 1, 0)                # (id, image, tile rectangles, pages, page)
        self.ema_infer = None                          # seconds one picture takes to analyse (moving average)
        self.base_interval = float(defaults["camera"].get("sample_interval", 1.0))
        self._seen_sent = -1
        self._pending = False
        self._font = _font(14)

    # the zone being drawn belongs to the camera on screen
    @property
    def draft(self):
        f = self.feeds.get(self.selected)
        return f.draft if f else []

    @draft.setter
    def draft(self, pts):
        f = self.feeds.get(self.selected)
        if f:
            f.draft = list(pts)

    # ------------------------------------------------------------------ lifecycle
    def start(self, rid, name, feeds, zones, cloud, telegram=None):
        """feeds = [(camera entry, opened capture or None, opener)]. A camera that could not be opened keeps retrying in the background."""
        self.stop()
        self.stop_ev = threading.Event()
        self.rid, self.name, self.cloud = rid, name, cloud
        first = feeds[0][0]["id"]
        self.zones = [{**z, "camera": z.get("camera") or first} for z in zones]     # zones saved before multi-camera belong to the first camera
        self.snap, self._seen_sent = None, -1
        self.last_sync = time.time()
        d = data_dir() / "sites" / rid
        d.mkdir(parents=True, exist_ok=True)
        self.store = Store(str(d / "veero.db"))
        tg = {**(self.defaults.get("telegram") or {}), **{k: v for k, v in (telegram or {}).items() if v}}
        self.notifier = Notifier(tg, self.defaults["language"], name)
        self.registered = bool(cloud and cloud.register(rid, name))
        self._build_engine()
        self.blur = self.defaults["privacy"].get("blur_faces", True)
        self.feeds = {cam["id"]: Feed(self, cam, cap, opener) for cam, cap, opener in feeds}
        self.selected = first
        if cloud:
            self.reminders = Reminders(cloud, self.notifier, rid, self.defaults["language"])
            self.reminders.start()
        self.view = "grid" if len(self.feeds) > 1 else "single"
        for f in self.feeds.values():
            f.start()
        threading.Thread(target=self._housekeeping, daemon=True, name="housekeeping").start()
        threading.Thread(target=self._wall_loop, daemon=True, name="wall").start()

    def stop(self):
        self.stop_ev.set()
        if self.reminders:
            self.reminders.stop()
            self.reminders = None
        for f in list(self.feeds.values()):
            for t in f.threads:
                t.join(timeout=1.5)
            if f.cap is not None:
                f.cap.release()
                f.cap = None
        self.feeds, self.snap, self.selected = {}, None, None

    def select(self, cam_id):
        if cam_id in self.feeds:
            self.selected = cam_id

    # ------------------------------------------------------------------ scheduling: many cameras share one PC
    def note_infer(self, dt):
        self.ema_infer = dt if self.ema_infer is None else 0.8 * self.ema_infer + 0.2 * dt

    def revisit(self):
        """Seconds between two analyses of the same camera. 1 s with a few cameras; longer when many cameras share the PC,
        so that the PC is never overloaded: every camera is still watched, just less often."""
        return capacity.revisit_interval(len(self.feeds), (self.ema_infer or 0.05) * 1000, self.base_interval)

    def visible_ids(self):
        if self.view == "grid":
            return set(self.wall_ids()[0])
        return {self.selected} if self.selected else set()

    # ------------------------------------------------------------------ the camera wall
    def set_view(self, view):
        self.view = "grid" if view == "grid" else "single"

    def set_wall(self, page=None, cols=None, rows=None, only_risks=None):
        c = self.wall_cfg
        if cols is not None and rows is not None and (cols, rows) != (c["cols"], c["rows"]):
            c["cols"], c["rows"], c["page"] = cols, rows, 0
        if page is not None:
            c["page"] = page
        if only_risks is not None and only_risks != c["only_risks"]:
            c["only_risks"], c["page"] = only_risks, 0

    def wall_ids(self):
        """-> (ids on the current page, pages, page). 'Risks only' keeps the cameras with an open risk."""
        c = self.wall_cfg
        ids = list(self.feeds)
        if c["only_risks"]:
            busy = {r.get("camera") for r in (self.snap or {}).get("risks", [])}
            ids = [i for i in ids if i in busy]
        shown, pages, page = wall.page_ids(ids, c["page"], c["cols"] * c["rows"])
        c["page"] = page
        return shown, pages, page

    def _wall_loop(self):
        while not self.stop_ev.wait(0.15):
            if self.view != "grid":
                continue
            try:
                shown, pages, page = self.wall_ids()
                tiles = [self.feeds[i].tile() for i in shown if i in self.feeds]
                c = self.wall_cfg
                img, rects = wall.compose_wall(tiles, self.preview_size, c["cols"], c["rows"], self._font)
                self.wall = (self.wall[0] + 1, img, rects, pages, page)
            except Exception as e:
                print(f"[wall] {e}", flush=True)

    def get_wall(self, last_id):
        """-> (id, image, rects, pages, page) when there is a new picture, else None."""
        w = self.wall
        return w if w[0] != last_id and w[1] is not None else None

    def _on_event(self, ev):
        self.store.add(ev)
        self.notifier.handle(ev)
        if self.cloud:
            self.cloud.push_event(self.rid, ev)

    def _build_engine(self):
        self.engine = RiskEngine(self.zones, self.defaults.get("thresholds"), self._on_event, camera="CAM-01")
        self.meta = {"id": self.rid, "site": self.name, "mode": "live", "speed": 1, "language": self.defaults["language"]}

    def set_zones(self, zones):
        with self.lock:
            first = next(iter(self.feeds), None)
            self.zones = [{**z, "camera": z.get("camera") or first} for z in zones]
            for f in self.feeds.values():
                f.vision.zones = f.zones()
            self._pending = True

    # ------------------------------------------------------------------ analysis results of any camera
    def analysed(self, feed, dets, now):
        with self.lock:
            if self._pending:
                self._pending = False
                self._build_engine()
            if self.cloud:
                self.engine.set_acks(self.cloud.acks.get(self.rid, {}))
            self.engine.cfg["grace"] = max(self.engine.cfg["grace"], 1.6 * self.revisit())     # a camera seen every 8 s must not look "lost" in between
            self.engine.update(now, dets, camera=feed.id)
            snap = self.engine.snapshot()
        snap["meta"] = {**self.meta, "generated_at": now}
        self.snap = snap
        if self.cloud:
            self.cloud.push_state(self.rid, self.name, snap)
            if self.cloud.sent_states != self._seen_sent:
                self._seen_sent, self.last_sync = self.cloud.sent_states, now

    def _housekeeping(self):
        """Keeps the platform link alive (and retries registering) even before the first picture is analysed."""
        last_reg = 0.0
        while not self.stop_ev.wait(2.0):
            now = time.time()
            if self.cloud and not self.registered and now - last_reg > 10:
                last_reg = now
                self.registered = bool(self.cloud.register(self.rid, self.name))

    # ------------------------------------------------------------------ status for the window
    def status(self):
        now = time.time()
        if not self.cloud:
            plat = "off"
        elif getattr(self.cloud, "refused", False):
            plat = "refused"
        elif not self.registered:
            plat = "retrying"
        else:
            plat = "ok" if now - self.last_sync < 15 else "retrying"
        k = (self.snap or {}).get("kpi") or {}
        states = [f.state for f in self.feeds.values()]
        live = states.count("live")
        cam = "off" if not states else "live" if live == len(states) else "partial" if live else "reconnecting"
        return {"camera": cam, "cams_live": live, "cams_total": len(states), "revisit": round(self.revisit(), 1), "platform": plat, "last_sync": self.last_sync,
                "alerts": k.get("alerts", 0), "sent": getattr(self.cloud, "sent_states", 0) if self.cloud else 0}

    def get_preview(self, last_id):
        f = self.feeds.get(self.selected)
        if not f:
            return None
        pid, img = f.preview
        return (pid, img) if pid != last_id and img is not None else None
