"""Tageskurse von Yahoo Finance laden und in Euro umrechnen.

Genutzt werden bereinigte Schlusskurse (Dividenden und Aktiensplits eingerechnet).
Die Schnittstelle ist inoffiziell und kann ausfallen, deshalb bricht `lade` lieber ab,
als mit lückenhaften Daten zu entscheiden.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import quote

import pandas as pd

from sneek.http import get_json

log = logging.getLogger(__name__)
URL = "https://query1.finance.yahoo.com/v8/finance/chart/"


@dataclass
class Kurse:
    eur: pd.DataFrame               # Zeilen: Börsentage, Spalten: Ticker, in Euro
    nativ: pd.DataFrame             # dasselbe in Handelswährung (für Splits/Dividenden)
    fehlend: list[str] = field(default_factory=list)


def lies_chart(daten: dict | None) -> tuple[pd.Series, str] | None:
    """Yahoo-Antwort -> (Kursreihe, Währung). None, wenn nichts Brauchbares drin ist."""
    try:
        r = daten["chart"]["result"][0]
        ind = r["indicators"]
        werte = (ind.get("adjclose") or ind["quote"])[0]
        werte = werte.get("adjclose") or werte["close"]
        waehrung = r["meta"]["currency"]
        zeit = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert(r["meta"]["exchangeTimezoneName"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    s = pd.Series(werte, index=zeit.tz_localize(None).normalize(), dtype="float64").dropna()
    s = s[s > 0]
    s = s[~s.index.duplicated(keep="last")]
    if s.empty:
        return None
    if waehrung == "GBp":  # London notiert in Pence
        s, waehrung = s / 100, "GBP"
    return s, waehrung


def _hole(ticker: str, jahre: int) -> tuple[pd.Series, str] | None:
    ab = int(time.time() - jahre * 366 * 86400)
    return lies_chart(get_json(URL + quote(ticker), {
        "period1": ab, "period2": int(time.time()), "interval": "1d", "events": "div,splits"}))


def baue(reihen: dict[str, tuple[pd.Series, str]], devisen: dict[str, pd.Series],
         takt: str, heute: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Alles auf die Börsentage von `takt` bringen und in Euro umrechnen.
    Der laufende Tag zählt nicht, weil sein Schlusskurs noch nicht feststeht."""
    tage = reihen[takt][0].index
    tage = tage[tage < heute]

    def auf_tage(s: pd.Series) -> pd.Series:
        # Feiertage überbrücken, aber höchstens fünf Tage lang
        return s[s.index < heute].reindex(tage.union(s.index[s.index < heute])).ffill(limit=5).reindex(tage)

    nativ = pd.DataFrame({t: auf_tage(s) for t, (s, _) in reihen.items()})
    eur = pd.DataFrame({t: nativ[t] if w == "EUR" else nativ[t] / auf_tage(devisen[w])
                        for t, (_, w) in reihen.items()})
    return eur, nativ


def lade(ticker: list[str], takt: str, jahre: int = 3, max_fehlend: float = 0.2) -> Kurse:
    alle = list(dict.fromkeys([takt, *ticker]))
    with ThreadPoolExecutor(max_workers=4) as pool:  # wenige gleichzeitig, sonst drosselt Yahoo
        geladen = dict(zip(alle, pool.map(lambda t: _hole(t, jahre), alle)))
    reihen = {t: r for t, r in geladen.items() if r}
    fehlend = [t for t in alle if t not in reihen]
    if takt in fehlend or len(fehlend) > max_fehlend * len(ticker):
        raise RuntimeError(f"Zu viele Kurse fehlen ({len(fehlend)} Ticker). Es wird nichts entschieden.")

    devisen = {}
    for w in {w for _, w in reihen.values()} - {"EUR"}:
        r = _hole(f"EUR{w}=X", jahre)
        if r is None:
            raise RuntimeError(f"Wechselkurs EUR/{w} fehlt. Es wird nichts entschieden.")
        devisen[w] = r[0]
    heute = pd.Timestamp.now(tz="Europe/Berlin").tz_localize(None).normalize()
    eur, nativ = baue(reihen, devisen, takt, heute)
    log.info("Kurse: %d Werte bis %s", eur.shape[1], eur.index[-1].date())
    return Kurse(eur, nativ, fehlend)
