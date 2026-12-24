"""Die Regeln. Rückblick, Übungsdepot und echtes Depot nutzen genau denselben Code.

Einmal im Monat (erster Börsentag):
  1. Aktien nach Trendstärke ordnen: Kursanstieg der letzten 12 Monate ohne den letzten,
     geteilt durch die Schwankung.
  2. Nur Aktien über ihrer 200-Tage-Linie und mit positivem Trend kommen in Frage.
  3. Verkauft wird, was diese Bedingung verletzt oder deutlich zurückfällt.
  4. Freie Plätze füllen, höchstens zwei Aktien je Sektor. Restliches Geld in den Welt-ETF.
Täglich: Notbremse bei großem Verlust.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .depot import Depot, Order, preis


@dataclass
class Kennzahlen:
    momentum: pd.DataFrame
    schwankung: pd.DataFrame
    linie200: pd.DataFrame
    preise: pd.DataFrame

    def am(self, tag: pd.Timestamp) -> pd.DataFrame:
        d = pd.DataFrame({"kurs": self.preise.loc[tag], "momentum": self.momentum.loc[tag],
                          "schwankung": self.schwankung.loc[tag], "linie200": self.linie200.loc[tag]})
        d["punkte"] = d.momentum / d.schwankung
        return d


def berechne(eur: pd.DataFrame, aktien: list[str]) -> Kennzahlen:
    p = eur[[a for a in aktien if a in eur]]
    return Kennzahlen(
        momentum=p.shift(21) / p.shift(252) - 1,
        schwankung=p.pct_change(fill_method=None).rolling(126, min_periods=100).std() * 252 ** 0.5,
        linie200=p.rolling(200, min_periods=180).mean(),
        preise=p,
    )


def rangliste(m: pd.DataFrame) -> pd.DataFrame:
    """Zulässige Aktien, beste zuerst."""
    m = m.dropna()
    return m[(m.kurs > m.linie200) & (m.momentum > 0)].sort_values("punkte", ascending=False)


def monatsanfang(tage: pd.DatetimeIndex) -> set[pd.Timestamp]:
    """Erster Börsentag jedes Monats (der allererste Tag der Reihe zählt nicht)."""
    return {b for a, b in zip(tage[:-1], tage[1:]) if a.month != b.month}


def entscheide(depot: Depot, preise: pd.Series, m: pd.DataFrame, cfg: dict, voll: bool,
               gesperrt: frozenset[str] = frozenset()) -> list[Order]:
    s, kern, aktien = cfg["strategie"], cfg["kern"]["ticker"], cfg["aktien"]
    kern_alle = {kern, *cfg.get("kern_alternativen", [])}
    n = s["anzahl_aktien"]
    gehalten = [t for t in depot.positionen if t in aktien]
    orders: list[Order] = []

    for t in gehalten:
        p = depot.positionen[t]
        if preis(preise, t, p) < p.kaufkurs * (1 - s["notbremse"]):
            orders.append(Order("verkauf", t, f"Notbremse: mehr als {s['notbremse']:.0%} unter Kaufkurs"))
    if not voll:
        return orders

    rang = rangliste(m)
    platz = {t: i + 1 for i, t in enumerate(rang.index)}
    weg = {o.ticker for o in orders}
    for t in gehalten:
        if t in weg or t not in m.index or m.loc[t].isna().any():
            continue  # ohne vollständige Daten nichts überstürzen
        if m.at[t, "kurs"] <= m.at[t, "linie200"]:
            grund = "Kurs unter der 200-Tage-Linie"
        elif t not in platz:
            grund = "12-Monats-Trend nicht mehr positiv"
        elif platz[t] > n * s["halte_puffer"]:
            grund = f"auf Rang {platz[t]} zurückgefallen"
        else:
            continue
        orders.append(Order("verkauf", t, grund))
        weg.add(t)

    # Nur Kern, Aktien der Liste und Bargeld zählen; andere Bestände rührt der Agent nicht an
    gesamt = depot.bargeld + depot.wert(preise, kern_alle | set(aktien))
    scheibe = gesamt * (1 - s["kern_anteil"]) / n if n else 0.0
    bar = depot.bargeld + sum(depot.positionen[t].stueck * preis(preise, t, depot.positionen[t]) for t in weg)

    bleibt = [t for t in gehalten if t not in weg]
    for t in bleibt:
        w = depot.positionen[t].stueck * preis(preise, t, depot.positionen[t])
        if w > 2 * scheibe and w - scheibe >= s["mindestorder"]:
            orders.append(Order("verkauf", t, "Position zu groß geworden, Gewinn teilweise sichern", anteil=1 - scheibe / w))
            bar += w - scheibe

    frei = max(0, n - len(bleibt))
    sektoren = [aktien[t][2] for t in bleibt]
    if scheibe >= s["mindestorder"]:
        for t in rang.index:
            if not frei or bar < s["mindestorder"]:
                break
            if t in bleibt or t in weg or t in gesperrt or sektoren.count(aktien[t][2]) >= s["max_pro_sektor"]:
                continue
            betrag = min(scheibe, bar)
            orders.append(Order("kauf", t, f"Rang {platz[t]} der Trendliste, freier Platz", betrag=round(betrag, 2)))
            bar -= betrag
            frei -= 1
            sektoren.append(aktien[t][2])
        bar -= frei * scheibe  # Geld für leere Plätze zurückhalten
    if bar >= s["mindestorder"]:
        orders.append(Order("kauf", kern, "Kern: freies Geld in den Welt-ETF", betrag=round(bar, 2)))
    return orders


def tag_abwickeln(depot: Depot, tag: pd.Timestamp, preise: pd.Series, m: pd.DataFrame, cfg: dict, voll: bool) -> None:
    """Ein Börsentag: erst die Orders vom Vortag ausführen, dann neu entscheiden.
    So nutzt keine Entscheidung den Kurs, zu dem sie selbst ausgeführt wird."""
    datum = str(tag.date())
    vertagt = []
    for o in sorted(depot.offen, key=lambda o: o.art != "verkauf"):  # Verkäufe zuerst
        kurs = preise.get(o.ticker)
        if kurs is None or pd.isna(kurs):
            vertagt.append(o)  # kein Handel an diesem Tag, morgen erneut versuchen
            continue
        if o.art == "verkauf":
            depot.verkaufe(o, float(kurs), datum, cfg["kosten"], cfg["steuer"])
        else:
            depot.kaufe(o, float(kurs), datum, cfg["kosten"])
    if voll and depot.eingezahlt and cfg["uebungsdepot"]["sparrate"]:
        einzahlen(depot, cfg["uebungsdepot"]["sparrate"], preise, cfg)
    neu = entscheide(depot, preise, m, cfg, voll)
    depot.offen = neu if voll else neu + [o for o in vertagt if o.ticker not in {n.ticker for n in neu}]
    depot.letzter_tag = datum
    depot.verlauf.append([datum, round(depot.bargeld + depot.wert(preise), 2),
                          round(depot.vergleich_stueck * preise[cfg["kern"]["ticker"]], 2)])


def einzahlen(depot: Depot, betrag: float, preise: pd.Series, cfg: dict) -> None:
    k = cfg["kosten"]
    depot.bargeld += betrag
    depot.eingezahlt += betrag
    depot.vergleich_stueck += (betrag - k["gebuehr"]) / (preise[cfg["kern"]["ticker"]] * (1 + k["spanne"]))
