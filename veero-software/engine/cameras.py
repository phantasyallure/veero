"""Every kind of camera Veero can read, and how to turn "brand + address + login + channel" into a video address.

All cameras end up as a video stream address (RTSP / HTTP) the PC reads over the local network:

  * IP camera ......... digital camera on the network (cable, PoE or WiFi). One address per camera.
  * DVR / XVR / NVR ... a recorder box. ANALOG cameras (AHD / TVI / CVI, with a coax cable) plug into a DVR or XVR, which digitises
                        them; IP cameras can plug into an NVR. The PC talks to the RECORDER, one numbered CHANNEL per camera.
  * Phone ............. IP Webcam / DroidCam apps.   * USB .... a webcam plugged into this PC.
  * Video address ..... any RTSP / HTTP address typed by hand (cameras not listed here).

Picture quality (2 MP, 5 MP, 8 MP), infrared / night mode, white-light "torch" and sound change nothing in how a camera is connected:
Veero reads ~1 picture per second and ignores sound. High resolutions only cost PC power, so the SUB stream is recommended.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, urlparse

KINDS = {
    "ip": "IP camera (network cable, PoE or WiFi)",
    "recorder": "DVR / XVR / NVR (analog cameras or IP cameras on a recorder)",
    "phone": "Phone (IP Webcam / DroidCam)",
    "usb": "USB or built-in webcam",
    "url": "I have the full video address (RTSP / HTTP)",
    "file": "A video file (to try Veero without a camera)",
    "auto": "I don't know: auto-detect from the IP address",
}


def _dahua(n, sub):
    return f"/cam/realmonitor?channel={n}&subtype={1 if sub else 0}"


def _hik(n, sub):
    return f"/Streaming/Channels/{n}{'02' if sub else '01'}"          # channel 1: 101 (main) / 102 (sub); channel 12: 1201 / 1202


def _uniview(n, sub):
    return f"/unicast/c{n}/s{1 if sub else 0}/live"


def _reolink(n, sub):
    return f"/h264Preview_{n:02d}_{'sub' if sub else 'main'}"


def _tapo(n, sub):
    return f"/stream{2 if sub else 1}"


def _axis(n, sub):
    return "/axis-media/media.amp?videocodec=h264" + (f"&camera={n}" if n > 1 else "") + ("&resolution=640x360" if sub else "")


def _foscam(n, sub):
    return "/videoSub" if sub else "/videoMain"


def _xmeye(n, sub, user="", password=""):
    return f"/user={user}&password={password}&channel={n}&stream={1 if sub else 0}.sdp?real_stream"


# key -> (label, default port, path builder, note)
BRANDS = {
    "dahua": ("Dahua · Imou · Amcrest · Lorex · CP Plus · Intelbras (DMSS)", 554, _dahua,
              "Dahua recorders: channel 1 = first camera. RTSP is on by default (port 554)."),
    "hikvision": ("Hikvision · HiLook · Annke · Swann · Hiwatch", 554, _hik,
                  "Recorders: channel 1 = first camera (101), channel 2 = 201..."),
    "uniview": ("Uniview (UNV)", 554, _uniview, ""),
    "reolink": ("Reolink", 554, _reolink, "Enable RTSP in the camera or NVR network settings first."),
    "tapo": ("TP-Link Tapo / VIGI", 554, _tapo, "Create a 'camera account' in the Tapo app first (Advanced settings)."),
    "axis": ("Axis", 554, _axis, ""),
    "foscam": ("Foscam", 554, _foscam, ""),
    "xmeye": ("XMEye / NetSurveillance / generic Chinese DVR or camera", 554, _xmeye,
              "Typical for 'no-name' DVRs. The login is part of the address (handled for you)."),
    "generic": ("Other camera (ONVIF / generic)", 554, lambda n, sub: f"/stream{2 if sub else 1}",
                "Tries /stream1. If it does not open, use 'full video address' with the address from your camera's manual."),
}


def brand_labels():
    return {k: v[0] for k, v in BRANDS.items()}


def enc(s):
    """Percent-encode a user name or password so that characters like @ : / # do not break the address."""
    return quote(str(s or ""), safe="")


