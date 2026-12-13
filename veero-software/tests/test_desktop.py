"""Desktop app backend: camera address parsing, camera errors, settings, pairing."""
import pytest

desktop = pytest.importorskip("engine.desktop")  # needs opencv + pillow
from engine.desktop import CameraError, Settings, SetupError, find_camera, pair_check, parse_camera


def test_plain_ip_tries_common_streams_phone_app_first():
    c = parse_camera("192.168.1.25")
    assert c[0] == "http://192.168.1.25:8080/video"
    assert any(u.startswith("rtsp://192.168.1.25:554/") for u in c)


def test_port_login_and_full_url_are_respected():
    assert parse_camera("10.0.0.5:8080") == ["http://10.0.0.5:8080/video", "http://10.0.0.5:8080/videofeed"]
    assert parse_camera("admin:1234@10.0.0.5")[0].startswith("http://admin:1234@10.0.0.5:8080")
    assert any(u.startswith("rtsp://admin:1234@10.0.0.5:554/") for u in parse_camera("admin:1234@10.0.0.5"))
    assert parse_camera("rtsp://u:p@10.0.0.5/live") == ["rtsp://u:p@10.0.0.5/live"]
    assert parse_camera("10.0.0.5:554/stream2") == ["rtsp://10.0.0.5:554/stream2"]
    assert parse_camera("0") == [0]


@pytest.mark.parametrize("bad", ["", "   ", "not an ip!", "192.168.1.5:abc"])
def test_bad_input_gives_a_friendly_error(bad):
    with pytest.raises(CameraError):
        parse_camera(bad)


def test_unreachable_camera_says_so():
    with pytest.raises(CameraError, match="Can't reach"):
        find_camera("127.0.0.1:9")  # nothing listens on port 9


def test_settings_roundtrip(tmp_path):
    p = tmp_path / "s.json"
    Settings(p).update(site_name="Usine", zones=[{"id": "Z1"}])
    s = Settings(p)
    assert s.get("site_name") == "Usine" and s.get("zones") == [{"id": "Z1"}] and s.get("x", 5) == 5


def test_site_id_and_pairing_code_must_match_on_the_platform():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from fake_site import FakeSite
    fake = FakeSite({"cafe-test-ab12": {"name": "Usine Test", "code": "ABCD-EFGH-JKLM"}})
    try:
        assert pair_check(fake.url, " CAFE-TEST-AB12 ", " abcd efgh jklm ") == "Usine Test"
        with pytest.raises(SetupError, match="do not match"):
            pair_check(fake.url, "unknown-id-0000", "ABCD-EFGH-JKLM")
        with pytest.raises(SetupError, match="do not match"):
            pair_check(fake.url, "cafe-test-ab12", "WRNG-CODE-0000")
        with pytest.raises(SetupError, match="Enter the site ID"):
            pair_check(fake.url, "", "ABCD-EFGH-JKLM")
        with pytest.raises(SetupError, match="pairing code"):
            pair_check(fake.url, "cafe-test-ab12", "")
    finally:
        fake.close()
    with pytest.raises(SetupError, match="Cannot reach"):
        pair_check("http://127.0.0.1:9", "cafe-test-ab12", "ABCD-EFGH-JKLM")


def test_zone_colours_and_clock():
    from engine.desktop import fmt_clock, zone_kind
    assert zone_kind({"state": "ok", "level": "ok"}) == "ok"
    assert zone_kind({"state": "risk", "level": "warn"}) == "warn" and zone_kind({"state": "risk", "level": "critical"}) == "critical"
    assert fmt_clock(75) == "1:15" and fmt_clock(-3) == "0:00"


def test_model_files_are_found_in_a_models_folder(tmp_path, monkeypatch):
    from engine import desktop
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "fire.pt").write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    assert desktop.find_weights("fire.pt").replace("\\", "/").endswith("models/fire.pt")
    assert desktop.find_weights("missing.pt") == "missing.pt"


