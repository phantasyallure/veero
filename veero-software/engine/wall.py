"""Camera wall: many cameras on one screen (pages of 2x2, 3x3, 4x4, 5x5 tiles).

Pure drawing helpers (no threads): the Monitor gives the latest picture of each camera on the page, this builds one image and the
rectangle of every tile (so a click can be mapped back to a camera). Faces are pixelated on every tile before anything is drawn.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .vision import pixelate_heads

SIZES = {"2×2": (2, 2), "3×3": (3, 3), "4×4": (4, 4), "5×5": (5, 5)}
_BORDER = {"ok": (16, 185, 129), "warn": (245, 158, 11), "critical": (239, 68, 68)}      # RGB
_BG = (15, 23, 42)


def page_ids(cam_ids, page, per_page):
    """-> (ids shown on this page, number of pages, page actually used). The page is clamped, never out of range."""
    per_page = max(1, per_page)
    pages = max(1, -(-len(cam_ids) // per_page))
    page = min(max(0, page), pages - 1)
    return list(cam_ids[page * per_page:(page + 1) * per_page]), pages, page


def layout(width, height, cols, rows, gap=6):
    """-> [(x0, y0, x1, y1)] row by row."""
    cw, ch = (width - gap * (cols + 1)) // cols, (height - gap * (rows + 1)) // rows
    return [(gap + c * (cw + gap), gap + r * (ch + gap), gap + c * (cw + gap) + cw, gap + r * (ch + gap) + ch) for r in range(rows) for c in range(cols)]


def _font(size):
    for p in ("C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def compose_wall(tiles, size, cols, rows, font=None):
    """tiles: [{id, name, frame (BGR ndarray or None), state: live|reconnecting, kind: ok|warn|critical, people: [(x1,y1,x2,y2)] in frame pixels,
    note: optional text such as 'Fire · 0:34'}]  ->  (PIL image, {camera id: (x0, y0, x1, y1)})."""
    W, H = max(80, int(size[0])), max(60, int(size[1]))
    canvas = np.full((H, W, 3), _BG[::-1], np.uint8)
    cells = layout(W, H, cols, rows)
    rects, labels = {}, []
    for t, (x0, y0, x1, y1) in zip(tiles, cells):
        cw, ch = x1 - x0, y1 - y0
        rects[t["id"]] = (x0, y0, x1, y1)
        kind = t.get("kind", "ok")
        f = t.get("frame")
        if f is not None and t.get("state") == "live":
            h, w = f.shape[:2]
            s = min(cw / w, ch / h)
            tw, th = max(2, int(w * s)), max(2, int(h * s))
            img = cv2.resize(f, (tw, th), interpolation=cv2.INTER_AREA)
            ppl = [(a * s, b * s, c * s, d * s) for a, b, c, d in t.get("people", [])]
            pixelate_heads(img, ppl)                                         # privacy first: faces are pixelated in every tile
            ox, oy = x0 + (cw - tw) // 2, y0 + (ch - th) // 2
            canvas[oy:oy + th, ox:ox + tw] = img
        else:
            canvas[y0:y1, x0:x1] = (51, 41, 30)
        col = _BORDER[kind][::-1]
        cv2.rectangle(canvas, (x0, y0), (x1 - 1, y1 - 1), col, 3 if kind != "ok" else 1, cv2.LINE_AA)
        labels.append((x0, y0, x1, y1, t))
    pil = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
    dr = ImageDraw.Draw(pil)
    font = font or _font(max(10, min(15, cells[0][3] // 14))) if cells else None
    for x0, y0, x1, y1, t in labels:
        name = str(t.get("name") or t["id"])[:22]
        tw = dr.textlength(name, font=font)
        dr.rounded_rectangle((x0 + 6, y0 + 6, x0 + 18 + tw, y0 + 28), 8, fill=_BORDER[t.get("kind", "ok")])
        dr.text((x0 + 12, y0 + 8), name, font=font, fill=(11, 18, 32))
        if t.get("state") != "live":
            msg = "OFFLINE"
            mw = dr.textlength(msg, font=font)
            dr.text(((x0 + x1) / 2 - mw / 2, (y0 + y1) / 2 - 8), msg, font=font, fill=(203, 213, 225))
        if t.get("note"):
            note = str(t["note"])[:34]
            nw = dr.textlength(note, font=font)
            dr.rounded_rectangle((x0 + 6, y1 - 30, x0 + 18 + nw, y1 - 8), 8, fill=_BORDER[t.get("kind", "warn")])
            dr.text((x0 + 12, y1 - 28), note, font=font, fill=(11, 18, 32))
    return pil, rects


def cell_at(rects, x, y):
    """Which camera is under the point (x, y) of the wall image? None if between tiles."""
    for cid, (x0, y0, x1, y1) in rects.items():
        if x0 <= x < x1 and y0 <= y < y1:
            return cid
    return None