def parse_channels(text, limit=64):
    """'1-4,6' -> [1, 2, 3, 4, 6]   ('all 8' / '8' -> 1..8).  Raises ValueError with a human message."""
    t = (text or "").strip().lower().replace("all", "").strip()
    if not t:
        raise ValueError("Enter the channel numbers, for example 1-4 or 1,3,5.")
    if t.isdigit():
        n = int(t)
        out = list(range(1, n + 1)) if n > 1 and "all" in (text or "").lower() else [n]
    else:
        out = []
        for part in re.split(r"[,\s;]+", t):
            if not part:
                continue
            m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a > b:
                    a, b = b, a
                out += list(range(a, b + 1))
            elif part.isdigit():
                out.append(int(part))
            else:
                raise ValueError(f"'{part}' is not a channel number. Example: 1-4 or 1,3,5.")
    out = sorted(dict.fromkeys(out))
    if not out or out[0] < 1 or out[-1] > limit:
        raise ValueError(f"Channels must be between 1 and {limit}.")
    return out


def build_url(brand, host, user="", password="", channel=1, sub=True, port=None):
    """Brand + recorder/camera address + login + channel -> RTSP address."""
    if brand not in BRANDS:
        raise ValueError(f"unknown brand {brand!r}")
    host = (host or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9.\-]+", host):
        raise ValueError("That doesn't look like an IP address. Example: 192.168.1.108")
    _, dport, path, _ = BRANDS[brand]
    port = int(port or dport)
    if brand == "xmeye":
        return f"rtsp://{host}:{port}{_xmeye(channel, sub, enc(user), enc(password))}"
    creds = f"{enc(user)}:{enc(password)}@" if user else ""
    return f"rtsp://{creds}{host}:{port}{path(channel, sub)}"


def mask_url(u):
    """Hide passwords when a camera address is shown on screen or in logs."""
    u = re.sub(r"(^|//)([^:/@\s]*:)[^@/\s]*@", r"\1\2•••@", str(u))       # rtsp://user:pass@host  and  user:pass@host
    return re.sub(r"(password=)[^&]*", r"\1•••", u)


def mp_label(w, h):
    mp = (w * h) / 1e6
    if mp >= 7.0:
        return "8 MP"
    if mp >= 4.6:
        return "5 MP"
    if mp >= 3.4:
        return "4 MP"
    if mp >= 1.8:
        return "2 MP"
    if mp >= 0.8:
        return "1 MP (HD)"
    return "SD"


def new_id(existing):
    used = {c["id"] for c in existing}
    n = 1
    while f"CAM-{n:02d}" in used:
        n += 1
    return f"CAM-{n:02d}"


def make_cameras(kind, existing=(), name="", brand="dahua", host="", user="", password="", port=None, channels="1", sub=True, text=""):
    """The camera entries to save for what the person filled in the 'Add a camera' window.
    A recorder gives one entry per channel. Raises ValueError with a human message."""
    kind = kind if kind in KINDS else "auto"
    existing = list(existing)
    out = []

    def add(label, **kw):
        cam = {"id": new_id(existing + out), "name": label, "kind": kind, **kw}
        out.append(cam)

    base = (name or "").strip()
    if kind in ("ip", "recorder"):
        chans = parse_channels(channels) if kind == "recorder" else [1]
        for n in chans:
            label = (f"{base} {n}" if len(chans) > 1 else base) if base else (f"Channel {n}" if kind == "recorder" else "")
            add(label or new_id(existing + out), brand=brand, url=build_url(brand, host, user, password, n, sub, port), channel=n, sub=bool(sub))
    elif kind == "phone":
        host = (host or "").strip()
        if not host:
            raise ValueError("Enter the phone's address shown in the app, for example 192.168.1.25:8080")
        add(base, text=host)
        out[-1]["kind"] = "auto"                 # the auto-detector knows the phone apps' ports (8080, 4747)
    elif kind == "usb":
        t = (text or "0").strip()
        if not t.isdigit():
            raise ValueError("Enter the webcam number: 0 for the first one, 1 for the second...")
        add(base, url=int(t), text=t)
    elif kind == "file":
        u = (text or "").strip().strip('"')
        if not u:
            raise ValueError("Choose a video file.")
        add(base, url=u)
    elif kind == "url":
        u = (text or "").strip()
        if not re.match(r"^(rtsp|rtsps|http|https)://", u, re.I):
            raise ValueError("The address must start with rtsp:// or http://")
        add(base, url=u)
    else:
        if not (host or text or "").strip():
            raise ValueError("Enter the camera's IP address, for example 192.168.1.25")
        add(base, text=(host or text).strip())
    for c in out:
        c["name"] = c["name"] or c["id"]
    return out


