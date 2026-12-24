import argparse
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
import yaml

from aktien import bericht, kurse, main, pruefer, rueckblick, strategie
from aktien.depot import Depot, Order, Position

CFG = yaml.safe_load((Path(__file__).resolve().parent.parent / "aktien" / "konfig.yaml").read_text())
KERN = CFG["kern"]["ticker"]


@pytest.fixture
def cfg():
    return copy.deepcopy(CFG)


def markt(tage=900, seed=1, ende="2026-12-23"):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=ende, periods=tage)
    namen = [KERN, CFG["kern_rueckblick"], *CFG["aktien"]]
    drift = rng.normal(0.0004, 0.0005, len(namen))
    eur = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(drift, 0.015, (tage, len(namen))), axis=0)), idx, namen)
    return kurse.Kurse(eur, eur.copy())


def test_isin_pruefziffern():
    alle = [v[1] for v in CFG["aktien"].values()] + [v[1] for v in CFG["kern_alternativen"].values()] + [CFG["kern"]["isin"]]
    assert len(set(alle)) == len(alle)
    for isin in alle:
        ziffern = "".join(str(int(c, 36)) for c in isin)
        summe = sum(sum(divmod(int(z) * (2 if i % 2 else 1), 10)) for i, z in enumerate(reversed(ziffern)))
        assert len(isin) == 12 and summe % 10 == 0, isin


def test_chart_lesen_pence_und_luecken():
    d = {"chart": {"result": [{"meta": {"currency": "GBp", "exchangeTimezoneName": "Europe/London"},
         "timestamp": [1766390400, 1766476800, 1766563200],
         "indicators": {"quote": [{"close": [1, 1, 1]}], "adjclose": [{"adjclose": [250.0, None, 300.0]}]}}]}}
    s, w = kurse.lies_chart(d)
    assert w == "GBP" and list(s) == [2.5, 3.0]
    assert kurse.lies_chart(None) is None and kurse.lies_chart({"chart": {"result": None}}) is None


def test_umrechnung_und_laufender_tag():
    idx = pd.to_datetime(["2026-12-21", "2026-12-22", "2026-12-23"])
    eur, _ = kurse.baue({"K": (pd.Series([10.0, 11, 12], idx), "EUR"), "U": (pd.Series([110.0, 120], idx[[0, 2]]), "USD")},
                        {"USD": pd.Series([1.1, 1.1, 1.2], idx)}, "K", pd.Timestamp("2026-12-23"))
    assert list(eur.index) == list(idx[:2])            # heutiger Tag zählt nicht
    assert eur["U"].tolist() == pytest.approx([100, 100])  # Feiertag überbrückt


def test_steuer_verlusttopf_und_pauschbetrag(cfg):
    s, d = cfg["steuer"], Depot()
    assert d._steuer(-500, 2026, s) == 0
    assert d._steuer(1200, 2026, s) == 0               # 500 Verlust + 700 Freibetrag
    assert d._steuer(400, 2026, s) == pytest.approx(100 * s["satz"])
    assert d._steuer(400, 2027, s) == 0                # neues Jahr, neuer Freibetrag


def test_split_und_dividende():
    tag = pd.Timestamp("2026-12-22")
    d = Depot(positionen={"X": Position(2, 100, 200.0)}, letzter_tag="2026-12-22", vergleich_stueck=1, vergleich_bezug=50.0)
    nativ = pd.DataFrame({"X": [20.0], KERN: [50.0]}, index=[tag])
    d.gleiche_ab(nativ, KERN)
    p = d.positionen["X"]
    assert (p.stueck, p.kaufkurs, p.bezug) == (pytest.approx(20), pytest.approx(10), 20.0)
    assert d.vergleich_stueck == 1


def _lage(cfg, **besonders):
    t = list(cfg["aktien"])
    m = pd.DataFrame({"kurs": 110.0, "linie200": 100.0, "momentum": 0.2, "schwankung": 0.2,
                      "punkte": np.linspace(3, 1, len(t))}, index=t)
    for k, v in besonders.items():
        for spalte, x in v.items():
            m.loc[k, spalte] = x
    return m, pd.concat([m.kurs, pd.Series({KERN: 100.0})])


def test_erste_entscheidung_haelt_grenzen_ein(cfg):
    m, preise = _lage(cfg)
    o = strategie.entscheide(Depot(bargeld=5000), preise, m, cfg, True)
    aktien = [x for x in o if x.ticker != KERN]
    assert len(aktien) == 5 and all(x.betrag == 200 for x in aktien)
    sektoren = [cfg["aktien"][x.ticker][2] for x in aktien]
    assert max(map(sektoren.count, sektoren)) <= 2
    assert [x.betrag for x in o if x.ticker == KERN] == [4000]


def test_kleines_depot_nur_etf(cfg):
    m, preise = _lage(cfg)
    o = strategie.entscheide(Depot(bargeld=1000), preise, m, cfg, True)
    assert [(x.ticker, x.betrag) for x in o] == [(KERN, 1000)]


