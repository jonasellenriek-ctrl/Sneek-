"""Rückblick (Backtest): Was hätten dieselben Regeln in der Vergangenheit gebracht?

Vorsicht beim Lesen: Die Aktienliste stammt von heute und enthält lauter Firmen, die groß
geworden sind. Das schönt jedes Ergebnis. Deshalb läuft "alle Aktien der Liste gleich
gewichtet" mit: Nur was darüber hinausgeht, kann überhaupt von den Regeln kommen.
"""
from __future__ import annotations

import copy

import pandas as pd

from . import strategie
from .depot import Depot
from .kurse import Kurse


def kennwerte(verlauf: pd.Series) -> dict:
    jahre = (verlauf.index[-1] - verlauf.index[0]).days / 365.25
    tage = verlauf.pct_change().dropna()
    return {"rendite": (verlauf.iloc[-1] / verlauf.iloc[0]) ** (1 / jahre) - 1,
            "schwankung": tage.std() * 252 ** 0.5,
            "rueckgang": (verlauf / verlauf.cummax() - 1).min()}


def simuliere(k: Kurse, cfg: dict, kern_anteil: float) -> tuple[pd.Series, pd.Series, Depot]:
    cfg = copy.deepcopy(cfg)
    cfg["strategie"]["kern_anteil"] = kern_anteil
    cfg["uebungsdepot"]["sparrate"] = 0
    kz = strategie.berechne(k.eur, list(cfg["aktien"]))
    tage = k.eur.index[260:]
    wechsel = strategie.monatsanfang(k.eur.index)
    d = Depot()
    strategie.einzahlen(d, cfg["uebungsdepot"]["startkapital"], k.eur.loc[tage[0]], cfg)
    for i, t in enumerate(tage):
        strategie.tag_abwickeln(d, t, k.eur.loc[t], kz.am(t), cfg, voll=i == 0 or t in wechsel)
    v = pd.DataFrame(d.verlauf, columns=["tag", "depot", "vergleich"])
    v.index = pd.to_datetime(v.tag)
    return v.depot, v.vergleich, d


def laufe(k: Kurse, cfg: dict) -> dict:
    cfg = copy.deepcopy(cfg)
    kern = cfg["kern"]["ticker"] = cfg["kern_rueckblick"]
    start = cfg["uebungsdepot"]["startkapital"]
    gesamt, etf, d1 = simuliere(k, cfg, cfg["strategie"]["kern_anteil"])
    nur_aktien, _, d2 = simuliere(k, cfg, 0.0)
    spalten = [a for a in cfg["aktien"] if a in k.eur]
    gleich = (1 + k.eur[spalten].pct_change(fill_method=None).mean(axis=1).loc[gesamt.index[1]:]).cumprod()
    gleich = pd.concat([pd.Series({gesamt.index[0]: 1.0}), gleich]) * start

    varianten = {"Agent (ETF + Aktien)": gesamt, "Nur Welt-ETF": etf,
                 "Nur der Aktienteil": nur_aktien, "Alle Aktien der Liste": gleich}
    jahre = (gesamt.index[-1] - gesamt.index[0]).days / 365.25
    return {
        "von": str(gesamt.index[0].date()), "bis": str(gesamt.index[-1].date()), "kern": kern, "start": start,
        "varianten": {n: {**{x: round(float(y), 4) for x, y in kennwerte(v).items()}, "ende": round(float(v.iloc[-1]))}
                      for n, v in varianten.items()},
        "orders_pro_jahr": round(len(d1.handel) / jahre, 1),
        "steuer": round(d1.steuer_gezahlt), "steuer_nur_aktien": round(d2.steuer_gezahlt),
        "jahre": {str(j): {n: round(float(v[v.index.year == j].iloc[-1] / v[v.index.year < j].iloc[-1] - 1), 4)
                           for n, v in varianten.items()}
                  for j in sorted(set(gesamt.index.year)) if (gesamt.index.year < j).any()},
    }


def als_text(r: dict) -> str:
    z = [f"Rückblick {r['von']} bis {r['bis']}, Start {r['start']} €, nach Gebühren und laufender Steuer", "",
         f"{'':24}{'pro Jahr':>10}{'Schwankung':>12}{'größter Rückgang':>18}{'Endwert':>10}"]
    for n, v in r["varianten"].items():
        z.append(f"{n:24}{v['rendite']:>10.1%}{v['schwankung']:>12.1%}{v['rueckgang']:>18.1%}{v['ende']:>9} €")
    z += ["", f"Orders pro Jahr: {r['orders_pro_jahr']}, gezahlte Steuer: {r['steuer']} €", "", "Jahr für Jahr:"]
    for j, w in r["jahre"].items():
        z.append(f"  {j}  " + "  ".join(f"{n}: {x:+.1%}" for n, x in w.items()))
    return "\n".join(z)