def describe(cam):
    """Short line for the camera list: what it is and where (password hidden)."""
    if cam.get("kind") == "usb":
        return f"USB webcam {cam.get('text', '0')}"
    if cam.get("kind") == "file":
        return f"File · {Path(str(cam.get('url'))).name}"
    if cam.get("url") not in (None, ""):
        u = urlparse(str(cam["url"]))
        brand = BRANDS.get(cam.get("brand"), (cam.get("brand") or "",))[0].split(" · ")[0]
        where = u.hostname or mask_url(cam["url"])
        ch = f" · channel {cam['channel']}" if cam.get("kind") == "recorder" else ""
        return f"{brand + ' · ' if brand else ''}{where}{ch}"
    return mask_url(cam.get("text", ""))


def normalize(site_cfg):
    """Camera list of a site from config.yaml (headless mode). Accepts:
         cameras: [ {id, name, url: rtsp://...}
                    {id, name, brand: dahua, host: 192.168.1.108, user, password, channel: 2, stream: sub|main, port}
                    {id, name, source: http://phone:8080/video | 0}  ]
       or the old single  camera: {source: ...}.  Returns [{id, name, kind, url|text}]."""
    raw = site_cfg.get("cameras")
    if not raw:
        src = (site_cfg.get("camera") or {}).get("source")
        raw = [{"id": "CAM-01", "name": (site_cfg.get("camera") or {}).get("name", "CAM-01"), "source": src}] if src not in (None, "") else []
    out = []
    for i, c in enumerate(raw, 1):
        cid = str(c.get("id") or f"CAM-{i:02d}")
        name = c.get("name") or cid
        if c.get("brand"):
            url = build_url(c["brand"], c.get("host"), c.get("user", ""), c.get("password", ""), int(c.get("channel", 1)),
                            str(c.get("stream", "sub")).lower() != "main", c.get("port"))
            out.append({"id": cid, "name": name, "kind": "recorder" if c.get("channel") else "ip", "brand": c["brand"], "url": url})
        elif c.get("url"):
            out.append({"id": cid, "name": name, "kind": "url", "url": str(c["url"])})
        elif c.get("source") not in (None, ""):
            s = c["source"]
            if not isinstance(s, int) and not str(s).isdigit() and Path(str(s)).is_file():
                out.append({"id": cid, "name": name, "kind": "file", "url": str(s)})
            elif isinstance(s, int) or str(s).isdigit():
                out.append({"id": cid, "name": name, "kind": "usb", "url": int(s), "text": str(s)})
            else:
                out.append({"id": cid, "name": name, "kind": "auto", "text": str(s)})
        else:
            raise ValueError(f"camera {cid}: give a url, a source, or brand + host")
    ids = [c["id"] for c in out]
    if len(set(ids)) != len(ids):
        raise ValueError("camera ids must be unique")
    return out


def advice(width, height, sub, gray=False):
    """Plain-language hints after a successful test."""
    tips = []
    mp = width * height / 1e6
    if mp > 2.6 and not sub:
        tips.append("High-resolution main stream: Veero looks at about one picture per second, so the SUB stream is enough and keeps the PC light.")
    if width < 640:
        tips.append("Very small picture: small objects (a helmet, a phone) may be missed. If you can, raise the sub-stream resolution in the recorder.")
    if gray:
        tips.append("Black-and-white picture (night / infrared mode): detection works, but colour-based cases (vests, dirt) are less reliable at night.")
    return tips