def test_verkaufsregeln_und_sperre(cfg):
    m, preise = _lage(cfg, AAPL={"kurs": 90.0}, MSFT={"momentum": -0.1})
    letzter = list(cfg["aktien"])[-1]
    d = Depot(bargeld=0, positionen={"AAPL": Position(2, 100), "MSFT": Position(2, 100), letzter: Position(2, 100),
                                     "NVDA": Position(2, 200), KERN: Position(40, 100)})
    o = strategie.entscheide(d, preise, m, cfg, True, frozenset({"AVGO"}))
    assert {x.ticker for x in o if x.art == "verkauf"} == {"AAPL", "MSFT", letzter, "NVDA"}
    assert not {"AVGO", "AAPL", "NVDA"} & {x.ticker for x in o if x.art == "kauf"}
    # an normalen Tagen greift nur die Notbremse
    assert [x.ticker for x in strategie.entscheide(d, preise, m, cfg, False)] == ["NVDA"]


def test_kein_blick_in_die_zukunft():
    """Kennzahlen bis Tag T dürfen sich nicht ändern, wenn spätere Kurse andere sind."""
    k = markt()
    t = k.eur.index[600]
    anders = k.eur.copy()
    anders.iloc[601:] *= 7
    a, b = (strategie.berechne(x, list(CFG["aktien"])).am(t) for x in (k.eur, anders))
    pd.testing.assert_frame_equal(a, b)


def test_ausfuehrung_erst_am_folgetag(cfg):
    k = markt()
    kz = strategie.berechne(k.eur, list(cfg["aktien"]))
    d = Depot()
    t0, t1 = k.eur.index[-2:]
    strategie.einzahlen(d, 5000, k.eur.loc[t0], cfg)
    strategie.tag_abwickeln(d, t0, k.eur.loc[t0], kz.am(t0), cfg, True)
    assert not d.positionen and d.offen
    strategie.tag_abwickeln(d, t1, k.eur.loc[t1], kz.am(t1), cfg, False)
    assert d.positionen and all(h["tag"] == str(t1.date()) for h in d.handel)
    assert d.bargeld >= 0


def test_live_gleich_rueckblick(cfg):
    """Tag für Tag mit Speichern dazwischen kommt dasselbe heraus wie in einem Rutsch."""
    k = markt()
    kz = strategie.berechne(k.eur, list(cfg["aktien"]))
    def bis(n):
        return kurse.Kurse(k.eur.iloc[:n], k.nativ.iloc[:n])
    a, b, n = Depot(), Depot(), len(k.eur)
    main.uebung_fortschreiben(a, bis(n - 80), kz, cfg)
    b = Depot.aus_dict(json.loads(json.dumps(a.als_dict())))
    main.uebung_fortschreiben(a, k, kz, cfg)
    for i in range(n - 79, n + 1):
        b = Depot.aus_dict(json.loads(json.dumps(b.als_dict())))
        main.uebung_fortschreiben(b, bis(i), kz, cfg)
    assert a.verlauf == b.verlauf and len(a.handel) > 5


def test_rueckblick_laeuft(cfg):
    r = rueckblick.laufe(markt(), cfg)
    assert set(r["varianten"]) == {"Agent (ETF + Aktien)", "Nur Welt-ETF", "Nur der Aktienteil", "Alle Aktien der Liste"}
    assert "Jahr für Jahr" in rueckblick.als_text(r)


def test_echtes_depot_fehler_verraet_nichts():
    d = main.lies_echtes_depot("bargeld: 50\npositionen:\n  - {ticker: SAP.DE, stueck: 3, kaufkurs: 200}")
    assert d.bargeld == 50 and d.positionen["SAP.DE"].stueck == 3
    with pytest.raises(SystemExit) as e:
        main.lies_echtes_depot("bargeld: 987654\npositionen: [{ticker: GEHEIM, stueck: x}]")
    assert "987654" not in str(e.value) and "GEHEIM" not in str(e.value)


def test_vorhandener_etf_wird_aufgestockt(cfg):
    d = Depot(positionen={"EUNL.DE": Position(10, 90)})
    assert main.eigener_kern(cfg, d)["kern"]["ticker"] == "EUNL.DE" and cfg["kern"]["ticker"] == KERN


class FakeClient:
    """Erst pause_turn, dann das Ergebnis, wie bei längeren Websuchen."""
    def __init__(self, urteile):
        text = SimpleNamespace(type="text", text=json.dumps({"urteile": urteile}))
        self.antworten = [SimpleNamespace(stop_reason="pause_turn", content=[text], container=None),
                          SimpleNamespace(stop_reason="end_turn", content=[text], container=None)]
        self.messages = self

    def stream(self, **kw):
        r = self.antworten.pop(0)
        return _Strom(r)


class _Strom:
    def __init__(self, r): self.r = r
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get_final_message(self): return self.r


