"""Daily / monthly HSE & quality report (text, FR/EN/AR) built from the local SQLite log."""
import time

from . import catalog

L = {
    "fr": dict(title_d="Veero — Rapport HSE & Qualité du jour", title_m="Veero — Rapport HSE & Qualité du mois", detected="Risques détectés",
               hse="dont HSE", quality="dont Qualité", critical="dont critiques", resolved="Risques résolus", avg="Temps moyen de traitement",
               longest="Traitement le plus long", escalated="Escalades vers l’administration", top="Risque le plus fréquent",
               zone="Zone la plus exposée", none="aucune donnée", unit="min"),
    "en": dict(title_d="Veero — Daily HSE & Quality report", title_m="Veero — Monthly HSE & Quality report", detected="Risks detected",
               hse="of which HSE", quality="of which Quality", critical="of which critical", resolved="Risks resolved", avg="Average handling time",
               longest="Longest handling time", escalated="Escalations to administration", top="Most frequent risk",
               zone="Most exposed zone", none="no data", unit="min"),
    "ar": dict(title_d="Veero — تقرير اليوم (السلامة والجودة)", title_m="Veero — تقرير الشهر (السلامة والجودة)", detected="مخاطر تم رصدها",
               hse="منها السلامة والبيئة", quality="منها الجودة", critical="منها حرجة", resolved="مخاطر تمت معالجتها", avg="متوسط وقت المعالجة",
               longest="أطول وقت معالجة", escalated="تصعيدات إلى الإدارة", top="الخطر الأكثر تكراراً",
               zone="المنطقة الأكثر تعرضاً", none="لا توجد بيانات", unit="د"),
}


def period_start(period="day", now=None):
    t = time.localtime(now or time.time())
    day = 1 if period == "month" else t.tm_mday
    return time.mktime((t.tm_year, t.tm_mon, day, 0, 0, 0, 0, 0, -1))


def build_report(store, lang="fr", period="day", now=None):
    t = L.get(lang, L["fr"])
    lang = lang if lang in L else "fr"
    ev = store.since(period_start(period, now))
    det = [e for e in ev if e["type"] == "detected"]
    res = [e for e in ev if e["type"] == "resolved"]
    esc = [e for e in ev if e["type"] == "escalated"]
    mn = lambda s: f"{s / 60:.1f} {t['unit']}"
    lines = [t["title_m" if period == "month" else "title_d"], "", f"{t['detected']}: {len(det)}",
             f"   {t['hse']}: {sum(e['domain'] == 'hse' for e in det)}", f"   {t['quality']}: {sum(e['domain'] == 'quality' for e in det)}",
             f"   {t['critical']}: {sum(e['level'] == 'critical' for e in det)}", f"{t['resolved']}: {len(res)}"]
    if res:
        w = max(res, key=lambda e: e["seconds"] or 0)
        lines += [f"{t['avg']}: {mn(sum(e['seconds'] or 0 for e in res) / len(res))}", f"{t['longest']}: {mn(w['seconds'] or 0)} ({w['zone']})"]
    else:
        lines.append(f"{t['avg']}: {t['none']}")
    lines.append(f"{t['escalated']}: {len(esc)}")
    for key, name in (("risk_type", "top"), ("zone", "zone")):
        counts = {}
        for e in det:
            k = catalog.label(e[key], lang) if key == "risk_type" else e[key]
            if k:
                counts[k] = counts.get(k, 0) + 1
        if counts:
            k, n = max(counts.items(), key=lambda kv: kv[1])
            lines.append(f"{t[name]}: {k} ({n})")
    return "\n".join(lines)
