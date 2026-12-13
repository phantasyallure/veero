"""Camera wall, scheduling and capacity: what happens when a company has many cameras."""
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import capacity, wall  # noqa: E402


def test_pages_cover_all_cameras_and_are_clamped():
    ids = [f"CAM-{i:02d}" for i in range(1, 91)]
    shown, pages, page = wall.page_ids(ids, 0, 9)
    assert shown == ids[:9] and pages == 10 and page == 0
    last, _, p = wall.page_ids(ids, 99, 9)
    assert p == 9 and last == ids[81:90]                                  # beyond the end: the last page, never an error
    assert wall.page_ids(ids, -3, 16)[0] == ids[:16] and wall.page_ids([], 0, 9) == ([], 1, 0)
    assert sum(len(wall.page_ids(ids, i, 16)[0]) for i in range(wall.page_ids(ids, 0, 16)[1])) == 90


def test_layout_tiles_do_not_overlap_and_fit():
    cells = wall.layout(960, 540, 3, 3)
    assert len(cells) == 9 and all(0 <= x0 < x1 <= 960 and 0 <= y0 < y1 <= 540 for x0, y0, x1, y1 in cells)
    for i, a in enumerate(cells):
        for b in cells[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def _tile(i, kind="ok", state="live", note=None, color=(40, 120, 200)):
    return {"id": f"C{i}", "name": f"Camera {i}", "frame": np.full((180, 320, 3), color, np.uint8), "state": state, "kind": kind, "note": note, "people": []}


def test_wall_image_marks_risks_and_offline_cameras_and_maps_clicks_back_to_cameras():
    tiles = [_tile(1), _tile(2, "critical", note="Fire · 0:12"), _tile(3, state="reconnecting"), _tile(4)]
    img, rects = wall.compose_wall(tiles, (800, 450), 2, 2)
    assert img.size == (800, 450) and set(rects) == {"C1", "C2", "C3", "C4"}
    arr = np.asarray(img)
    x0, y0, x1, y1 = rects["C2"]
    assert tuple(arr[y0 + 1, (x0 + x1) // 2]) == (239, 68, 68)                  # critical tile: red border
    x0, y0, x1, y1 = rects["C1"]
    assert tuple(arr[y0, (x0 + x1) // 2]) != (239, 68, 68) and tuple(arr[(y0 + y1) // 2, (x0 + x1) // 2]) == (200, 120, 40)   # the picture itself (RGB)
    ox0, oy0, ox1, oy1 = rects["C3"]
    assert arr[(oy0 + oy1) // 2 + 40, ox0 + 20].tolist() == [30, 41, 51]       # offline: dark placeholder, no picture
    cx, cy = (rects["C4"][0] + rects["C4"][2]) // 2, (rects["C4"][1] + rects["C4"][3]) // 2
    assert wall.cell_at(rects, cx, cy) == "C4" and wall.cell_at(rects, 0, 0) is None


def test_wall_pixelates_faces_in_every_tile():
    f = np.tile(np.arange(320, dtype=np.uint8)[None, :, None], (180, 1, 3))
    plain = {"id": "A", "name": "A", "frame": f, "state": "live", "kind": "ok", "people": []}
    person = {**plain, "id": "B", "name": "B", "people": [(100, 10, 220, 170)]}
    a, ra = wall.compose_wall([plain], (400, 240), 1, 1)
    b, rb = wall.compose_wall([person], (400, 240), 1, 1)
    x0, y0, x1, y1 = ra["A"]
    head = (slice(y0 + 20, y0 + 50), slice(x0 + 120, x0 + 270))
    assert not np.array_equal(np.asarray(a)[head], np.asarray(b)[head])


def test_capacity_arithmetic():
    assert capacity.cameras_supported(50, 1) == 16 and capacity.cameras_supported(50, 5) == 80 and capacity.cameras_supported(0, 1) > 100000
    assert capacity.revisit_interval(4, 50, base=1.0) == 1.0                    # a few cameras: one picture per second
    assert capacity.revisit_interval(90, 50, base=1.0) == pytest.approx(5.625)  # 90 cameras: each watched about every 6 s
    assert capacity.revisit_interval(90, 50, base=10) == 10                     # never faster than the configured pace
    assert capacity.cameras_supported(50, capacity.revisit_interval(90, 50)) >= 90


def test_monitor_slows_down_per_camera_instead_of_overloading_and_the_engine_tolerates_it(tmp_path, monkeypatch):
    from engine.desktop import Monitor
    monkeypatch.setenv("APPDATA", str(tmp_path))
    defaults = {"camera": {"sample_interval": 1.0}, "privacy": {"blur_faces": True}, "language": "en", "telegram": {}, "thresholds": {}}
    m = Monitor([], defaults)
    m.feeds = {f"CAM-{i}": object() for i in range(90)}
    assert m.revisit() == pytest.approx(90 * 0.05 * 1.25)                       # nothing measured yet: assumes 50 ms per picture
    m.note_infer(0.2)
    assert m.revisit() == pytest.approx(90 * 0.2 * 1.25)
    m.note_infer(0.0)
    assert m.ema_infer == pytest.approx(0.16)                                   # moving average, not a jump
    m.feeds = {"CAM-1": object()}
    assert m.revisit() == 1.0


def test_hidden_cameras_are_only_decoded_when_it_is_their_turn(tmp_path, monkeypatch):
    """Wall of 3x3 over 12 cameras: the 9 on screen are decoded for display, the 3 hidden ones only at their analysis pace."""
    import cv2

    from engine.desktop import Monitor
    monkeypatch.setenv("APPDATA", str(tmp_path))

    class Cap:
        def __init__(self):
            self.grabs = self.retrieves = 0

        def grab(self):
            self.grabs += 1
            time.sleep(0.01)
            return True

        def retrieve(self):
            self.retrieves += 1
            return True, np.zeros((90, 160, 3), np.uint8)

        def release(self):
            pass

        def get(self, _):
            return 25

        def isOpened(self):
            return True

    class Det:
        name, map = "d", {}

        def run(self, frame):
            return []

    defaults = {"camera": {"sample_interval": 1.0}, "privacy": {"blur_faces": True}, "language": "en", "telegram": {}, "thresholds": {}}
    caps = {f"CAM-{i:02d}": Cap() for i in range(1, 13)}
    feeds = [({"id": cid, "name": cid, "kind": "ip", "url": "rtsp://x"}, cap, lambda: None) for cid, cap in caps.items()]
    m = Monitor([Det()], defaults)
    m.start("s", "S", feeds, [], None)
    try:
        m.set_wall(cols=3, rows=3)
        assert m.view == "grid" and len(m.visible_ids()) == 9
        time.sleep(2.5)
        shown, pages, _ = m.wall_ids()
        assert pages == 2 and len(shown) == 9
        hidden = [c for c in caps if c not in shown]
        assert len(hidden) == 3
        for c in shown:
            assert caps[c].retrieves > 8                                       # wall tiles: many pictures per second
        for c in hidden:
            assert caps[c].grabs > 50 and caps[c].retrieves <= 6               # hidden: stream kept flowing, almost no decoding
        got = m.get_wall(-1)
        assert got and got[1].size == m.preview_size and len(got[2]) == 9 and got[3] == 2
        m.set_wall(page=1)
        assert m.wall_ids()[0] == hidden
        m.set_wall(only_risks=True)
        assert m.wall_ids() == ([], 1, 0)                                       # nothing is wrong: "risks only" shows nothing
    finally:
        m.stop()


def test_benchmark_timing_helper_skips_warmup_and_reports_percentiles():
    calls, ticks = [], iter(range(0, 10000, 5))        # fake clock: every call "takes" 5 ms ... but the last ones 50 ms

    def clock():
        return next(ticks) / 1000.0

    r = capacity.measure_ms(lambda: calls.append(1), runs=10, warmup=3, clock=clock)
    assert len(calls) == 13 and r["runs"] == 10 and r["median"] == pytest.approx(5.0) and r["p90"] == pytest.approx(5.0)
