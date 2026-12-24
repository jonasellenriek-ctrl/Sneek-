"""Start:
  python -m aktien.main lauf                                täglicher Lauf (bucht, mailt, speichert)
  python -m aktien.main lauf --trocken --vorschau b.html    nichts senden, nichts speichern
  python -m aktien.main simulation                          einmonatige Simulation fortschreiben (Daten der App)
  python -m aktien.main rueckblick                          Regeln an der Vergangenheit testen
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
from pathlib import Path

import pandas as pd
import yaml

from sneek.http import env

from . import bericht, kurse, pruefer, rueckblick, strategie
from .depot import Depot, Order, Position

ROOT = Path(__file__).resolve().parent.parent
STAND = ROOT / "state" / "aktien_uebung.json"
log = logging.getLogger("aktien")


def lies_echtes_depot(text: str | None) -> Depot | None:
    """Secret AKTIEN_DEPOT lesen. Fehlermeldungen nennen nie den Inhalt, denn die Logs sind öffentlich."""
    if not text:
        return None
    try:
        d = yaml.safe_load(text)
        return Depot(bargeld=float(d.get("bargeld", 0)), positionen={
            str(p["ticker"]): Position(float(p["stueck"]), float(p["kaufkurs"])) for p in d.get("positionen") or []})
    except (yaml.YAMLError, AttributeError, KeyError, TypeError, ValueError):
        pass
    raise SystemExit("Secret AKTIEN_DEPOT ist nicht lesbar. Bitte mit dem Beispiel in AKTIEN.md vergleichen.")


def eigener_kern(cfg: dict, d: Depot) -> dict:
    """Wer schon einen anderen Welt-ETF aus der Liste besitzt, stockt diesen weiter auf."""
    kern, andere = cfg["kern"]["ticker"], cfg["kern_alternativen"]
    vorhanden = [t for t in d.positionen if t in andere]
    if kern in d.positionen or not vorhanden:
        return cfg
    t = max(vorhanden, key=lambda t: d.positionen[t].stueck * d.positionen[t].kaufkurs)
    cfg = copy.deepcopy(cfg)
    cfg["kern_alternativen"][kern] = [cfg["kern"]["name"], cfg["kern"]["isin"]]
    cfg["kern"] = {"ticker": t, "name": andere[t][0], "isin": andere[t][1]}
    return cfg


def uebung_fortschreiben(d: Depot, k: kurse.Kurse, kz: strategie.Kennzahlen, cfg: dict) -> tuple[list[pd.Timestamp], bool]:
    """Alle neuen Börsentage nachholen. Gibt (neue Tage, war ein Entscheidungstag dabei) zurück."""
    if not d.letzter_tag:
        neu, erster = [k.eur.index[-1]], True
        strategie.einzahlen(d, cfg["uebungsdepot"]["startkapital"], k.eur.iloc[-1], cfg)
    else:
        neu, erster = list(k.eur.index[k.eur.index > pd.Timestamp(d.letzter_tag)]), False
        d.gleiche_ab(k.nativ, cfg["kern"]["ticker"])
    wechsel = strategie.monatsanfang(k.eur.index)
    voll = False
    for t in neu:
        v = erster or t in wechsel
        voll |= v
        strategie.tag_abwickeln(d, t, k.eur.loc[t], kz.am(t), cfg, voll=v)
    if neu:
        d.merke_bezug(k.nativ, cfg["kern"]["ticker"])
    return neu, voll


def mit_pruefung(plane, cfg: dict, heute: str, max_runden: int = 3) -> tuple[list[list[Order]], dict, bool]:
    """`plane(gesperrt)` liefert Orderlisten. Kandidaten prüfen lassen, rote sperren, neu planen."""
    urteile: dict[str, dict] = {}
    while True:
        rot = frozenset(t for t, u in urteile.items() if u["ampel"] == "rot")
        listen = plane(rot)
        offen = sorted({o.ticker for ol in listen for o in ol if o.art == "kauf" and o.ticker in cfg["aktien"]} - set(urteile))
        if not offen:
            return listen, urteile, True
        if not pruefer.aktiv() or max_runden == 0:
            return listen, urteile, False
        max_runden -= 1
        ergebnis = pruefer.pruefe(offen, cfg, heute)
        if not ergebnis:
            return listen, urteile, False
        urteile |= ergebnis


def lauf(cfg: dict, args: argparse.Namespace) -> None:
    uebung = Depot.aus_dict(json.loads(STAND.read_text())) if STAND.exists() else Depot()
    echt = lies_echtes_depot(env("AKTIEN_DEPOT"))
    if echt:
        cfg_echt = eigener_kern(cfg, echt)
        logging.getLogger("sneek.http").setLevel(logging.ERROR)  # nennt sonst Ticker im öffentlichen Log
    kern = cfg["kern"]["ticker"]
    zusatz = list(echt.positionen) if echt else []
    k = kurse.lade([*cfg["aktien"], *zusatz], takt=kern)
    kz = strategie.berechne(k.eur, list(cfg["aktien"]))

    neu, voll = uebung_fortschreiben(uebung, k, kz, cfg)
    if not neu and not args.immer:
        log.info("Kein neuer Börsentag seit %s", uebung.letzter_tag)
        return
    tag = k.eur.index[-1]
    preise, m = k.eur.loc[tag], kz.am(tag)
    voll_uebung = tag in strategie.monatsanfang(k.eur.index) or len(uebung.verlauf) == 1

    def plane(gesperrt: frozenset[str]) -> list[list[Order]]:
        u = strategie.entscheide(uebung, preise, m, cfg, True, gesperrt) if voll_uebung else uebung.offen
        e = strategie.entscheide(echt, preise, m, cfg_echt, voll or args.immer, gesperrt) if echt else []
        return [u, e]

    (uebung.offen, echt_orders), urteile, geprueft = mit_pruefung(plane, cfg, str(pd.Timestamp.now().date()))

    hinweise = []
    alter = (pd.Timestamp.now().normalize() - tag).days
    if alter > 5:
        hinweise.append(f"Die Kurse sind {alter} Tage alt.")
    # Fehlende Titel aus dem echten Depot nur in der Mail nennen, nie im Log
    if k.fehlend:
        hinweise.append("Ohne Kursdaten: " + ", ".join(k.fehlend) + ". Diese Werte bitte selbst im Blick behalten.")
    if echt:
        fremd = [t for t in echt.positionen if t not in cfg["aktien"] and t != kern and t not in cfg["kern_alternativen"]]
        if fremd:
            hinweise.append("Diese Werte stehen nicht auf der Liste, der Agent bewertet sie nicht: " + ", ".join(fremd))

    betreff, html = bericht.baue(uebung, echt, echt_orders, preise, strategie.rangliste(m),
                                 cfg_echt if echt else cfg, urteile, geprueft, hinweise, str(tag.date()))
    if args.vorschau:
        Path(args.vorschau).write_text(html)
    if args.trocken:
        log.info("Trockenlauf: nichts gesendet, nichts gespeichert")
        return
    orders = echt_orders if echt else uebung.offen
    if orders or args.immer or pd.Timestamp.now().weekday() == cfg["bericht"]["wochentag"]:
        if not bericht.sende(betreff, html):
            raise SystemExit("Bericht konnte nicht gesendet werden. Der Stand bleibt unverändert, der nächste Lauf holt alles nach.")
    STAND.parent.mkdir(exist_ok=True)
    STAND.write_text(json.dumps(uebung.als_dict(), indent=1, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("befehl", choices=["lauf", "simulation", "rueckblick"])
    ap.add_argument("--trocken", action="store_true", help="nichts senden, nichts speichern")
    ap.add_argument("--vorschau", help="Bericht als HTML-Datei speichern")
    ap.add_argument("--immer", action="store_true", help="auch ohne Anlass voll prüfen und mailen")
    ap.add_argument("--jahre", type=int, default=13, help="Länge des Rückblicks")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    cfg = yaml.safe_load((ROOT / "aktien" / "konfig.yaml").read_text())
    if args.befehl == "lauf":
        lauf(cfg, args)
    elif args.befehl == "simulation":
        from . import simulation
        simulation.lauf(cfg)
    else:
        k = kurse.lade(list(cfg["aktien"]), takt=cfg["kern_rueckblick"], jahre=args.jahre)
        print(rueckblick.als_text(rueckblick.laufe(k, cfg)))


if __name__ == "__main__":
    main()
