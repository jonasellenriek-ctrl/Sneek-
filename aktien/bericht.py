"""Der Mail-Bericht: zuerst, was zu tun ist, dann Stand und Begründung."""
from __future__ import annotations

from datetime import date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape

import pandas as pd

from sneek import notify

from .depot import Depot, Order, preis

FONT = notify.FONT
AMPEL = {"gruen": ("🟢", "nichts Auffälliges gefunden"), "gelb": ("🟡", "bitte lesen"), "rot": ("🔴", "Kauf gesperrt")}


def euro(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def prozent(v: float) -> str:
    return f"{v * 100:+.1f} %".replace(".", ",")


def stamm(cfg: dict, ticker: str) -> tuple[str, str]:
    """(Name, ISIN)"""
    if ticker == cfg["kern"]["ticker"]:
        return cfg["kern"]["name"], cfg["kern"]["isin"]
    e = cfg["aktien"].get(ticker) or cfg["kern_alternativen"].get(ticker)
    return (e[0], e[1]) if e else (ticker, "")


def _tabelle(kopf: list[str], zeilen: list[list[str]]) -> str:
    zelle = f"padding:7px 8px;border-bottom:1px solid #e5e7eb;font:400 13px {FONT};color:#111827"

    def reihe(werte: list[str], tag: str) -> str:
        return "<tr>" + "".join(
            f"<{tag} style='{zelle};text-align:{'left' if i == 0 else 'right;white-space:nowrap'}'>{w}</{tag}>" for i, w in enumerate(werte)) + "</tr>"

    return ("<table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse'>"
            + reihe(kopf, "th") + "".join(reihe(z, "td") for z in zeilen) + "</table>")


def _h(text: str) -> str:
    return f"<h2 style='font:700 18px {FONT};color:#111827;margin:28px 0 8px'>{text}</h2>"


def _p(text: str, farbe: str = "#374151") -> str:
    return f"<p style='font:400 14px/1.5 {FONT};color:{farbe};margin:6px 0'>{text}</p>"


def _auftrag(o: Order, d: Depot, preise: pd.Series, cfg: dict, urteile: dict) -> str:
    name, isin = stamm(cfg, o.ticker)
    kurs = preise.get(o.ticker)
    kauf = o.art == "kauf"
    if kauf:
        menge = f"für ca. {euro(o.betrag)}"
        if kurs and pd.notna(kurs):
            menge += f" (letzter Kurs {euro(kurs)})"
    else:
        p = d.positionen[o.ticker]
        stueck = f"{p.stueck * o.anteil:.3f}".rstrip("0").rstrip(".").replace(".", ",")
        menge = ("alles, " if o.anteil >= 1 else "") + f"{stueck} Stück (ca. {euro(p.stueck * o.anteil * preis(preise, o.ticker, p))})"
    zusatz = ""
    if o.ticker in urteile:
        u = urteile[o.ticker]
        zusatz = f"<br>{AMPEL[u['ampel']][0]} {escape(u['begruendung'])}" + _quelle(u)
    farbe = "#15803d" if kauf else "#b91c1c"
    return (f"<div style='border-left:4px solid {farbe};background:#f9fafb;padding:10px 14px;margin:10px 0;"
            f"font:400 14px/1.5 {FONT};color:#111827'><b style='color:{farbe}'>{'KAUFEN' if kauf else 'VERKAUFEN'}</b> "
            f"<b>{escape(name)}</b> {menge}<br><span style='color:#6b7280'>ISIN {isin or 'unbekannt'} · {escape(o.grund)}</span>{zusatz}</div>")


def _quelle(u: dict) -> str:
    q = u.get("quelle", "")
    return f" <a href='{escape(q, quote=True)}'>Quelle</a>" if q.startswith("https://") else ""


def _bestand(d: Depot, preise: pd.Series, cfg: dict) -> str:
    z = []
    for t, p in sorted(d.positionen.items(), key=lambda x: -x[1].stueck * preis(preise, x[0], x[1])):
        k = preis(preise, t, p)
        z.append([escape(stamm(cfg, t)[0]), euro(p.stueck * k), prozent(k / p.kaufkurs - 1)])
    z.append(["Bargeld", euro(d.bargeld), ""])
    z.append(["<b>Summe</b>", f"<b>{euro(d.bargeld + d.wert(preise))}</b>", ""])
    return _tabelle(["Position", "Wert", "seit Kauf"], z)


def baue(uebung: Depot, echt: Depot | None, echt_orders: list[Order], preise: pd.Series, rang: pd.DataFrame,
         cfg: dict, urteile: dict, geprueft: bool, hinweise: list[str], stand: str) -> tuple[str, str]:
    orders, d = (echt_orders, echt) if echt else (uebung.offen, uebung)
    art = "Dein Depot" if echt else "Übungsdepot"
    tag = date.fromisoformat(stand).strftime("%d.%m.%Y")
    anzahl = "Nichts zu tun" if not orders else "1 Auftrag" if len(orders) == 1 else f"{len(orders)} Aufträge"
    betreff = f"📈 {anzahl} – Aktien-Agent {tag}"

    t = [f"<h1 style='font:800 24px {FONT};color:#111827;margin:0'>Aktien-Agent</h1>", _p(f"{art} · Schlusskurse vom {tag}", "#6b7280")]
    for h in hinweise:
        t.append(_p(f"⚠️ {escape(h)}", "#b45309"))

    t.append(_h("Was ist zu tun?"))
    if not orders:
        t.append(_p("Nichts. Abwarten gehört zum Plan."))
    else:
        t.append(_p("Gib diese Orders am nächsten Handelstag bei deinem Broker ein, Verkäufe zuerst. Vergleiche Name und ISIN." if echt else
                    "Das Übungsdepot bucht diese Orders automatisch zum nächsten Schlusskurs. Es fließt kein echtes Geld."))
        t += [_auftrag(o, d, preise, cfg, urteile) for o in sorted(orders, key=lambda o: o.art != "verkauf")]
        kaeufe = [o for o in orders if o.art == "kauf" and o.ticker in cfg["aktien"]]
        if kaeufe and not geprueft:
            t.append(_p("Die Nachrichtenlage wurde nicht von Claude geprüft (kein API-Schlüssel oder Fehler). "
                        "Schau vor einem Kauf selbst kurz nach Neuigkeiten.", "#b45309"))
    gesperrt = [x for x, u in urteile.items() if u["ampel"] == "rot"]
    for x in gesperrt:
        t.append(_p(f"🔴 <b>{escape(stamm(cfg, x)[0])}</b> gesperrt: {escape(urteile[x]['begruendung'])}{_quelle(urteile[x])}"))

    if echt:
        t += [_h("Dein Depot"), _bestand(echt, preise, cfg)]
    t.append(_h("Übungsdepot"))
    t.append(_bestand(uebung, preise, cfg))
    if uebung.verlauf:
        _, wert, vergleich = uebung.verlauf[-1]
        diff = wert - vergleich
        t.append(_p(f"Eingezahlt: {euro(uebung.eingezahlt)}. Dasselbe Geld nur im Welt-ETF wäre heute {euro(vergleich)} wert. "
                    f"Der Agent liegt <b>{euro(abs(diff))} {'darüber' if diff >= 0 else 'darunter'}</b>."))

    if len(rang):
        t.append(_h("Trendliste (Top 10)"))
        t.append(_tabelle(["Aktie", "Trend 12 Mon.", "Schwankung"], [
            [f"{i + 1}. {escape(stamm(cfg, x)[0])}", prozent(r.momentum), prozent(r.schwankung).lstrip("+")]
            for i, (x, r) in enumerate(rang.head(10).iterrows())]))

    t.append(_p("Der Agent folgt festen Regeln und kennt weder deine finanzielle Lage noch die Zukunft. "
                "Verluste sind möglich, bei Einzelaktien bis zum Totalverlust. Du entscheidest und handelst selbst.", "#6b7280"))
    html = ("<!doctype html><html lang='de'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(betreff)}</title></head><body style='margin:0;background:#f3f4f6'>"
            "<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr><td align='center' style='padding:20px 10px'>"
            "<table role='presentation' width='600' cellpadding='0' cellspacing='0' style='width:100%;max-width:600px;background:#fff;border-radius:12px'>"
            f"<tr><td style='padding:24px'>{''.join(t)}</td></tr></table></td></tr></table></body></html>")
    return betreff, html


def sende(betreff: str, html: str) -> bool:
    konto = notify.mail_account()
    if not konto:
        return False
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = betreff, f"Aktien-Agent <{konto['user']}>", konto["to"]
    msg.attach(MIMEText("Dieser Bericht braucht ein Mailprogramm, das HTML anzeigt.", "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))
    return notify.deliver(msg)
