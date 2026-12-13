"""Multi-site config, Gemini assistant (mocked network), alerts and reports."""
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import catalog  # noqa: E402
from engine.assistant import Assistant, AssistantError, build_context  # noqa: E402
from engine.config import load_config  # noqa: E402
from engine.notifier import Notifier, format_due, format_event  # noqa: E402
from engine.report import build_report  # noqa: E402
from engine.risks import RiskEngine  # noqa: E402
from engine.storage import Store  # noqa: E402
from engine.summary import health, summarize  # noqa: E402

ZONE = "{id: A, name: Atelier, domain: hse, polygon: [[0,0],[1,0],[1,1]], watch: [fire, no_ppe]}"


def test_config_multi_site_and_shared_defaults(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(f"""
language: ar
thresholds: {{risk: {{fire: {{confirm: 1}}}}}}
telegram: {{bot_token: TOK}}
detectors: [{{name: fire, weights: fire.pt, map: {{fire: fire}}}}]
sites:
  - {{id: "Usine Oran", name: One, zones: [{ZONE}], telegram: {{hse_chat_id: "1"}}}}
  - {{id: two, name: Two, language: fr, zones: [{ZONE}], detectors: []}}
""")
    c = load_config(str(p))
    a, b = c["sites"]
    assert a["id"] == "usine-oran" and a["language"] == "ar" and b["language"] == "fr"
    assert a["telegram"] == {"bot_token": "TOK", "hse_chat_id": "1"}         # shared token + own chat
    assert b["thresholds"]["risk"]["fire"]["confirm"] == 1
    assert a["detectors"][0]["name"] == "fire" and b["detectors"] == []


def test_config_single_site_file_and_sites_key(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(f"name: Solo\nzones: [{ZONE}]\n")
    assert load_config(str(p))["sites"][0]["name"] == "Solo"
    p.write_text(f"sites:\n  - {{id: new, zones: [{ZONE}]}}\n")
    assert load_config(str(p))["sites"][0]["id"] == "new"


@pytest.mark.parametrize("zone,msg", [
    ("{id: A, polygon: [[0,0],[1,0]]}", "at least 3 points"),
    ("{id: A, polygon: [[0,0],[1,0],[1,1]], watch: [teleport]}", "unknown risk type"),
    ("{id: A, polygon: [[0,0],[1,0],[1,1]], domain: atelier}", "domain must be"),
])
def test_config_rejects_bad_zones(tmp_path, zone, msg):
    p = tmp_path / "c.yaml"
    p.write_text(f"sites:\n  - {{id: x, zones: [{zone}]}}\n")
    with pytest.raises(ValueError, match=msg):
        load_config(str(p))


def test_config_rejects_duplicate_ids_and_no_zones(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(f"sites:\n  - {{id: x, zones: [{ZONE}]}}\n  - {{id: x, zones: [{ZONE}]}}\n")
    with pytest.raises(ValueError):
        load_config(str(p))
    p.write_text("sites:\n  - {id: x, zones: []}\n")
    with pytest.raises(ValueError, match="no zones"):
        load_config(str(p))


def _state():
    e = RiskEngine([{"id": "A", "name": "Atelier", "domain": "hse", "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]], "watch": ["fire"]}], {"risk": {"fire": {"confirm": 0}}})
    e.update(1, [{"cls": "risk:fire", "conf": .9, "box": (.4, .4, .5, .5), "ar": 1}])
    s = e.snapshot()
    s["meta"] = {"mode": "demo"}
    return s


def test_summary_and_health():
    s = _state()
    sm = summarize("u1", "Usine", s)
    assert sm["zones"] == [{"name": "Atelier", "domain": "hse", "state": "risk", "level": "critical"}] and sm["kpi"]["critical"] == 1
    assert health(s) == 85 and health({"kpi": {"open": 0, "critical": 0}}) == 100
    assert health({"kpi": {"open": 9, "critical": 9, "longest_open": 0}}) == 0


def test_context_contains_numbers_but_no_images_or_coordinates():
    ctx = build_context([("Oran", _state())])
    import json
    d = json.loads(ctx)[0]
    assert d["site"] == "Oran" and d["open_risks"][0]["type"] == "fire" and d["kpi"]["critical_open"] == 1
    assert "polygon" not in ctx and "center" not in ctx


def test_gemini_request_shape_and_answer():
    calls = []

    def post(url, key, payload):
        calls.append((url, key, payload))
        return 200, {"candidates": [{"content": {"parts": [{"text": "La zone Atelier a le plus de risques."}]}}]}

    ai = Assistant("KEY", ["m1"], post)
    out = ai.ask("Quelle zone ?", "[]", "fr")
    url, key, payload = calls[0]
    assert out.startswith("La zone") and key == "KEY" and "KEY" not in url and url.endswith("/models/m1:generateContent")
    assert "French" in payload["contents"][0]["parts"][0]["text"] and "HSE" in payload["system_instruction"]["parts"][0]["text"]


def test_gemini_falls_back_to_next_model_then_reports_quota():
    seq = iter([(404, {}), (200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})])
    assert Assistant("K", ["old", "new"], lambda *a: next(seq)).ask("q", "[]") == "ok"
    with pytest.raises(AssistantError) as e:
        Assistant("K", ["a", "b"], lambda *a: (429, {})).ask("q", "[]")
    assert e.value.code == "quota"


def test_gemini_without_key_and_bad_key():
    with pytest.raises(AssistantError) as e:
        Assistant("", None, lambda *a: (200, {})).ask("q", "[]")
    assert e.value.code == "no_key"
    with pytest.raises(AssistantError) as e:
        Assistant("bad", ["m"], lambda *a: (400, {"error": {"message": "API key not valid"}})).ask("q", "[]")
    assert e.value.code == "no_key"


def test_catalog_matches_the_platform_catalogue():
    assert catalog.label("fire", "fr").startswith("Flamme") and catalog.domain_of("dirt") == "quality"
    assert catalog.label("nope", "en") == "nope" and catalog.domain_label("hse", "en") == "HSE"
    assert len(catalog.RISKS) == 20


def test_alert_goes_to_the_right_manager_and_names_the_site(capsys):
    n = Notifier({"bot_token": "", "hse_chat_id": "1", "quality_chat_id": "2", "admin_chat_id": "3"}, "fr", "Usine Oran")
    ev = {"type": "detected", "domain": "quality", "level": "warn", "risk_type": "dirt", "zone": "Conditionnement", "notify": "quality"}
    n.handle(ev)
    out = capsys.readouterr().out
    assert "[Usine Oran] ALERTE Qualité — Saleté près du produit ou des aliments · Conditionnement" in out and "ALERT → quality" in out
    assert [n.chat_for(w) for w in ("hse", "quality", "admin")] == ["1", "2", "3"]
    assert Notifier({"admin_chat_id": "9"}).chat_for("hse") == "9"            # fallback to the administration chat
    assert Notifier({"quality_chat_id": "5"}).chat_for("admin") == "5"        # ...or to any chat that is set
    n.handle({"type": "resolved", "domain": "hse", "risk_type": "fire", "zone": "A", "seconds": 60})
    assert capsys.readouterr().out == ""                                       # resolved is silent by default


def test_message_texts_fr_en_ar_and_register_deadlines():
    crit = {"type": "detected", "domain": "hse", "level": "critical", "risk_type": "fire", "zone": "Atelier"}
    assert format_event(crit, "fr").startswith("HSE URGENT") and format_event(crit, "en") == "HSE URGENT — Flame / fire · Atelier"
    assert "السلامة" in format_event(crit, "ar")
    esc = {"type": "escalated", "domain": "hse", "level": "critical", "risk_type": "fire", "zone": "Atelier", "seconds": 150}
    assert "2.5 min" in format_event(esc, "en") and "ADMINISTRATION" in format_event(esc, "fr")
    assert format_event({"type": "ack", "risk_type": "fire"}, "fr") is None
    assert "expiré depuis 3 j" in format_due({"name": "Extincteur 12", "days": -3, "location": "Dépôt"}, "fr")
    assert "expires today" in format_due({"name": "X", "days": 0}, "en") and "expires in 10 d" in format_due({"name": "X", "days": 10}, "en")


def test_reports_day_and_month_from_the_local_log(tmp_path):
    st = Store(str(tmp_path / "v.db"))
    base = {"domain": "hse", "risk_type": "fire", "level": "critical", "zone": "Atelier", "responder": None, "seconds": 0, "notify": "hse", "ref": "r"}
    st.add({**base, "type": "detected"})
    st.add({**base, "type": "detected", "domain": "quality", "risk_type": "dirt", "level": "warn", "zone": "Conditionnement"})
    st.add({**base, "type": "resolved", "seconds": 120, "responder": "Samir"})
    st.add({**base, "type": "escalated", "notify": "admin"})
    r = build_report(st, "en", "day")
    assert "Daily HSE & Quality report" in r and "Risks detected: 2" in r and "of which HSE: 1" in r and "of which Quality: 1" in r
    assert "of which critical: 1" in r and "Average handling time: 2.0 min" in r and "Escalations to administration: 1" in r
    m = build_report(st, "fr", "month")
    assert "Rapport HSE & Qualité du mois" in m and "Risques détectés: 2" in m
    assert "aucune donnée" in build_report(Store(str(tmp_path / "e.db")), "fr")
    t0 = time.mktime((2026, 11, 20, 12, 0, 0, 0, 0, -1))
    from engine.report import period_start
    assert time.localtime(period_start("month", t0)).tm_mday == 1 and time.localtime(period_start("day", t0)).tm_mday == 20


def test_platform_address_comes_from_config(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(f"platform_url: ' https://veero.example.workers.dev/ '\nsites:\n  - {{id: x, zones: [{ZONE}]}}\n")
    assert load_config(str(p))["platform_url"] == "https://veero.example.workers.dev"
    p.write_text(f"sites:\n  - {{id: x, zones: [{ZONE}]}}\n")
    assert load_config(str(p))["platform_url"] == ""


def test_config_with_several_cameras_and_zones_bound_to_them(tmp_path):
    p = tmp_path / "c.yaml"
    zc = "{id: B, name: Dock, domain: hse, camera: CAM-02, polygon: [[0,0],[1,0],[1,1]], watch: [fire]}"
    p.write_text(f"""
sites:
  - id: x
    cameras:
      - {{id: CAM-01, name: Door, url: "rtsp://10.0.0.3/live"}}
      - {{id: CAM-02, name: Dock, brand: dahua, host: 192.168.1.108, user: admin, password: pw, channel: 2}}
    zones: [{ZONE}, {zc}]
""")
    s = load_config(str(p))["sites"][0]
    assert [c["id"] for c in s["cameras"]] == ["CAM-01", "CAM-02"] and s["cameras"][1]["url"].endswith("channel=2&subtype=1")
    p.write_text(p.read_text().replace("camera: CAM-02", "camera: CAM-09"))
    with pytest.raises(ValueError, match="CAM-09"):
        load_config(str(p))
    p.write_text(f"sites:\n  - {{id: x, camera: {{source: 192.168.1.25}}, zones: [{ZONE}]}}\n")      # the old single-camera form still works
    assert load_config(str(p))["sites"][0]["cameras"][0]["text"] == "192.168.1.25"
