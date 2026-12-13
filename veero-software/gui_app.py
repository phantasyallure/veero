"""Veero - desktop app.

Type the camera's IP address -> the app finds the video stream, links the site to the Veero platform and starts
watching for HSE risks and quality issues. The HSE manager, the quality manager and the administration see everything
on the platform.

  python gui_app.py          (or double-click Veero.exe after running build.bat)
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from urllib.parse import urlparse

import customtkinter as ctk
from PIL import ImageTk

from engine import cameras, catalog, wall
from engine.cloud import Cloud
from engine.desktop import (CameraError, Monitor, Settings, SetupError, app_dir, find_weights, fmt_clock, load_defaults, open_camera,
                            pair_check, site_url, test_camera, zone_kind)
from engine.risks import BUILTIN

# ------------------------------------------------------------------ design tokens
C = {
    "bg": "#F3F6FA", "card": "#FFFFFF", "card2": "#F1F5FA", "line": "#E2E8F0", "video": "#E9EEF5",
    "text": "#0F2238", "text2": "#34475E", "muted": "#7A8AA0",
    "primary": "#102D50", "primary_h": "#1B4373", "on_primary": "#FFFFFF",
    "accent": "#00A89F", "accent_h": "#008F87", "on_accent": "#FFFFFF",
    "amber": "#E8920C", "red": "#D93636", "blue": "#2F80D0", "violet": "#7C5CD6",
}
CHIP = {  # zone state -> (background, text colour, label)
    "ok": ("#DFF5F2", "#0A8A82", "OK"), "warn": ("#FFF0D3", "#A86400", "Risk"), "critical": ("#FDE3E3", "#C62828", "Critical"),
}
DOMAIN_TAG = {"hse": ("HSE", "#A86400"), "quality": ("Quality", "#0A8A82")}
_fonts = {}


def F(size=13, weight="normal"):
    if (size, weight) not in _fonts:
        _fonts[(size, weight)] = ctk.CTkFont(family="Segoe UI", size=size, weight=weight)
    return _fonts[(size, weight)]


def host_key(src):
    return f"cam{src}" if isinstance(src, int) else (urlparse(src).hostname or str(src))


class Dot(ctk.CTkFrame):
    """Round status dot (a rounded empty frame); recolour with configure(text_color=...)."""

    def __init__(self, master, size=10, color=None, **kw):
        super().__init__(master, width=size, height=size, corner_radius=size // 2, fg_color=color or C["muted"], **kw)

    def configure(self, **kw):
        if "text_color" in kw:
            kw["fg_color"] = kw.pop("text_color")
        super().configure(**kw)


class Pill(ctk.CTkFrame):
    """Small status badge: coloured dot + text"""

    def __init__(self, master, text):
        super().__init__(master, fg_color=C["card"], corner_radius=20, border_width=1, border_color=C["line"])
        self.dot = Dot(self, 9)
        self.txt = ctk.CTkLabel(self, text=text, font=F(12), text_color=C["text2"])
        self.dot.pack(side="left", padx=(12, 4), pady=6)
        self.txt.pack(side="left", padx=(0, 13))
        self._last = None

    def set(self, color, text):
        if self._last != (color, text):
            self._last = (color, text)
            self.dot.configure(text_color=color)
            self.txt.configure(text=text)


def card(master, **kw):
    return ctk.CTkFrame(master, fg_color=C["card"], corner_radius=16, border_width=1, border_color=C["line"], **kw)


def secondary_btn(master, text, command, **kw):
    return ctk.CTkButton(master, text=text, command=command, height=36, corner_radius=10, font=F(12, "bold"),
                         fg_color=C["card2"], hover_color="#E6ECF5", text_color=C["text"], border_width=1,
                         border_color=C["line"], text_color_disabled="#AEB9C9", **kw)


class VeeroApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("light")
        self.title("Veero")
        self.configure(fg_color=C["bg"])
        w, h = 1200, min(830, self.winfo_screenheight() - 90)
        self.geometry(f"{w}x{h}+{max(0, (self.winfo_screenwidth() - w) // 2)}+{max(0, (self.winfo_screenheight() - h) // 3)}")
        self.minsize(1080, 680)
        self.after(250, self._set_icon)

        self.settings = Settings()
        self.defaults, raw = load_defaults()
        if (raw or {}).get("platform_url"):   # config.yaml next to the app tells where the platform lives
            self.settings.update(site_url=str(raw["platform_url"]).strip().rstrip("/"))
        self._first_run_import(raw)
        self.cams = self._load_cams()
        self.sel = self.cams[0]["id"] if self.cams else None
        self._cam_dots = {}
        self.ui_q = queue.Queue()
        self.detectors, self.model_err, self.problems, self.model_ready = [], None, [], threading.Event()
        self.available = set(BUILTIN)
        self.monitor = None
        self.cloud, self._cloud_key = None, None
        self.connected = self.busy = self.drawing = False
        self._pid, self._img, self._img_size, self._row_ids, self._rows = 0, None, (1, 1), None, {}
        self._rects = {}
        self._slow = 0.0

        self._build()
        self.refresh_platform_hint()
        threading.Thread(target=self._load_model, daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(33, self._tick)

    # ------------------------------------------------------------------ startup helpers
    def _set_icon(self):
        if os.name != "nt":
            return
        for base in (Path(getattr(sys, "_MEIPASS", ".")), app_dir(), Path(__file__).resolve().parent):
            p = base / "assets" / "veero.ico"
            if p.exists():
                try:
                    self.iconbitmap(str(p))
                except tk.TclError:
                    pass
                return

    def _logo_image(self, size):
        """The Veero V-eye logo (assets/veero-mark.png), or None if it cannot be loaded."""
        from PIL import Image
        for base in (Path(getattr(sys, "_MEIPASS", ".")), app_dir(), Path(__file__).resolve().parent):
            p = base / "assets" / "veero-mark.png"
            if p.exists():
                try:
                    img = Image.open(p).convert("RGBA")
                    return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
                except Exception:
                    return None
        return None

    def _first_run_import(self, raw):
        """Carry over the site already described in config.yaml (so nothing has to be re-entered)."""
        s = self.settings
        rs = (raw or {}).get("sites") or []
        if s.get("site_id") or not rs:
            return
        r = rs[0]
        upd = {"site_id": r.get("id"), "site_name": r.get("name", "")}
        try:
            cams = cameras.normalize(r)
            if cams:
                upd["cameras"] = cams
        except ValueError:
            pass
        if r.get("zones"):
            upd["zones"] = r["zones"]
        if any((r.get("telegram") or {}).values()):
            upd["telegram"] = r["telegram"]
        s.update(**upd)

    def _load_cams(self):
        """Saved cameras. Settings written by the one-camera version (a single address) become CAM-01."""
        s = self.settings
        if s.get("cameras"):
            return list(s.get("cameras"))
        if s.get("camera"):
            return [{"id": "CAM-01", "name": "CAM-01", "kind": "auto", "text": str(s.get("camera"))}]
        return []

    def _save_cams(self):
        self.settings.update(cameras=self.cams)

    def _load_model(self):
        try:
            from engine.vision import available_types, load_detectors
            self.detectors, self.problems = load_detectors(self.defaults, resolve=find_weights)
            self.available = available_types(self.detectors)
        except Exception as e:
            self.model_err = str(e)
        self.model_ready.set()

    def post(self, fn):
        self.ui_q.put(fn)

    # ------------------------------------------------------------------ layout
    def _build(self):
        # ---- header
        head = ctk.CTkFrame(self, fg_color="transparent", height=68)
        head.pack(fill="x", padx=28, pady=(18, 6))
        mark = self._logo_image(44)
        if mark:
            ctk.CTkLabel(head, text="", image=mark, width=44, height=44).pack(side="left")
        else:   # logo file not found: plain "V" badge
            logo = ctk.CTkFrame(head, width=40, height=40, corner_radius=12, fg_color=C["primary"])
            logo.pack(side="left")
            logo.pack_propagate(False)
            ctk.CTkLabel(logo, text="V", font=F(22, "bold"), text_color=C["on_primary"]).pack(expand=True)
        tb = ctk.CTkFrame(head, fg_color="transparent")
        tb.pack(side="left", padx=14)
        ctk.CTkLabel(tb, text="Veero", font=F(22, "bold"), text_color=C["text"]).pack(anchor="w")
        self.pill_cam, self.pill_plat, self.pill_ai = Pill(head, "Camera offline"), Pill(head, "Platform"), Pill(head, "AI engine")
        for p in (self.pill_cam, self.pill_plat, self.pill_ai):
            p.pack(side="right", padx=(0, 10))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=(8, 24))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        left = ctk.CTkScrollableFrame(body, fg_color="transparent", width=322, corner_radius=0)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 14))
        left.grid_columnconfigure(0, weight=1)
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        self._build_connect(left)
        self._build_platform(left)
        self._build_tables(left)
        self._build_live(right)

    def _entry(self, parent, ph):
        return ctk.CTkEntry(parent, height=42, corner_radius=10, fg_color=C["bg"], border_color=C["line"], border_width=1,
                            text_color=C["text"], placeholder_text=ph, placeholder_text_color=C["muted"], font=F(13))

    def _build_connect(self, left):
        c = card(left)
        c.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        ctk.CTkLabel(c, text="Connect your cameras", font=F(16, "bold"), text_color=C["text"]).pack(anchor="w", padx=20, pady=(14, 8))
        ctk.CTkLabel(c, text="Site ID", font=F(12, "bold"), text_color=C["text2"]).pack(anchor="w", padx=20)
        self.id_e = self._entry(c, "from the administration portal")
        self.id_e.pack(fill="x", padx=20, pady=(5, 8))
        ctk.CTkLabel(c, text="Pairing code", font=F(12, "bold"), text_color=C["text2"]).pack(anchor="w", padx=20)
        self.code_e = self._entry(c, "XXXX-XXXX-XXXX")
        self.code_e.pack(fill="x", padx=20, pady=(5, 8))
        ctk.CTkLabel(c, text="ID and code: administration portal › Compte.",
                     font=F(11), text_color=C["muted"], wraplength=290, justify="left").pack(anchor="w", padx=20, pady=(0, 10))
        top = ctk.CTkFrame(c, fg_color="transparent")
        top.pack(fill="x", padx=20)
        ctk.CTkLabel(top, text="Cameras", font=F(12, "bold"), text_color=C["text2"]).pack(side="left")
        self.cam_count = ctk.CTkLabel(top, text="0", font=F(12), text_color=C["muted"])
        self.cam_count.pack(side="right")
        self.cam_list = ctk.CTkFrame(c, fg_color="transparent")
        self.cam_list.pack(fill="x", padx=20, pady=(6, 6))
        self.btn_addcam = secondary_btn(c, "+  Add a camera or a DVR / XVR", self.add_camera)
        self.btn_addcam.pack(fill="x", padx=20, pady=(0, 12))
        if self.settings.get("site_id"):
            self.id_e.insert(0, self.settings.get("site_id"))
        if self.settings.get("pair_code"):
            self.code_e.insert(0, self.settings.get("pair_code"))
        self.btn_connect = ctk.CTkButton(c, text="Connect", command=self.toggle_connection, height=46, corner_radius=12,
                                         font=F(14, "bold"), fg_color=C["primary"], hover_color=C["primary_h"],
                                         text_color=C["on_primary"], text_color_disabled="#AEB9C9")
        self.btn_connect.pack(fill="x", padx=20)
        self.msg = ctk.CTkLabel(c, text="", font=F(12), text_color=C["muted"], wraplength=290, justify="left", anchor="w")
        self.msg.pack(fill="x", padx=20, pady=(8, 12))
        self.id_e.bind("<Return>", lambda e: self.toggle_connection())
        self.code_e.bind("<Return>", lambda e: self.toggle_connection())
        self._render_cams()

    # ------------------------------------------------------------------ camera list
    def _render_cams(self):
        for w in self.cam_list.winfo_children():
            w.destroy()
        self._cam_dots = {}
        self.cam_count.configure(text=str(len(self.cams)))
        if not self.cams:
            ctk.CTkLabel(self.cam_list, text="No camera yet. Add your IP cameras or your DVR / XVR.", font=F(11),
                         text_color=C["muted"], wraplength=270, justify="left", anchor="w").pack(anchor="w", pady=4)
        for cam in self.cams:
            row = ctk.CTkFrame(self.cam_list, fg_color=C["card2"], corner_radius=10, height=46)
            row.pack(fill="x", pady=3)
            row.pack_propagate(False)
            dot = Dot(row, 9)
            dot.pack(side="left", padx=(10, 2))
            self._cam_dots[cam["id"]] = dot
            box = ctk.CTkFrame(row, fg_color="transparent")
            box.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(box, text=cam.get("name") or cam["id"], font=F(12, "bold"), text_color=C["text"], anchor="w").pack(anchor="w")
            ctk.CTkLabel(box, text=cameras.describe(cam), font=F(10), text_color=C["muted"], anchor="w").pack(anchor="w")
            if not self.connected:
                ctk.CTkButton(row, text="x", width=26, height=26, corner_radius=8, fg_color="transparent", hover_color="#FEE2E2",
                              text_color=C["muted"], font=F(12), command=lambda i=cam["id"]: self.remove_camera(i)).pack(side="right", padx=(0, 6))
        self.btn_addcam.configure(state="disabled" if self.connected else "normal")

    def add_camera(self):
        if not self.connected:
            CameraDialog(self)

    def remove_camera(self, cid):
        self.cams = [c for c in self.cams if c["id"] != cid]
        self.sel = self.cams[0]["id"] if self.cams else None
        self._save_cams()
        self._render_cams()

    def _select_cam(self, name):
        cid = next((c["id"] for c in self.cams if (c.get("name") or c["id"]) == name), None)
        if cid and self.monitor:
            self._open_camera_view(cid, stay=True)

    def _open_camera_view(self, cid, stay=False):
        """Show one camera big (used by the camera picker and by a click on a wall tile)."""
        m = self.monitor
        if not m or cid not in m.feeds:
            return
        self.sel = cid
        m.select(cid)
        if not stay or m.view == "grid":
            m.set_view("single")
        name = next((c.get("name") or c["id"] for c in self.cams if c["id"] == cid), cid)
        self.cam_seg.set(name)
        self.view_seg.set("Single")
        if self.drawing:
            self.stop_draw()
        self._reset_video()
        self._apply_view()

    def _step_cam(self, d):
        if not (self.monitor and self.cams):
            return
        ids = [c["id"] for c in self.cams]
        i = ids.index(self.sel) if self.sel in ids else 0
        self._open_camera_view(ids[(i + d) % len(ids)], stay=True)

    def _set_view(self, v):
        if not self.monitor:
            return
        if v == "Wall" and self.drawing:
            self.stop_draw()
        self.monitor.set_view("grid" if v == "Wall" else "single")
        self._reset_video()
        self._apply_view()

    def _apply_view(self):
        """Show the controls that match the current view."""
        for w in (self.view_seg, self.cam_bar, self.grid_bar):
            w.pack_forget()
        if not (self.connected and self.monitor and len(self.cams) > 1):
            return
        self.view_seg.pack(side="left", padx=(18, 8))
        (self.grid_bar if self.monitor.view == "grid" else self.cam_bar).pack(side="left", padx=4)

    def _reset_video(self):
        self._pid = -1
        self._img = None
        self._rects = {}
        self.video.configure(image="")

    def _wall_size(self, label):
        cols, rows = wall.SIZES[label]
        self.monitor.set_wall(cols=cols, rows=rows)

    def _wall_page(self, d):
        self.monitor.set_wall(page=self.monitor.wall_cfg["page"] + d)

    def _wall_risks(self):
        self.monitor.set_wall(only_risks=bool(self.risk_sw.get()))

    def _build_platform(self, left):
        c = card(left)
        c.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        top = ctk.CTkFrame(c, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(10, 0))
        self.plat_dot = Dot(top, 10)
        self.plat_dot.pack(side="left")
        self.plat_main = ctk.CTkLabel(top, text="Not connected", font=F(13, "bold"), text_color=C["text2"], anchor="w")
        self.plat_main.pack(side="left", padx=(6, 0))
        self.plat_sub = ctk.CTkLabel(c, text="", font=F(11), text_color=C["muted"], anchor="w", wraplength=300, justify="left")
        self.plat_sub.pack(fill="x", padx=40, pady=(2, 10))

    def _build_tables(self, left):
        c = card(left, height=290)
        c.grid(row=2, column=0, sticky="ew")
        c.pack_propagate(False)
        top = ctk.CTkFrame(c, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 8))
        ctk.CTkLabel(top, text="Zones to watch", font=F(14, "bold"), text_color=C["text"]).pack(side="left")
        self.tbl_count = ctk.CTkLabel(top, text="0", font=F(12), text_color=C["muted"])
        self.tbl_count.pack(side="right")
        foot = ctk.CTkFrame(c, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=20, pady=(8, 16))
        self.tbl_list = ctk.CTkScrollableFrame(c, fg_color="transparent", corner_radius=0, height=60)
        self.tbl_list.pack(fill="both", expand=True, padx=(12, 8))
        self.tbl_empty = ctk.CTkLabel(self.tbl_list, text="No zones yet.\nConnect your camera, then draw the areas to watch\n(a workshop, a loading dock, a packing line…).",
                                      font=F(12), text_color=C["muted"], justify="center", wraplength=250)
        self.foot_normal, self.foot_draw = ctk.CTkFrame(foot, fg_color="transparent"), ctk.CTkFrame(foot, fg_color="transparent")
        self.btn_draw = secondary_btn(self.foot_normal, "Draw a zone", self.start_draw)
        self.btn_draw.pack(fill="x")
        self.btn_add = ctk.CTkButton(self.foot_draw, text="Add zone", command=self.add_drawn, height=36, corner_radius=10,
                                     font=F(12, "bold"), fg_color=C["primary"], hover_color=C["primary_h"], text_color=C["on_primary"])
        self.btn_add.pack(side="left", expand=True, fill="x", padx=(0, 4))
        secondary_btn(self.foot_draw, "Undo", self.undo_point, width=64).pack(side="left", padx=4)
        secondary_btn(self.foot_draw, "Done", self.stop_draw, width=64).pack(side="left", padx=(4, 0))
        self.foot_normal.pack(fill="x")
        self.btn_draw.configure(state="disabled")

    def _build_live(self, right):
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        vc = card(right)
        vc.grid(row=0, column=0, sticky="nsew", pady=(0, 14))
        top = ctk.CTkFrame(vc, fg_color="transparent")
        top.pack(fill="x", padx=22, pady=(16, 10))
        ctk.CTkLabel(top, text="Live view", font=F(16, "bold"), text_color=C["text"]).pack(side="left")
        self.live_tag = ctk.CTkLabel(top, text="OFFLINE", font=F(11, "bold"), text_color=C["muted"])
        self.live_tag.pack(side="right")
        self.live_hint = ctk.CTkLabel(top, text="", font=F(12), text_color=C["accent"])
        self.live_hint.pack(side="right", padx=14)
        # several cameras: Wall (many at once, in pages) or Single (one big picture, used to draw zones)
        self.view_seg = ctk.CTkSegmentedButton(top, values=["Wall", "Single"], command=self._set_view, height=30, font=F(11))
        self.cam_bar = ctk.CTkFrame(top, fg_color="transparent")
        ctk.CTkButton(self.cam_bar, text="<", width=28, height=30, corner_radius=8, fg_color=C["card2"], hover_color="#E6ECF5", text_color=C["text"],
                      command=lambda: self._step_cam(-1)).pack(side="left")
        self.cam_seg = ctk.CTkOptionMenu(self.cam_bar, values=["CAM-01"], command=self._select_cam, height=30, width=150, font=F(11),
                                         fg_color=C["card2"], button_color=C["primary"], text_color=C["text"], dropdown_text_color=C["text"])
        self.cam_seg.pack(side="left", padx=4)
        ctk.CTkButton(self.cam_bar, text=">", width=28, height=30, corner_radius=8, fg_color=C["card2"], hover_color="#E6ECF5", text_color=C["text"],
                      command=lambda: self._step_cam(1)).pack(side="left")
        self.grid_bar = ctk.CTkFrame(top, fg_color="transparent")
        self.size_menu = ctk.CTkOptionMenu(self.grid_bar, values=list(wall.SIZES), command=self._wall_size, width=70, height=30, font=F(11),
                                           fg_color=C["card2"], button_color=C["primary"], text_color=C["text"], dropdown_text_color=C["text"])
        self.size_menu.set("3×3")
        self.size_menu.pack(side="left")
        ctk.CTkButton(self.grid_bar, text="<", width=28, height=30, corner_radius=8, fg_color=C["card2"], hover_color="#E6ECF5", text_color=C["text"],
                      command=lambda: self._wall_page(-1)).pack(side="left", padx=(8, 0))
        self.page_lbl = ctk.CTkLabel(self.grid_bar, text="1 / 1", font=F(11), text_color=C["text2"], width=52)
        self.page_lbl.pack(side="left")
        ctk.CTkButton(self.grid_bar, text=">", width=28, height=30, corner_radius=8, fg_color=C["card2"], hover_color="#E6ECF5", text_color=C["text"],
                      command=lambda: self._wall_page(1)).pack(side="left")
        self.risk_sw = ctk.CTkSwitch(self.grid_bar, text="Risks only", command=self._wall_risks, font=F(11), width=40)
        self.risk_sw.pack(side="left", padx=(10, 0))
        box = ctk.CTkFrame(vc, fg_color=C["video"], corner_radius=12)
        box.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.video_box = box
        self.video = tk.Label(box, bg=C["video"], bd=0, highlightthickness=0)
        self.video.place(relx=0.5, rely=0.5, anchor="center")
        self.video.bind("<Button-1>", self._video_click)
        self.placeholder = ctk.CTkFrame(box, fg_color="transparent")
        ctk.CTkLabel(self.placeholder, text="Your cameras will appear here", font=F(15, "bold"), text_color=C["text2"]).pack(pady=(0, 2))
        ctk.CTkLabel(self.placeholder, text="Add your cameras or your DVR, then press Connect", font=F(12), text_color=C["muted"]).pack()
        self.placeholder.place(relx=0.5, rely=0.5, anchor="center")

        stats = ctk.CTkFrame(right, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew")
        self.stat = {}
        for i, (key, label, color) in enumerate((("open", "Open risks", C["amber"]), ("hse", "HSE", C["red"]),
                                                  ("quality", "Quality", C["accent"]), ("longest", "Longest open", C["blue"]))):
            stats.grid_columnconfigure(i, weight=1, uniform="s")
            t = card(stats)
            t.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 7, 0 if i == 3 else 7))
            r = ctk.CTkFrame(t, fg_color="transparent")
            r.pack(fill="x", padx=18, pady=(14, 0))
            Dot(r, 8, color).pack(side="left", padx=(0, 4))
            ctk.CTkLabel(r, text=label, font=F(12), text_color=C["muted"]).pack(side="left", padx=(6, 0))
            self.stat[key] = ctk.CTkLabel(t, text="—", font=F(28, "bold"), text_color=C["text"], anchor="w")
            self.stat[key].pack(fill="x", padx=18, pady=(2, 14))

    # ------------------------------------------------------------------ messages
    def say(self, text, kind="info"):
        col = {"info": C["muted"], "busy": C["blue"], "ok": C["accent"], "warn": C["amber"], "err": C["red"]}[kind]
        self.msg.configure(text=text, text_color=col)

    def refresh_platform_hint(self):
        if not self.connected:
            self.plat_main.configure(text="Not connected", text_color=C["text2"])
            self.plat_sub.configure(text="Enter the ID and pairing code from the administration portal, then connect a camera.")
            self.plat_dot.configure(text_color=C["muted"])

    # ------------------------------------------------------------------ connect / disconnect
    def toggle_connection(self):
        if self.busy:
            return
        if self.connected:
            self.disconnect()
            return
        rid, code = self.id_e.get().strip().lower(), self.code_e.get().strip()
        if not rid:
            self.say("Enter the site ID from the administration portal.", "err")
            self.id_e.focus()
            return
        if not code:
            self.say("Enter the pairing code from the administration portal (Compte).", "err")
            self.code_e.focus()
            return
        if not self.cams:
            self.say("Add at least one camera first: press “Add a camera or a DVR / XVR”.", "err")
            return
        self.busy = True
        self.btn_connect.configure(state="disabled", text="Connecting…")
        self.say("Starting…", "busy")
        threading.Thread(target=self._connect_worker, args=(rid, code, list(self.cams)), daemon=True).start()

    def _connect_worker(self, rid, code, cams):
        say = lambda m, k="busy": self.post(lambda: self.say(m, k))
        try:
            if not self.model_ready.is_set():
                say("Loading the AI engine…")
            self.model_ready.wait()
            if self.model_err:
                raise SetupError(f"The AI engine could not start: {self.model_err}")
            say("Checking your site…")
            site = site_url(self.settings)
            name = pair_check(site, rid, code)
            from concurrent.futures import ThreadPoolExecutor
            done = [0]

            def open_one(cam):
                try:
                    return cam, open_camera(cam, progress=(lambda m: say(m)) if len(cams) == 1 else None)[1], None
                except CameraError as e:
                    return cam, None, str(e)                 # the camera keeps being retried in the background
                finally:
                    done[0] += 1
                    if len(cams) > 1:
                        say(f"Opening the cameras… {done[0]} of {len(cams)}")
            with ThreadPoolExecutor(max_workers=max(1, min(8, len(cams)))) as ex:        # 90 cameras one by one would take minutes
                results = list(ex.map(open_one, cams))
            feeds = [(cam, cap, lambda c=cam: open_camera(c)[1]) for cam, cap, _ in results]
            failed = [(cam, err) for cam, _, err in results if err]
            if len(failed) == len(cams):
                raise SetupError((f"{failed[0][0].get('name')}: " if len(cams) > 1 else "") + failed[0][1])
            s = self.settings
            s.update(site_name=name, site_id=rid, pair_code=code)
            if self._cloud_key != (site, rid, code):
                self.cloud, self._cloud_key = Cloud(site, {rid: code}), (site, rid, code)
            say("Linking to the platform…")
            if self.monitor is None:
                self.monitor = Monitor(self.detectors, self.defaults)
            ids = {c["id"] for c in cams}
            zones = [{**z, "camera": z.get("camera") if z.get("camera") in ids else cams[0]["id"]} for z in (s.get("zones") or [])]
            self.monitor.start(rid, name, feeds, zones, self.cloud, s.get("telegram"))
            self.post(self._on_connected)
            if failed:
                bad = ", ".join(c.get("name") or c["id"] for c, _ in failed)
                self.post(lambda: self.say(f"Connected, but not reachable yet: {bad}. Veero keeps trying. ({failed[0][1]})", "warn"))
            elif not zones:
                self.post(lambda: self.say("Connected. Now draw the zones to watch: press “Draw a zone”.", "warn"))
            elif self.problems:
                self.post(lambda: self.say("Live and linked. A detection model was skipped: " + self.problems[0], "warn"))
            else:
                say("Live and linked.", "ok")
        except SetupError as e:
            text = str(e)
            self.post(lambda: self._fail(text))
        except Exception as e:  # unexpected - show it instead of dying silently
            text = f"Something went wrong: {e}"
            self.post(lambda: self._fail(text))

    def _apply_zones(self, zones):
        self.monitor.set_zones(zones)
        self.settings.update(zones=zones)

    def _fail(self, text):
        self.busy = False
        self.btn_connect.configure(state="normal", text="Connect")
        self.say(text, "err")

    def _on_connected(self):
        self.busy, self.connected = False, True
        self.btn_connect.configure(state="normal", text="Disconnect", fg_color=C["card2"], hover_color="#FEE2E2",
                                   text_color=C["red"], border_width=1, border_color="#FCA5A5")
        for e in (self.id_e, self.code_e):
            e.configure(state="disabled")
        self.sel = self.cams[0]["id"]
        names = [c.get("name") or c["id"] for c in self.cams]
        self.cam_seg.configure(values=names)
        self.cam_seg.set(names[0])
        self.view_seg.set("Wall" if self.monitor.view == "grid" else "Single")
        self._render_cams()
        self._reset_video()
        self._apply_view()
        self.btn_draw.configure(state="normal")
        self.placeholder.place_forget()

    def disconnect(self):
        self.stop_draw()
        if self.monitor:
            self.monitor.stop()
        self.connected = False
        self.btn_connect.configure(text="Connect", fg_color=C["primary"], hover_color=C["primary_h"],
                                   text_color=C["on_primary"], border_width=0)
        for e in (self.id_e, self.code_e):
            e.configure(state="normal")
        for w in (self.view_seg, self.cam_bar, self.grid_bar):
            w.pack_forget()
        self._render_cams()
        self.btn_draw.configure(state="disabled")
        self.video.configure(image="")
        self._img = None
        self.placeholder.place(relx=0.5, rely=0.5, anchor="center")
        self.say("Disconnected.", "info")
        self.refresh_platform_hint()

    # ------------------------------------------------------------------ tables
    def delete_zone(self, zid):
        if not self.monitor:
            return
        self._apply_zones([z for z in self.monitor.zones if z["id"] != zid])

    def edit_zone(self, zid):
        z = next((z for z in (self.monitor.zones if self.monitor else []) if z["id"] == zid), None)
        if z:
            ZoneDialog(self, z, self.available, self._save_edit)

    def _save_edit(self, zone, name, domain, watch):
        self._apply_zones([{**z, "name": name, "domain": domain, "watch": watch} if z["id"] == zone["id"] else z for z in self.monitor.zones])

    def start_draw(self):
        if not self.connected:
            return
        if self.monitor.view == "grid":                      # zones are drawn on one camera at a time
            self._open_camera_view(self.sel or next(iter(self.monitor.feeds)))
        self.drawing = True
        self.monitor.draft = []
        self.foot_normal.pack_forget()
        self.foot_draw.pack(fill="x")
        self.video.configure(cursor="crosshair")
        self.live_hint.configure(text="Click the corners of the zone, then “Add zone”")

    def stop_draw(self):
        self.drawing = False
        if self.monitor:
            self.monitor.draft = []
        self.foot_draw.pack_forget()
        self.foot_normal.pack(fill="x")
        self.video.configure(cursor="")
        self.live_hint.configure(text="")

    def _video_click(self, ev):
        if not (self.monitor and self._img is not None):
            return
        iw, ih = self._img_size
        ox, oy = (self.video.winfo_width() - iw) / 2, (self.video.winfo_height() - ih) / 2
        if self.monitor.view == "grid":                      # a click on a tile opens that camera
            cid = wall.cell_at(self._rects, ev.x - ox, ev.y - oy)
            if cid:
                self._open_camera_view(cid)
            return
        if not self.drawing:
            return
        x, y = (ev.x - ox) / iw, (ev.y - oy) / ih
        if 0 <= x <= 1 and 0 <= y <= 1:
            self.monitor.draft = self.monitor.draft + [(round(x, 3), round(y, 3))]

    def undo_point(self):
        if self.monitor and self.monitor.draft:
            self.monitor.draft = self.monitor.draft[:-1]

    def add_drawn(self):
        pts = list(self.monitor.draft) if self.monitor else []
        if len(pts) < 3:
            self.say("Click at least 3 corners around the zone first.", "warn")
            return
        used = {z["id"] for z in self.monitor.zones}
        n = 1
        while f"Z{n}" in used:
            n += 1
        zone = {"id": f"Z{n}", "name": f"Zone {n}", "domain": "hse", "camera": self.sel, "polygon": [list(p) for p in pts], "watch": []}
        ZoneDialog(self, zone, self.available, self._save_new)

    def _save_new(self, zone, name, domain, watch):
        self._apply_zones(self.monitor.zones + [{**zone, "name": name, "domain": domain, "watch": watch}])
        self.monitor.draft = []
        self.say(f"“{name}” added. Draw the next zone, or press Done.", "ok")

    # ------------------------------------------------------------------ periodic refresh
    def _tick(self):
        try:
            while True:
                self.ui_q.get_nowait()()
        except queue.Empty:
            pass
        m = self.monitor
        if m and self.connected:
            self._update_video(m)
            if time.time() - self._slow > 0.5:
                self._slow = time.time()
                self._update_status(m)
        elif time.time() - self._slow > 0.5:
            self._slow = time.time()
            self._update_idle()
        self.after(33, self._tick)

    def _update_video(self, m):
        vw, vh = self.video_box.winfo_width() - 4, self.video_box.winfo_height() - 4
        if vw > 50 and vh > 50:
            m.preview_size = (vw, vh)
        if m.view == "grid":
            got = m.get_wall(self._pid)
            if got:
                self._pid, pil, self._rects, pages, page = got
                self._img = ImageTk.PhotoImage(pil)
                self._img_size = pil.size
                self.video.configure(image=self._img)
                self.page_lbl.configure(text=f"{page + 1} / {pages}")
            return
        got = m.get_preview(self._pid)
        if got:
            self._pid, pil = got
            self._img = ImageTk.PhotoImage(pil)
            self._img_size = pil.size
            self.video.configure(image=self._img)

    def _update_idle(self):
        if self.model_ready.is_set():
            self.pill_ai.set(C["red"] if self.model_err else C["amber"] if self.problems else C["accent"],
                             "AI engine error" if self.model_err else f"AI engine ready · {len(self.detectors)} model{'s' * (len(self.detectors) != 1)}")
        else:
            self.pill_ai.set(C["amber"], "AI engine loading…")
        self.pill_cam.set(C["muted"], "Camera offline")
        self.pill_plat.set(C["muted"], "Platform ready")
        self.live_tag.configure(text="OFFLINE", text_color=C["muted"])
        for s in self.stat.values():
            s.configure(text="—")
        self._sync_rows([])

    def _update_status(self, m):
        st = m.status()
        self.pill_ai.set(C["amber"] if self.problems else C["accent"], f"AI engine ready · {len(self.detectors)} model{'s' * (len(self.detectors) != 1)}")
        n, live = st["cams_total"], st["cams_live"]
        word = "Camera" if n == 1 else "Cameras"
        cam = {"live": (C["accent"], f"{word} live" if n == 1 else f"{n} cameras live"), "partial": (C["amber"], f"{live} of {n} cameras live"),
               "reconnecting": (C["amber"], f"{word} reconnecting…")}.get(st["camera"], (C["muted"], "Camera offline"))
        self.pill_cam.set(*cam)
        sel = m.feeds.get(m.selected)
        is_live = bool(sel and sel.state == "live") if m.view == "single" else st["camera"] in ("live", "partial")
        self.live_tag.configure(text="LIVE" if is_live else "RECONNECTING", text_color=C["accent"] if is_live else C["amber"])
        if not self.drawing:                                                  # with many cameras each one is watched less often, to spare the PC
            slow = n > 1 and st["revisit"] > m.base_interval + 0.4
            self.live_hint.configure(text=f"Each camera is analysed every {st['revisit']:.0f} s" if slow else "")
        for cid, dot in self._cam_dots.items():
            f = m.feeds.get(cid)
            dot.configure(text_color=C["accent"] if f and f.state == "live" else C["amber"] if f else C["muted"])
        if st["platform"] == "ok":
            ago = max(0, int(time.time() - st["last_sync"]))
            self.pill_plat.set(C["accent"], "Platform linked")
            self.plat_dot.configure(text_color=C["accent"])
            self.plat_main.configure(text=f"Linked  ·  {m.name}", text_color=C["text"])
            self.plat_sub.configure(text=f"Last update {ago}s ago  ·  {st['alerts']} alert{'s' * (st['alerts'] != 1)} so far")
        elif st["platform"] == "refused":
            self.pill_plat.set(C["red"], "Pairing code refused")
            self.plat_dot.configure(text_color=C["red"])
            self.plat_main.configure(text="Pairing code refused", text_color=C["red"])
            self.plat_sub.configure(text="The administration created a new code. Disconnect, enter the new code from Compte, and connect again.")
        else:
            self.pill_plat.set(C["amber"], "Platform reconnecting…")
            self.plat_dot.configure(text_color=C["amber"])
            self.plat_main.configure(text="Reconnecting…", text_color=C["amber"])
            self.plat_sub.configure(text="Data is kept and sent as soon as the connection is back.")
        snap = m.snap or {}
        k = snap.get("kpi") or {}
        self.stat["open"].configure(text=str(k.get("open", 0)) if snap else "—")
        self.stat["hse"].configure(text=str(k.get("hse_open", 0)) if snap else "—")
        self.stat["quality"].configure(text=str(k.get("quality_open", 0)) if snap else "—")
        lw = k.get("longest_open", 0)
        self.stat["longest"].configure(text=fmt_clock(lw) if lw else "—")
        self._sync_rows(m.zones, {z["id"]: z for z in snap.get("zones", [])})

    def _sync_rows(self, zones, states=None):
        ids = tuple((z["id"], z["name"], z.get("domain"), z.get("camera"), len(self.cams)) for z in zones)
        if ids != self._row_ids:
            self._row_ids = ids
            for w in self.tbl_list.winfo_children():
                if w is not self.tbl_empty:
                    w.destroy()
            self._rows = {}
            self.tbl_count.configure(text=str(len(zones)))
            if not zones:
                self.tbl_empty.pack(pady=16)
            else:
                self.tbl_empty.pack_forget()
            for z in zones:
                row = ctk.CTkFrame(self.tbl_list, fg_color=C["card2"], corner_radius=10, height=50)
                row.pack(fill="x", pady=3)
                row.pack_propagate(False)
                tag, tag_col = DOMAIN_TAG.get(z.get("domain"), DOMAIN_TAG["hse"])
                box = ctk.CTkFrame(row, fg_color="transparent")
                box.pack(side="left", padx=(14, 0))
                ctk.CTkLabel(box, text=z["name"], font=F(13, "bold"), text_color=C["text"], anchor="w").pack(anchor="w")
                cam_name = next((c.get("name") or c["id"] for c in self.cams if c["id"] == z.get("camera")), "")
                where = f"{cam_name} · " if len(self.cams) > 1 and cam_name else ""
                ctk.CTkLabel(box, text=f"{where}{tag} · {len(z.get('watch') or [])} to watch", font=F(10), text_color=tag_col, anchor="w").pack(anchor="w")
                ctk.CTkButton(row, text="x", width=26, height=26, corner_radius=8, fg_color="transparent", hover_color="#FEE2E2",
                              text_color=C["muted"], font=F(12), command=lambda i=z["id"]: self.delete_zone(i)).pack(side="right", padx=(0, 6))
                ctk.CTkButton(row, text="Edit", width=40, height=26, corner_radius=8, fg_color="transparent", hover_color="#E6ECF5",
                              text_color=C["muted"], font=F(13), command=lambda i=z["id"]: self.edit_zone(i)).pack(side="right")
                chip = ctk.CTkLabel(row, text="", width=82, height=24, corner_radius=8, font=F(11, "bold"))
                chip.pack(side="right", padx=(0, 4))
                self._rows[z["id"]] = chip
        for zid, chip in self._rows.items():
            st = (states or {}).get(zid)
            kind = zone_kind(st) if st else "ok"
            bg, fg, label = CHIP[kind]
            if st and st["state"] == "risk":
                label = f"{st['open']} risk{'s' * (st['open'] != 1)}" if kind == "warn" else f"{st['open']} critical"
            chip.configure(text=label, fg_color=bg, text_color=fg)

    # ------------------------------------------------------------------ exit
    def _close(self):
        if self.monitor:
            self.monitor.stop()
        self.destroy()


HELP = {
    "ip": "An IP camera is on your network (cable, PoE or WiFi) and has its own address. Find it in the camera's app (DMSS, Hik-Connect, Reolink...), "
          "in your router's list of devices, or with the manufacturer's tool.",
    "recorder": "Analog cameras (coax cable: AHD / TVI / CVI) plug into a DVR or XVR, which turns them into digital video; IP cameras can plug into an NVR. "
                "Veero connects to the RECORDER, and each camera is a numbered channel. The recorder must be on the same network as this PC "
                "(network cable to your router, or the recorder's own WiFi). You do not need DMSS or any phone app for Veero: DMSS is only for the phone.",
    "phone": "Install IP Webcam (Android) or DroidCam, start its server, and type the address it shows, for example 192.168.1.25:8080.",
    "usb": "A webcam plugged into this computer. 0 is the first one, 1 the second.",
    "url": "Paste the full address from your camera's manual, for example rtsp://admin:password@192.168.1.20:554/stream1",
    "file": "Pick a video file: handy to try Veero (and your detection models) without any camera.",
    "auto": "Type the camera's IP address. Veero tries the usual addresses of most brands and phone apps.",
}


class CameraDialog(ctk.CTkToplevel):
    """Add a camera, or all the cameras of a DVR / XVR / NVR. Has a Test button that opens the video and says what is wrong when it does not."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.kind_by_label = {v: k for k, v in cameras.KINDS.items()}
        self.brand_by_label = {v: k for k, v in cameras.brand_labels().items()}
        self.vars = {k: ctk.StringVar(value=v) for k, v in dict(name="", host="", port="", user="admin", password="", channels="1-4", text="").items()}
        self.title("Add a camera")
        self.configure(fg_color=C["bg"])
        self.geometry(f"520x720+{app.winfo_rootx() + 90}+{max(0, app.winfo_rooty() - 10)}")
        self.resizable(False, True)
        self.transient(app)
        self.after(120, self.grab_set)
        ctk.CTkLabel(self, text="Add a camera", font=F(17, "bold"), text_color=C["text"]).pack(anchor="w", padx=24, pady=(18, 6))
        ctk.CTkLabel(self, text="What kind of camera?", font=F(12, "bold"), text_color=C["text2"]).pack(anchor="w", padx=24)
        self.kind_menu = ctk.CTkOptionMenu(self, values=list(cameras.KINDS.values()), command=lambda _v: self._render(), height=36,
                                           fg_color=C["card"], button_color=C["primary"], text_color=C["text"], dropdown_text_color=C["text"])
        self.kind_menu.pack(fill="x", padx=24, pady=(4, 6))
        self.kind_menu.set(cameras.KINDS["recorder"])
        self.help = ctk.CTkLabel(self, text="", font=F(11), text_color=C["muted"], wraplength=470, justify="left", anchor="w")
        self.help.pack(fill="x", padx=24)
        self.form = ctk.CTkScrollableFrame(self, fg_color=C["card"], corner_radius=12, border_width=1, border_color=C["line"])
        self.form.pack(fill="both", expand=True, padx=24, pady=(8, 8))
        self.result = ctk.CTkLabel(self, text="", font=F(12), wraplength=470, justify="left", anchor="w")
        self.result.pack(fill="x", padx=24)
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=14)
        self.btn_test = secondary_btn(row, "Test", self._test, width=90)
        self.btn_test.pack(side="left")
        ctk.CTkButton(row, text="Add", command=self._add, height=36, corner_radius=10, font=F(13, "bold"), fg_color=C["primary"],
                      hover_color=C["primary_h"], text_color=C["on_primary"]).pack(side="left", expand=True, fill="x", padx=8)
        secondary_btn(row, "Cancel", self.destroy, width=90).pack(side="left")
        self._render()

    @property
    def kind(self):
        return self.kind_by_label.get(self.kind_menu.get(), "auto")

    def _field(self, label, var, placeholder="", show=None, browse=False):
        ctk.CTkLabel(self.form, text=label, font=F(12, "bold"), text_color=C["text2"]).pack(anchor="w", padx=14, pady=(10, 2))
        r = ctk.CTkFrame(self.form, fg_color="transparent")
        r.pack(fill="x", padx=14)
        e = ctk.CTkEntry(r, textvariable=var, height=36, corner_radius=10, fg_color=C["bg"], border_color=C["line"], text_color=C["text"],
                         placeholder_text=placeholder, placeholder_text_color=C["muted"], show=show or "", font=F(12))
        e.pack(side="left", fill="x", expand=True)
        if browse:
            secondary_btn(r, "Browse…", self._browse, width=80).pack(side="left", padx=(6, 0))
        return e

    def _browse(self):
        from tkinter import filedialog
        f = filedialog.askopenfilename(parent=self, title="Choose a video", filetypes=[("Video", "*.mp4 *.avi *.mkv *.mov *.m4v"), ("All files", "*.*")])
        if f:
            self.vars["text"].set(f)

    def _render(self):
        k = self.kind
        for w in self.form.winfo_children():
            w.destroy()
        self.result.configure(text="")
        self.help.configure(text=HELP.get(k, ""))
        host_label = {"ip": "Camera IP address", "recorder": "Recorder (DVR / XVR / NVR) IP address", "phone": "Phone address", "auto": "Camera IP address"}
        if k in ("ip", "recorder"):
            ctk.CTkLabel(self.form, text="Brand of the " + ("recorder" if k == "recorder" else "camera"), font=F(12, "bold"),
                         text_color=C["text2"]).pack(anchor="w", padx=14, pady=(10, 2))
            self.brand_menu = ctk.CTkOptionMenu(self.form, values=list(cameras.brand_labels().values()), command=lambda _v: self._brand_changed(),
                                                height=34, fg_color=C["bg"], button_color=C["primary"], text_color=C["text"], dropdown_text_color=C["text"])
            self.brand_menu.pack(fill="x", padx=14)
            self.brand_menu.set(cameras.brand_labels()[getattr(self, "_brand", "dahua")])
            self.brand_note = ctk.CTkLabel(self.form, text="", font=F(10), text_color=C["muted"], wraplength=440, justify="left", anchor="w")
            self.brand_note.pack(fill="x", padx=14, pady=(2, 0))
        if k in ("ip", "recorder", "phone", "auto"):
            ph = {"phone": "192.168.1.25:8080"}.get(k, "192.168.1.108")
            self._field(host_label[k], self.vars["host"], ph)
        if k in ("ip", "recorder"):
            self._field("Port (leave empty for the usual one)", self.vars["port"], "554")
            self._field("User name", self.vars["user"], "admin")
            self._field("Password", self.vars["password"], "", show="•")
            if k == "recorder":
                self._field("Channels to add (one camera per channel)", self.vars["channels"], "1-4   or   1,3,5   or   all 8")
            ctk.CTkLabel(self.form, text="Which video stream?", font=F(12, "bold"), text_color=C["text2"]).pack(anchor="w", padx=14, pady=(10, 2))
            self.stream_menu = ctk.CTkOptionMenu(self.form, values=["Sub-stream (recommended: light, enough for detection)", "Main stream (full quality, heavier)"],
                                                 height=34, fg_color=C["bg"], button_color=C["primary"], text_color=C["text"], dropdown_text_color=C["text"])
            self.stream_menu.pack(fill="x", padx=14)
            self._brand_changed()
        if k == "usb":
            self._field("Webcam number", self.vars["text"], "0")
        if k == "url":
            self._field("Video address", self.vars["text"], "rtsp://admin:password@192.168.1.20:554/stream1")
        if k == "file":
            self._field("Video file", self.vars["text"], "C:\\videos\\atelier.mp4", browse=True)
        self._field("Name (optional)", self.vars["name"], "Atelier entrance" if k != "recorder" else "Workshop")
        ctk.CTkLabel(self.form, text="", height=4).pack()

    def _brand_changed(self):
        if not hasattr(self, "brand_menu"):
            return
        b = self.brand_by_label.get(self.brand_menu.get(), "dahua")
        self._brand = b
        note = cameras.BRANDS[b][3]
        self.brand_note.configure(text=note)

    def _values(self):
        k = self.kind
        v = {n: x.get() for n, x in self.vars.items()}
        sub = True
        if hasattr(self, "stream_menu") and k in ("ip", "recorder"):
            sub = self.stream_menu.get().startswith("Sub")
        return dict(kind=k, existing=self.app.cams, name=v["name"], brand=getattr(self, "_brand", "dahua"), host=v["host"], user=v["user"],
                    password=v["password"], port=v["port"] or None, channels=v["channels"], sub=sub, text=v["text"])

    def _test(self):
        try:
            cams = cameras.make_cameras(**self._values())
        except ValueError as e:
            self.result.configure(text=str(e), text_color=C["red"])
            return
        self.btn_test.configure(state="disabled", text="Testing…")
        self.result.configure(text="Opening the video…", text_color=C["blue"])
        cam = cams[0]

        def work():
            res = test_camera(cam, progress=lambda m: self.app.post(lambda: self._safe(lambda: self.result.configure(text=m, text_color=C["blue"]))))
            self.app.post(lambda: self._safe(lambda: self._done(res)))
        threading.Thread(target=work, daemon=True).start()

    def _safe(self, fn):
        try:
            if self.winfo_exists():
                fn()
        except tk.TclError:
            pass

    def _done(self, res):
        self.btn_test.configure(state="normal", text="Test")
        if res["ok"]:
            self.result.configure(text="OK: " + res["msg"] + ("\n" + "\n".join(res["tips"]) if res["tips"] else ""), text_color=C["accent"] if not res["tips"] else C["amber"])
        else:
            self.result.configure(text="Error: " + res["msg"], text_color=C["red"])

    def _add(self):
        try:
            new = cameras.make_cameras(**self._values())
        except ValueError as e:
            self.result.configure(text=str(e), text_color=C["red"])
            return
        self.app.cams = self.app.cams + new
        if not self.app.sel:
            self.app.sel = self.app.cams[0]["id"]
        self.app._save_cams()
        self.app._render_cams()
        self.destroy()


