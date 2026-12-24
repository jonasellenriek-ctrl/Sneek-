"""Depot: Bestände, Bargeld, Kosten und (vereinfachte) deutsche Steuer."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd


@dataclass
class Position:
    stueck: float
    kaufkurs: float                 # Durchschnitt in Euro inkl. Kaufkosten
    bezug: float | None = None      # letzter Kurs in Handelswährung, erkennt Splits/Dividenden


@dataclass
class Order:
    art: str                        # "kauf" | "verkauf"
    ticker: str
    grund: str
    betrag: float = 0.0             # Kauf: Euro
    anteil: float = 1.0             # Verkauf: Anteil der Position


@dataclass
class Depot:
    bargeld: float = 0.0
    positionen: dict[str, Position] = field(default_factory=dict)
    offen: list[Order] = field(default_factory=list)
    eingezahlt: float = 0.0
    vergleich_stueck: float = 0.0   # dieselben Einzahlungen, komplett im Welt-ETF
    vergleich_bezug: float | None = None
    letzter_tag: str = ""
    verlusttopf: float = 0.0
    freibetrag_jahr: int = 0
    freibetrag_genutzt: float = 0.0
    steuer_gezahlt: float = 0.0
    handel: list[dict] = field(default_factory=list)
    verlauf: list[list] = field(default_factory=list)   # [Tag, Depotwert, Vergleichswert]

    def wert(self, preise: pd.Series, nur: set[str] | None = None) -> float:
        return sum(p.stueck * preis(preise, t, p) for t, p in self.positionen.items() if nur is None or t in nur)

    # --- Buchungen -------------------------------------------------------
    def kaufe(self, o: Order, kurs: float, tag: str, kosten: dict) -> None:
        betrag = min(o.betrag, self.bargeld)
        if betrag <= kosten["gebuehr"]:
            return
        stueck = (betrag - kosten["gebuehr"]) / (kurs * (1 + kosten["spanne"]))
        alt = self.positionen.get(o.ticker)
        gesamt = stueck + (alt.stueck if alt else 0)
        einstand = betrag + (alt.stueck * alt.kaufkurs if alt else 0)
        self.positionen[o.ticker] = Position(gesamt, einstand / gesamt)
        self.bargeld -= betrag
        self._notiere(tag, o, stueck, kurs, 0.0)

    def verkaufe(self, o: Order, kurs: float, tag: str, kosten: dict, steuer: dict) -> None:
        p = self.positionen[o.ticker]
        stueck = p.stueck * o.anteil
        erloes = stueck * kurs * (1 - kosten["spanne"]) - kosten["gebuehr"]
        gewinn = erloes - stueck * p.kaufkurs
        abzug = self._steuer(gewinn, int(tag[:4]), steuer)
        self.bargeld += erloes - abzug
        self.steuer_gezahlt += abzug
        if o.anteil >= 1:
            del self.positionen[o.ticker]
        else:
            p.stueck -= stueck
        self._notiere(tag, o, stueck, kurs, gewinn)

    def _steuer(self, gewinn: float, jahr: int, steuer: dict) -> float:
        """Aktienverluste mindern spätere Aktiengewinne, danach greift der Pauschbetrag."""
        if jahr != self.freibetrag_jahr:
            self.freibetrag_jahr, self.freibetrag_genutzt = jahr, 0.0
        if gewinn <= 0:
            self.verlusttopf -= gewinn
            return 0.0
        verrechnet = min(gewinn, self.verlusttopf)
        self.verlusttopf -= verrechnet
        gewinn -= verrechnet
        frei = min(gewinn, steuer["pauschbetrag"] - self.freibetrag_genutzt)
        self.freibetrag_genutzt += frei
        return (gewinn - frei) * steuer["satz"]

    def _notiere(self, tag: str, o: Order, stueck: float, kurs: float, gewinn: float) -> None:
        self.handel.append({"tag": tag, "art": o.art, "ticker": o.ticker, "stueck": round(stueck, 4),
                            "kurs": round(kurs, 4), "gewinn": round(gewinn, 2), "grund": o.grund})

    # --- Splits und Dividenden ------------------------------------------
    def gleiche_ab(self, nativ: pd.DataFrame, kern: str) -> None:
        """Yahoo rechnet nach Split oder Dividende alle alten Kurse um. Der Vergleich mit dem
        gemerkten Kurs vom selben Tag zeigt den Faktor; die Stückzahl wird passend korrigiert
        (Dividenden gelten damit als wieder angelegt)."""
        tag = pd.Timestamp(self.letzter_tag) if self.letzter_tag else None
        if tag is None or tag not in nativ.index:
            return
        if self.vergleich_bezug and pd.notna(nativ.at[tag, kern]):
            self.vergleich_stueck *= self.vergleich_bezug / float(nativ.at[tag, kern])
        for t, p in self.positionen.items():
            neu = nativ.at[tag, t] if t in nativ else None
            if p.bezug and neu is not None and pd.notna(neu) and abs(neu / p.bezug - 1) > 1e-4:
                f = neu / p.bezug
                p.stueck, p.kaufkurs, p.bezug = p.stueck / f, p.kaufkurs * f, float(neu)

    def merke_bezug(self, nativ: pd.DataFrame, kern: str) -> None:
        self.vergleich_bezug = float(nativ.at[pd.Timestamp(self.letzter_tag), kern])
        for t, p in self.positionen.items():
            v = nativ.at[pd.Timestamp(self.letzter_tag), t] if t in nativ else None
            if v is not None and pd.notna(v):
                p.bezug = float(v)

    # --- Speichern -------------------------------------------------------
    def als_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def aus_dict(cls, d: dict) -> "Depot":
        d = dict(d)
        d["positionen"] = {t: Position(**p) for t, p in d.get("positionen", {}).items()}
        d["offen"] = [Order(**o) for o in d.get("offen", [])]
        return cls(**d)


def preis(preise: pd.Series, ticker: str, p: Position) -> float:
    """Aktueller Kurs; ohne Kursdaten hilfsweise der Kaufkurs."""
    v = preise.get(ticker)
    return float(v) if v is not None and pd.notna(v) else p.kaufkurs