def test_defaults_merge_config_yaml_and_keep_detectors(tmp_path, monkeypatch):
    from engine import desktop
    (tmp_path / "config.yaml").write_text("language: ar\nthresholds: {risk: {fire: {confirm: 1}}}\ndetectors:\n  - {name: fire, weights: fire.pt, map: {fire: fire}}\n", encoding="utf-8")
    monkeypatch.setattr(desktop, "app_dir", lambda: tmp_path)
    d, raw = desktop.load_defaults()
    assert d["language"] == "ar" and d["thresholds"]["risk"]["fire"]["confirm"] == 1 and d["detectors"][0]["name"] == "fire"
    assert d["camera"]["model"] == "yolo11n.pt"


def test_without_a_platform_address_the_app_explains_what_to_set():
    from engine.desktop import SetupError, pair_check
    with pytest.raises(SetupError, match="platform_url"):
        pair_check("", "usine-oran", "ABCD-EFGH-JKLM")


# ----------------------------------------------------------------------------- several cameras, DVR channels, helpful errors
import socket  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402


def _video(path, bgr, frames=40, size=(320, 180)):
    import cv2
    import numpy as np
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, size)
    for _ in range(frames):
        w.write(np.full((size[1], size[0], 3), bgr, np.uint8))
    w.release()
    return str(path)


def test_an_unreachable_recorder_gets_a_clear_message():
    from engine.desktop import CameraError, open_camera
    cam = {"id": "CAM-01", "kind": "recorder", "url": "rtsp://admin:pw@127.0.0.1:9/cam/realmonitor?channel=1&subtype=1"}
    with pytest.raises(CameraError, match=r"Can't reach 127.0.0.1 on port 9.*recorder.*same network"):
        open_camera(cam)


def test_a_recorder_that_answers_but_gives_no_video_points_at_login_channel_and_rtsp():
    from engine.desktop import CameraError, open_camera
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def serve():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                c, _ = srv.accept()
                c.close()
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    try:
        with pytest.raises(CameraError, match=r"answered, but the video did not open.*user name and password.*channel number.*RTSP"):
            open_camera({"id": "CAM-01", "kind": "ip", "url": f"rtsp://admin:pw@127.0.0.1:{port}/stream1"})
    finally:
        stop.set()
        srv.close()


def test_video_file_camera_and_the_test_button_report_size_and_advice(tmp_path):
    from engine.desktop import CameraError, open_camera, test_camera
    f = _video(tmp_path / "a.mp4", (10, 10, 200), size=(2560, 1440), frames=12)
    src, cap = open_camera({"id": "A", "kind": "file", "url": f})
    assert src == f and cap.isOpened()
    cap.release()
    ok = test_camera({"id": "A", "kind": "file", "url": f, "sub": False})
    assert ok["ok"] and (ok["width"], ok["height"]) == (2560, 1440) and "4 MP" in ok["msg"] and any("SUB stream" in t for t in ok["tips"])
    fine = test_camera({"id": "B", "kind": "file", "url": _video(tmp_path / "b.mp4", (10, 10, 200), size=(1920, 1080), frames=12), "sub": False})
    assert fine["ok"] and "2 MP" in fine["msg"] and fine["tips"] == []                # 2 MP main stream is fine: no warning
    gray = test_camera({"id": "G", "kind": "file", "url": _video(tmp_path / "g.mp4", (90, 90, 90), size=(1280, 720)), "sub": True})
    assert gray["ok"] and any("infrared" in t for t in gray["tips"])
    bad = test_camera({"id": "X", "kind": "file", "url": str(tmp_path / "missing.mp4")})
    assert not bad["ok"] and "not found" in bad["msg"]
    with pytest.raises(CameraError):
        open_camera({"id": "X", "kind": "file", "url": str(tmp_path / "missing.mp4")})