class ZoneDialog(ctk.CTkToplevel):
    """Name a zone, say whether it is an HSE or a quality zone, and tick what to watch there.
    Risk types that need a detection model the app does not have are shown greyed out (see MODELS.md)."""

    def __init__(self, app, zone, available, on_save):
        super().__init__(app)
        self.zone, self.available, self.on_save, self.vars = zone, available, on_save, {}
        self.title("Zone")
        self.configure(fg_color=C["bg"])
        self.geometry(f"460x640+{app.winfo_rootx() + 120}+{app.winfo_rooty() + 40}")
        self.resizable(False, True)
        self.transient(app)
        self.after(120, self.grab_set)
        ctk.CTkLabel(self, text="Zone to watch", font=F(16, "bold"), text_color=C["text"]).pack(anchor="w", padx=24, pady=(20, 8))
        self.name_e = ctk.CTkEntry(self, height=40, corner_radius=10, fg_color=C["card"], border_color=C["line"], text_color=C["text"], font=F(13))
        self.name_e.pack(fill="x", padx=24)
        self.name_e.insert(0, zone.get("name", ""))
        ctk.CTkLabel(self, text="Which manager is alerted", font=F(12, "bold"), text_color=C["text2"]).pack(anchor="w", padx=24, pady=(14, 4))
        self.seg = ctk.CTkSegmentedButton(self, values=["HSE", "Quality"], command=lambda _v: self._fill(), height=36)
        self.seg.pack(fill="x", padx=24)
        self.seg.set("Quality" if zone.get("domain") == "quality" else "HSE")
        ctk.CTkLabel(self, text="What to watch in this zone", font=F(12, "bold"), text_color=C["text2"]).pack(anchor="w", padx=24, pady=(14, 4))
        self.box = ctk.CTkScrollableFrame(self, fg_color=C["card"], corner_radius=12, border_width=1, border_color=C["line"])
        self.box.pack(fill="both", expand=True, padx=24)
        self.hint = ctk.CTkLabel(self, text="", font=F(11), text_color=C["muted"], wraplength=410, justify="left")
        self.hint.pack(anchor="w", padx=24, pady=(8, 0))
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=16)
        ctk.CTkButton(row, text="Save", command=self._save, height=40, corner_radius=10, font=F(13, "bold"),
                      fg_color=C["primary"], hover_color=C["primary_h"], text_color=C["on_primary"]).pack(side="left", expand=True, fill="x", padx=(0, 6))
        secondary_btn(row, "Cancel", self.destroy).pack(side="left", expand=True, fill="x", padx=(6, 0))
        self.chosen = set(zone.get("watch") or [])
        self._fill()

    @property
    def domain(self):
        return "quality" if self.seg.get() == "Quality" else "hse"

    def _fill(self):
        self.chosen |= {t for t, v in self.vars.items() if v.get()}
        self.chosen -= {t for t, v in self.vars.items() if not v.get()}
        for w in self.box.winfo_children():
            w.destroy()
        self.vars = {}
        missing = False
        for t in [k for k, v in catalog.RISKS.items() if v[0] == self.domain and k != "other"]:
            ok = t in self.available
            missing |= not ok
            v = ctk.BooleanVar(value=ok and t in self.chosen)
            self.vars[t] = v
            label = catalog.label(t, "en") + ("" if ok else "   · needs a model")
            cb = ctk.CTkCheckBox(self.box, text=label, variable=v, font=F(12), text_color=C["text"] if ok else C["muted"],
                                 state="normal" if ok else "disabled", checkbox_width=20, checkbox_height=20)
            cb.pack(anchor="w", padx=10, pady=5)
        self.hint.configure(text="Greyed-out risks need a detection model for them (fire, smoke, PPE, dirt, pests…). See MODELS.md to add one."
                            if missing else "")

    def _save(self):
        name = self.name_e.get().strip() or self.zone.get("name", "Zone")
        self.chosen |= {t for t, v in self.vars.items() if v.get()}
        self.chosen -= {t for t, v in self.vars.items() if not v.get()}
        watch = [t for t in catalog.RISKS if t in self.chosen and catalog.RISKS[t][0] == self.domain and t in self.available]
        self.on_save(self.zone, name, self.domain, watch)
        self.destroy()


def main():
    app = VeeroApp()
    app.mainloop()


if __name__ == "__main__":
    main()
