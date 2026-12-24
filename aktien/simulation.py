"""Einmonatige Simulation: rechnet neue Börsentage nach, schreibt Tagesberichte und die Daten der App.

Urteile aus der Nachrichtenprüfung stehen in state/simulation_urteile.json
({Ticker: {ampel, begruendung, quelle, tag}}). Rote Urteile sperren einen Kauf.
"""
from __future__ import annotations

import copy
import json
import logging
import re
from pathlib import Path

import pandas as pd
import yaml

from . import kurse, strategie
from .bericht import euro, prozent, stamm
from .depot import Depot, preis
from .main import uebung_fortschreiben

ROOT = Path(__file__).resolve().parent.parent
STAND = ROOT / "state" / "simulation.json"
URTEILE = ROOT / "state" / "simulation_urteile.json"
APP_DATEN = ROOT / "aktien" / "app" / "daten.json"
log = logging.getLogger("aktien")


def lies_konfig(basis: dict) -> dict:
    cfg = copy.deepcopy(basis)
    for k, v in yaml.safe_load((ROOT / "aktien" / "simulation.yaml").read_text()).items():
        if isinstance(v, dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def _json(pfad: Path, sonst):
    return json.loads(pfad.read_text()) if pfad.exists() else sonst


def einfach(grund: str, cfg: dict) -> str:
    """Begründungen der Strategie für Einsteiger umformulieren."""
    if grund.startswith("Kern:"):
        return "Grundlage des Depots, mehrere tausend Firmen weltweit"
    m = re.match(r"Rang (\d+) der Trendliste", grund)
    return f"Platz {m[1]} von {len(cfg['aktien'])} Firmen beim Kurstrend der letzten 12 Monate" if m else grund


def tagesbericht(d: Depot, k: kurse.Kurse, cfg: dict) -> dict:
    """Bericht zum letzten Tag von `k`, in einfachen Sätzen."""
    tag, wert, vergleich = d.verlauf[-1]
    vorher = d.verlauf[-2][1] if len(d.verlauf) > 1 else wert
    diff = wert - vorher
    handel = [h for h in d.handel if h["tag"] == tag]
    neu = {h["ticker"] for h in handel}
    saetze = []
    if len(d.verlauf) == 1:
        saetze.append(f"Die Simulation startet mit {euro(wert)} Spielgeld.")
    elif abs(diff) < 0.005:
        saetze.append(f"Dein Spielgeld ist unverändert {euro(wert)} wert.")
    else:
        saetze.append(f"Dein Spielgeld ist {euro(wert)} wert, {euro(abs(diff))} {'mehr' if diff > 0 else 'weniger'} als am Börsentag davor.")

    schritte = {}
    if len(k.eur) > 1:
        for t in d.positionen:
            if t not in neu and t in k.eur and k.eur[t].iloc[-2:].notna().all():
                schritte[t] = float(k.eur[t].iloc[-1] / k.eur[t].iloc[-2] - 1)
    if len(schritte) > 1:
        hoch, tief = max(schritte, key=schritte.get), min(schritte, key=schritte.get)
        saetze.append(f"Am besten lief {stamm(cfg, hoch)[0]} ({prozent(schritte[hoch])}), am schwächsten {stamm(cfg, tief)[0]} ({prozent(schritte[tief])}).")
    for art, wort in (("verkauf", "Verkauft"), ("kauf", "Gekauft")):
        namen = [stamm(cfg, h["ticker"])[0] for h in handel if h["art"] == art]
        if namen:
            saetze.append(f"{wort}: {', '.join(namen)}.")
    if len(d.verlauf) > 1 and not handel:
        saetze.append("Der Agent hat nichts gekauft oder verkauft.")
    if len(d.verlauf) > 1 and d.positionen:
        ab = wert - vergleich
        saetze.append(f"Nur mit dem Welt-ETF hättest du {euro(vergleich)}, also {euro(abs(ab))} {'weniger' if ab > 0 else 'mehr'}.")
    return {"tag": tag, "wert": wert, "vergleich": vergleich, "diff": round(diff, 2), "text": " ".join(saetze).replace(" €", "\u00a0€").replace(" %", "\u00a0%"),
            "handel": [{**h, "name": stamm(cfg, h["ticker"])[0], "betrag": round(h["stueck"] * h["kurs"], 2), "grund": einfach(h["grund"], cfg)} for h in handel]}


def app_daten(d: Depot, berichte: list[dict], preise: pd.Series, cfg: dict, urteile: dict, beendet: bool) -> dict:
    positionen = []
    for t, p in d.positionen.items():
        kauf = next(h for h in reversed(d.handel) if h["ticker"] == t and h["art"] == "kauf")
        kurs = preis(preise, t, p)
        name, isin = stamm(cfg, t)
        positionen.append({"ticker": t, "name": name, "isin": isin, "kern": t == cfg["kern"]["ticker"],
                           "sektor": cfg["aktien"][t][2] if t in cfg["aktien"] else "Welt-ETF",
                           "wert": round(p.stueck * kurs, 2), "einsatz": round(p.stueck * p.kaufkurs, 2),
                           "kurs": round(kurs, 2), "stueck": round(p.stueck, 4), "seit": kauf["tag"], "grund": einfach(kauf["grund"], cfg),
                           "pruefung": urteile.get(t)})
    positionen.sort(key=lambda p: -p["wert"])
    return {"start": str(cfg["start"]), "ende": str(cfg["ende"]), "stand": d.letzter_tag, "beendet": beendet,
            "einsatz": d.eingezahlt, "wert": d.verlauf[-1][1], "vergleich": d.verlauf[-1][2], "bargeld": round(d.bargeld, 2),
            "gebuehren": round(len(d.handel) * cfg["kosten"]["gebuehr"], 2), "positionen": positionen,
            "offen": [] if beendet else [
                {"art": o.art, "ticker": o.ticker, "name": stamm(cfg, o.ticker)[0], "isin": stamm(cfg, o.ticker)[1],
                 "betrag": o.betrag, "anteil": o.anteil, "grund": einfach(o.grund, cfg), "pruefung": urteile.get(o.ticker)} for o in d.offen],
            "gesperrt": [{"name": stamm(cfg, t)[0], **u} for t, u in urteile.items() if u["ampel"] == "rot"],
            "berichte": berichte}


def rechne(d: Depot, berichte: list[dict], k: kurse.Kurse, cfg: dict, urteile: dict) -> int:
    """Alle neuen Börsentage zwischen Start und Ende einzeln durchgehen. Gibt deren Anzahl zurück."""
    start, ende = pd.Timestamp(cfg["start"]), pd.Timestamp(cfg["ende"])
    ab = pd.Timestamp(d.letzter_tag) if d.letzter_tag else start - pd.Timedelta(days=1)
    neu = [t for t in k.eur.index if ab < t <= ende]
    kz = strategie.berechne(k.eur, list(cfg["aktien"]))
    gesperrt = frozenset(t for t, u in urteile.items() if u["ampel"] == "rot")
    for t in neu:
        bis = kurse.Kurse(k.eur.loc[:t], k.nativ.loc[:t])
        uebung_fortschreiben(d, bis, kz, cfg)
        berichte.append(tagesbericht(d, bis, cfg))
    if d.letzter_tag:  # bei einem Entscheidungstag mit den Sperren neu planen, auch wenn der Tag schon gerechnet ist
        t = pd.Timestamp(d.letzter_tag)
        if len(d.verlauf) == 1 or t in strategie.monatsanfang(k.eur.index[k.eur.index <= t]):
            d.offen = strategie.entscheide(d, k.eur.loc[t], kz.am(t), cfg, True, gesperrt)
    return len(neu)


def lauf(basis: dict) -> None:
    cfg = lies_konfig(basis)
    stand = _json(STAND, {"depot": None, "berichte": []})
    d = Depot.aus_dict(stand["depot"]) if stand["depot"] else Depot()
    berichte, urteile = stand["berichte"], _json(URTEILE, {})
    k = kurse.lade(list(cfg["aktien"]), takt=cfg["kern"]["ticker"])
    neu = rechne(d, berichte, k, cfg, urteile)
    beendet = pd.Timestamp.now(tz="Europe/Berlin").tz_localize(None).normalize() > pd.Timestamp(cfg["ende"])

    STAND.write_text(json.dumps({"depot": d.als_dict(), "berichte": berichte}, indent=1, ensure_ascii=False))
    daten = app_daten(d, berichte, k.eur.loc[pd.Timestamp(d.letzter_tag)], cfg, urteile, beendet)
    APP_DATEN.write_text(json.dumps(daten, indent=1, ensure_ascii=False))
    print(f"Neue Börsentage: {neu}, Stand {d.letzter_tag}, beendet: {beendet}")
    print(berichte[-1]["text"])
    for o in daten["offen"]:
        print(f"Vorgemerkt: {o['art']} {o['name']} ({o['ticker']}) {o['betrag'] or ''} – {o['grund']} – "
              f"Prüfung: {(o['pruefung'] or {}).get('ampel', 'FEHLT' if o['ticker'] in cfg['aktien'] and o['art'] == 'kauf' else '-')}")
    if k.fehlend:
        print("Ohne Kursdaten:", ", ".join(k.fehlend))
