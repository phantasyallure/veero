"""Camera catalogue: IP cameras, DVR / XVR / NVR channels, phones, webcams, files - and the addresses built from them."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import cameras as cm  # noqa: E402


@pytest.mark.parametrize("brand,channel,sub,tail", [
    ("dahua", 1, False, "/cam/realmonitor?channel=1&subtype=0"),
    ("dahua", 3, True, "/cam/realmonitor?channel=3&subtype=1"),
    ("hikvision", 1, False, "/Streaming/Channels/101"),
    ("hikvision", 1, True, "/Streaming/Channels/102"),
    ("hikvision", 12, False, "/Streaming/Channels/1201"),
    ("uniview", 2, True, "/unicast/c2/s1/live"),
    ("reolink", 3, False, "/h264Preview_03_main"),
    ("reolink", 12, True, "/h264Preview_12_sub"),
    ("tapo", 1, False, "/stream1"),
    ("tapo", 1, True, "/stream2"),
    ("foscam", 1, True, "/videoSub"),
    ("generic", 1, False, "/stream1"),
    ("axis", 1, False, "/axis-media/media.amp?videocodec=h264"),
    ("axis", 2, True, "/axis-media/media.amp?videocodec=h264&camera=2&resolution=640x360"),
])
def test_brand_addresses(brand, channel, sub, tail):
    assert cm.build_url(brand, "192.168.1.108", "admin", "pw", channel, sub) == f"rtsp://admin:pw@192.168.1.108:554{tail}"


def test_login_with_special_characters_is_encoded_and_xmeye_keeps_it_in_the_path():
    u = cm.build_url("dahua", "10.0.0.5", "adm@in", "p@ss/w:rd#1", 1, True, port=8554)
    assert u == "rtsp://adm%40in:p%40ss%2Fw%3Ard%231@10.0.0.5:8554/cam/realmonitor?channel=1&subtype=1"
    x = cm.build_url("xmeye", "10.0.0.5", "admin", "a b", 2, False)
    assert x == "rtsp://10.0.0.5:554/user=admin&password=a%20b&channel=2&stream=0.sdp?real_stream"
    assert cm.build_url("dahua", "10.0.0.5", "", "", 1, True).startswith("rtsp://10.0.0.5:554/")       # no login at all


@pytest.mark.parametrize("bad", ["", "192.168.1.1/x", "ht tp", "a@b"])
def test_host_is_validated(bad):
    with pytest.raises(ValueError, match="IP address"):
        cm.build_url("dahua", bad)


def test_channel_lists():
    assert cm.parse_channels("1-4") == [1, 2, 3, 4]
    assert cm.parse_channels("1, 3;5") == [1, 3, 5]
    assert cm.parse_channels("4-2,2") == [2, 3, 4]
    assert cm.parse_channels("all 8") == list(range(1, 9)) and cm.parse_channels("3") == [3]
    for bad in ("", "a", "0", "1-99", "1,x"):
        with pytest.raises(ValueError):
            cm.parse_channels(bad)


def test_passwords_are_hidden_on_screen():
    assert cm.mask_url("rtsp://admin:secret@10.0.0.1:554/x") == "rtsp://admin:•••@10.0.0.1:554/x"
    assert "secret" not in cm.mask_url("rtsp://10.0.0.1:554/user=a&password=secret&channel=1")
    assert cm.mask_url("rtsp://10.0.0.1/x") == "rtsp://10.0.0.1/x"


@pytest.mark.parametrize("w,h,label", [(640, 360, "SD"), (1280, 720, "1 MP (HD)"), (1920, 1080, "2 MP"), (2560, 1440, "4 MP"),
                                       (2592, 1944, "5 MP"), (3840, 2160, "8 MP")])
def test_megapixel_labels(w, h, label):
    assert cm.mp_label(w, h) == label


def test_a_dvr_gives_one_camera_per_channel_with_sequential_ids():
    existing = [{"id": "CAM-01"}, {"id": "CAM-03"}]
    out = cm.make_cameras("recorder", existing, name="Workshop", brand="dahua", host="192.168.1.108", user="admin", password="pw", channels="1-3")
    assert [c["id"] for c in out] == ["CAM-02", "CAM-04", "CAM-05"]
    assert [c["name"] for c in out] == ["Workshop 1", "Workshop 2", "Workshop 3"]
    assert out[1]["url"].endswith("channel=2&subtype=1") and all(c["kind"] == "recorder" and c["sub"] for c in out)
    assert cm.make_cameras("recorder", [], brand="hikvision", host="10.0.0.2", channels="2", sub=False)[0]["name"] == "Channel 2"


def test_other_camera_kinds():
    ip = cm.make_cameras("ip", [], name="Entrance", brand="reolink", host="10.0.0.9", user="a", password="b")[0]
    assert ip["kind"] == "ip" and ip["url"].endswith("/h264Preview_01_sub") and ip["name"] == "Entrance"
    ph = cm.make_cameras("phone", [], host="192.168.1.25:8080")[0]
    assert ph["kind"] == "auto" and ph["text"] == "192.168.1.25:8080" and ph["name"] == "CAM-01"
    assert cm.make_cameras("usb", [], text="1")[0]["url"] == 1
    assert cm.make_cameras("url", [], text="rtsp://a:b@10.0.0.3/live")[0]["url"] == "rtsp://a:b@10.0.0.3/live"
    assert cm.make_cameras("file", [], text='"C:/v/a.mp4"')[0]["url"] == "C:/v/a.mp4"
    assert cm.make_cameras("auto", [], host=" 10.0.0.4 ")[0]["text"] == "10.0.0.4"
    for kind, kw in (("phone", {}), ("usb", {"text": "x"}), ("url", {"text": "ftp://x"}), ("file", {}), ("auto", {}), ("recorder", {"host": "1.2.3.4", "channels": ""})):
        with pytest.raises(ValueError):
            cm.make_cameras(kind, [], **kw)


def test_camera_list_lines_never_show_the_password():
    c = cm.make_cameras("recorder", [], brand="dahua", host="192.168.1.108", user="admin", password="topsecret", channels="2")[0]
    d = cm.describe(c)
    assert "192.168.1.108" in d and "channel 2" in d and "Dahua" in d and "topsecret" not in d
    assert cm.describe({"kind": "usb", "text": "0"}) == "USB webcam 0"
    assert cm.describe({"kind": "file", "url": "C:/v/a.mp4"}) == "File · a.mp4"
    assert cm.describe({"kind": "auto", "text": "admin:pw@10.0.0.1"}) == "admin:•••@10.0.0.1"


def test_config_cameras_in_all_accepted_forms(tmp_path):
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"x")
    out = cm.normalize({"cameras": [
        {"id": "A", "name": "Door", "url": "rtsp://10.0.0.3/live"},
        {"id": "B", "brand": "dahua", "host": "10.0.0.5", "user": "admin", "password": "pw", "channel": 2, "stream": "main"},
        {"id": "C", "source": "http://192.168.1.25:8080/video"}, {"id": "D", "source": 0}, {"id": "E", "source": str(f)}]})
    assert [c["kind"] for c in out] == ["url", "recorder", "auto", "usb", "file"]
    assert out[1]["url"] == "rtsp://admin:pw@10.0.0.5:554/cam/realmonitor?channel=2&subtype=0" and out[0]["name"] == "Door" and out[2]["name"] == "C"
    old = cm.normalize({"camera": {"source": "192.168.1.25", "name": "Hall"}})
    assert old == [{"id": "CAM-01", "name": "Hall", "kind": "auto", "text": "192.168.1.25"}]
    assert cm.normalize({}) == []
    with pytest.raises(ValueError, match="unique"):
        cm.normalize({"cameras": [{"id": "A", "url": "rtsp://x/1"}, {"id": "A", "url": "rtsp://x/2"}]})
    with pytest.raises(ValueError, match="give a url"):
        cm.normalize({"cameras": [{"id": "A"}]})


def test_advice_for_big_small_and_night_pictures():
    assert any("SUB stream" in t for t in cm.advice(3840, 2160, sub=False))
    assert cm.advice(3840, 2160, sub=True) == []
    assert any("Very small" in t for t in cm.advice(352, 288, sub=True))
    assert any("infrared" in t for t in cm.advice(1280, 720, sub=True, gray=True))