def test_claude_urteil_lesen(cfg):
    pytest.importorskip("anthropic")
    u = [{"ticker": "AAPL", "ampel": "rot", "begruendung": "x", "quelle": ""}, {"ticker": "ERFUNDEN", "ampel": "gruen", "begruendung": "", "quelle": ""}]
    assert set(pruefer.pruefe(["AAPL"], cfg, "2026-12-24", FakeClient(u))) == {"AAPL"}


def test_rotes_urteil_sperrt_und_ersatz_wird_geprueft(cfg, monkeypatch):
    m, preise = _lage(cfg)
    gefragt = []
    def fake(ticker, *_):
        gefragt.append(ticker)
        return {t: {"ticker": t, "ampel": "rot" if t == "AAPL" else "gruen", "begruendung": "b", "quelle": ""} for t in ticker}
    monkeypatch.setattr(pruefer, "aktiv", lambda: True)
    monkeypatch.setattr(pruefer, "pruefe", fake)
    (o,), urteile, ok = main.mit_pruefung(lambda g: [strategie.entscheide(Depot(bargeld=5000), preise, m, cfg, True, g)], cfg, "x")
    assert ok and "AAPL" not in {x.ticker for x in o} and len(gefragt) == 2
    assert len([x for x in o if x.ticker != KERN]) == 5


def test_ganzer_lauf(cfg, monkeypatch, tmp_path, caplog):
    mails = []
    monkeypatch.setattr(kurse, "lade", lambda *a, **k: markt())
    monkeypatch.setattr(main, "STAND", tmp_path / "s.json")
    monkeypatch.setattr(bericht, "sende", lambda b, h: mails.append((b, h)) or True)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("AKTIEN_DEPOT", "bargeld: 4321.5\npositionen: [{ticker: PRIVAT.DE, stueck: 7, kaufkurs: 33}]")
    args = argparse.Namespace(trocken=False, vorschau=None, immer=False)
    with caplog.at_level("INFO"):
        main.lauf(cfg, args)
    betreff, html = mails[0]
    assert "Auftr" in betreff and "KAUFEN" in html and "PRIVAT.DE" in html and "nicht von Claude geprüft" in html
    for spur in ("PRIVAT", "4321"):                   # nichts Echtes in Datei oder Log
        assert spur not in (tmp_path / "s.json").read_text() and spur not in caplog.text
    main.lauf(cfg, args)                               # kein neuer Börsentag: keine zweite Mail
    assert len(mails) == 1


def test_mailfehler_laesst_stand_unveraendert(cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(kurse, "lade", lambda *a, **k: markt())
    monkeypatch.setattr(main, "STAND", tmp_path / "s.json")
    monkeypatch.setattr(bericht, "sende", lambda *a: False)
    monkeypatch.delenv("AKTIEN_DEPOT", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        main.lauf(cfg, argparse.Namespace(trocken=False, vorschau=None, immer=False))
    assert not (tmp_path / "s.json").exists()


def test_simulation_ein_monat(cfg, monkeypatch, tmp_path):
    from aktien import simulation
    for name, datei in (("STAND", "s.json"), ("URTEILE", "u.json"), ("APP_DATEN", "d.json")):
        monkeypatch.setattr(simulation, name, tmp_path / datei)
    voll = markt(ende="2027-02-10")
    def bis(tag):
        monkeypatch.setattr(kurse, "lade", lambda *a, **k: kurse.Kurse(voll.eur.loc[:tag], voll.nativ.loc[:tag]))
        simulation.lauf(cfg)
        return json.loads((tmp_path / "d.json").read_text())
    a = bis("2026-12-23")
    assert a["wert"] == 1500 and not a["positionen"] and len(a["berichte"]) == 1
    kaeufe = [o for o in a["offen"] if o["ticker"] != KERN]
    assert 0 < len(kaeufe) <= 3 and all(o["betrag"] == 150 for o in kaeufe)
    # rotes Urteil nachtragen und denselben Tag erneut rechnen: gesperrt, kein doppelter Bericht
    rot = kaeufe[0]["ticker"]
    (tmp_path / "u.json").write_text(json.dumps({rot: {"ampel": "rot", "begruendung": "x", "quelle": ""}}))
    b = bis("2026-12-23")
    assert rot not in {o["ticker"] for o in b["offen"]} and len(b["berichte"]) == 1
    c = bis("2027-01-08")
    assert c["positionen"] and rot not in {p["ticker"] for p in c["positionen"]}
    assert [x["tag"] for x in c["berichte"]] == [str(t.date()) for t in voll.eur.loc["2026-12-23":"2027-01-08"].index]
    z = bis("2027-02-10")
    assert z["stand"] == "2027-01-28"                  # nach dem Ende zählt nichts mehr
    assert z["wert"] == pytest.approx(z["bargeld"] + sum(p["wert"] for p in z["positionen"]), abs=0.05)
