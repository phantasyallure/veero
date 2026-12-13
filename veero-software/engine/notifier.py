"""Alerts: console + Telegram. A risk goes to the manager of its domain; an unattended one is escalated to the administration."""
import json
import threading
import urllib.request

from . import catalog

MSG = {
    "fr": {
        "detected_hse": "ALERTE HSE — {risk} · {zone}", "detected_hse_critical": "HSE URGENT — {risk} · {zone}",
        "detected_quality": "ALERTE Qualité — {risk} · {zone}", "detected_quality_critical": "Qualité URGENT — {risk} · {zone}",
        "escalated": "ADMINISTRATION — {risk} · {zone} : non pris en charge depuis {min} min",
        "resolved": "RESOLU — {risk} · {zone} ({min} min)",
        "reg_expired": "RAPPEL Registre — {name}{where} : expiré depuis {n} j", "reg_today": "RAPPEL Registre — {name}{where} : expire aujourd’hui",
        "reg_soon": "RAPPEL Registre — {name}{where} : expire dans {n} j",
    },
    "en": {
        "detected_hse": "ALERT HSE — {risk} · {zone}", "detected_hse_critical": "HSE URGENT — {risk} · {zone}",
        "detected_quality": "ALERT Quality — {risk} · {zone}", "detected_quality_critical": "Quality URGENT — {risk} · {zone}",
        "escalated": "ADMINISTRATION — {risk} · {zone}: not taken in charge for {min} min",
        "resolved": "RESOLVED — {risk} · {zone} ({min} min)",
        "reg_expired": "REMINDER Register — {name}{where}: expired {n} d ago", "reg_today": "REMINDER Register — {name}{where}: expires today",
        "reg_soon": "REMINDER Register — {name}{where}: expires in {n} d",
    },
    "ar": {
        "detected_hse": "تنبيه السلامة — {risk} · {zone}", "detected_hse_critical": "السلامة عاجل — {risk} · {zone}",
        "detected_quality": "تنبيه الجودة — {risk} · {zone}", "detected_quality_critical": "الجودة عاجل — {risk} · {zone}",
        "escalated": "الإدارة — {risk} · {zone}: لم يتم التكفل به منذ {min} د",
        "resolved": "تمت المعالجة — {risk} · {zone} ({min} د)",
        "reg_expired": "تذكير السجل — {name}{where}: منتهٍ منذ {n} يوم", "reg_today": "تذكير السجل — {name}{where}: ينتهي اليوم",
        "reg_soon": "تذكير السجل — {name}{where}: ينتهي بعد {n} يوم",
    },
}


def format_event(ev, lang="fr"):
    m = MSG.get(lang, MSG["fr"])
    risk, zone, mins = catalog.label(ev.get("risk_type"), lang), ev.get("zone") or "", round((ev.get("seconds") or 0) / 60, 1)
    if ev["type"] == "detected":
        key = f"detected_{ev.get('domain') or 'hse'}" + ("_critical" if ev.get("level") == "critical" else "")
        tpl = m.get(key)
    else:
        tpl = m.get(ev["type"])
    return tpl.format(risk=risk, zone=zone, min=mins) if tpl else None


def format_due(item, lang="fr"):
    m = MSG.get(lang, MSG["fr"])
    d = int(item.get("days", 0))
    key = "reg_expired" if d < 0 else "reg_today" if d == 0 else "reg_soon"
    where = f" ({item['location']})" if item.get("location") else ""
    return m[key].format(name=item.get("name", "?"), where=where, n=abs(d))


class Notifier:
    def __init__(self, cfg, lang="fr", name=""):
        self.lang = lang
        self.name = name  # shown in every alert: several sites can share one Telegram bot
        c = cfg or {}
        self.token = c.get("bot_token") or ""
        self.chats = {"hse": str(c.get("hse_chat_id") or ""), "quality": str(c.get("quality_chat_id") or ""), "admin": str(c.get("admin_chat_id") or "")}
        self.send_resolved = bool(c.get("notify_resolved", False))

    def chat_for(self, who):
        """hse / quality / admin -> chat id; falls back to the administration chat, then to any chat that is set."""
        return self.chats.get(who) or self.chats["admin"] or next((v for v in self.chats.values() if v), "")

    def say(self, who, text):
        if self.name:
            text = f"[{self.name}] {text}"
        print(f"[ALERT → {who}] {text}", flush=True)
        chat = self.chat_for(who)
        if self.token and chat:
            threading.Thread(target=self._telegram, args=(chat, text), daemon=True).start()

    def handle(self, ev):
        if ev["type"] == "resolved" and not self.send_resolved:
            return
        who = ev.get("notify") or (ev.get("domain") if ev["type"] == "resolved" else None)
        text = format_event(ev, self.lang)
        if who and text:
            self.say(who, text)

    def _telegram(self, chat, text):
        try:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                data=json.dumps({"chat_id": chat, "text": text}).encode(),
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as e:  # never crash the engine because of a network error
            print(f"[telegram] {e}", flush=True)