def test_two_cameras_share_one_engine_but_each_zone_follows_its_own_camera(tmp_path, monkeypatch):
    """Camera 1 sees a red scene (fire), camera 2 a blue one (nothing), camera 3 is down and keeps being retried."""
    from engine.desktop import Monitor, open_camera
    monkeypatch.setenv("APPDATA", str(tmp_path))
    red, blue = _video(tmp_path / "red.mp4", (0, 0, 220), frames=400), _video(tmp_path / "blue.mp4", (220, 0, 0), frames=400)

    class Det:
        name, map = "fake", {"fire": "fire"}

        def run(self, frame):
            return [("fire", .9, (50.0, 50.0, 100.0, 100.0))] if frame[:, :, 2].mean() > 150 else []

    tries = []

    def broken():
        tries.append(time.time())
        raise RuntimeError("camera down")

    defaults = {"camera": {"sample_interval": 0.2}, "privacy": {"blur_faces": True}, "language": "en", "telegram": {},
                "thresholds": {"risk": {"fire": {"confirm": 0}}}}
    poly = [[0, 0], [1, 0], [1, 1], [0, 1]]
    zones = [{"id": "Z1", "name": "Door", "domain": "hse", "polygon": poly, "watch": ["fire"], "camera": "CAM-01"},
             {"id": "Z2", "name": "Dock", "domain": "hse", "polygon": poly, "watch": ["fire"], "camera": "CAM-02"},
             {"id": "Z3", "name": "Old", "domain": "hse", "polygon": poly, "watch": ["fire"]}]         # no camera: belongs to the first one
    cams = [{"id": "CAM-01", "name": "Door", "kind": "file", "url": red}, {"id": "CAM-02", "name": "Dock", "kind": "file", "url": blue},
            {"id": "CAM-03", "name": "Roof", "kind": "url", "url": "rtsp://10.255.255.1/x"}]
    m = Monitor([Det()], defaults)
    feeds = [(cams[0], open_camera(cams[0])[1], lambda: open_camera(cams[0])[1]), (cams[1], open_camera(cams[1])[1], lambda: open_camera(cams[1])[1]),
             (cams[2], None, broken)]
    m.start("site-1", "Usine", feeds, zones, None)
    try:
        end = time.time() + 12
        while time.time() < end and not (m.snap and m.snap["kpi"]["open"] >= 2):
            time.sleep(0.2)
        snap = m.snap
        assert {r["zone"] for r in snap["risks"]} == {"Door", "Old"}                    # camera 2's zone stays calm
        assert {r["camera"] for r in snap["risks"]} == {"CAM-01"}
        assert {z["id"]: z["camera"] for z in snap["zones"]} == {"Z1": "CAM-01", "Z2": "CAM-02", "Z3": "CAM-01"}
        st = m.status()
        assert (st["camera"], st["cams_live"], st["cams_total"]) == ("partial", 2, 3)
        assert m.feeds["CAM-03"].state == "reconnecting"
        assert m.view == "grid"                                                           # several cameras: the app opens on the wall
        m.set_view("single")
        before = m.feeds["CAM-01"].preview[0]
        m.select("CAM-02")
        m.draft = [(.1, .1)]
        assert m.feeds["CAM-02"].draft == [(.1, .1)] and m.feeds["CAM-01"].draft == [] and m.draft == [(.1, .1)]
        end = time.time() + 6
        while time.time() < end and m.get_preview(-1) is None:
            time.sleep(0.2)
        assert m.get_preview(-1) is not None                                              # the camera on screen is drawn
        time.sleep(0.6)
        assert m.feeds["CAM-01"].preview[0] <= before + 2                                 # a camera that is not on screen is no longer drawn (saves CPU)
        m.set_zones([z for z in zones if z["id"] != "Z1"])
        assert [z["id"] for z in m.zones] == ["Z2", "Z3"]
    finally:
        m.stop()
    assert m.status()["camera"] == "off" and m.feeds == {}
