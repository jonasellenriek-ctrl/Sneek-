# 📈 Aktien-Agent

Der Agent sagt dir per E-Mail, **was du kaufen oder verkaufen sollst und warum**. Er handelt nie selbst:
Orders gibst du bei deinem Broker auf. Nebenher führt er ein **Übungsdepot** mit 5.000 € Spielgeld,
damit du siehst, ob er besser ist als ein einfacher Welt-ETF.

## Der Plan

| Teil | Anteil | Was |
|---|---|---|
| **Kern** | 80 % | ein Welt-ETF (Vanguard FTSE All-World, IE00BK5BQT80), kaufen und liegen lassen |
| **Einzelaktien** | 20 % | höchstens 5 Aktien aus einer Liste großer Firmen, nach festen Regeln |

Regeln für die Einzelaktien, geprüft am ersten Börsentag jedes Monats:

- **Kaufen:** Aktien mit dem stärksten Aufwärtstrend im Verhältnis zur Schwankung, höchstens zwei je Sektor.
- **Verkaufen:** Kurs unter der 200-Tage-Linie, Trend nicht mehr positiv oder aus den besten 10 gefallen.
- **Notbremse, täglich:** Verkauf ab 25 % Verlust.
- **Claude-Prüfung (optional):** Claude sucht vor jedem Kauf nach Warnsignalen in den Nachrichten.
  Er kann einen Kauf sperren, aber keinen auslösen.

Unter etwa 2.500 € kauft der Agent nur den ETF, weil Gebühren kleine Aktienpositionen auffressen.

## Ehrlich gesagt: Was bringt das?

Rückblick 2015 bis Dezember 2026, nach Gebühren und laufender Steuer:

| | pro Jahr | Schwankung | größter Rückgang |
|---|---|---|---|
| Agent (80 % ETF + 20 % Aktien) | 13,9 % | 15,5 % | −31,9 % |
| Nur Welt-ETF | 11,2 % | 15,9 % | −33,6 % |
| Nur der Aktienteil | 20,6 % | 22,2 % | −27,9 % |
| **Alle Aktien der Liste, ohne Regeln** (ohne Kosten) | **20,7 %** | **15,7 %** | −30,8 % |

**Der Vorsprung vor dem ETF ist kein Beweis, dass der Agent gut auswählt.** Die Liste stammt von heute und
enthält Firmen, von denen man inzwischen weiß, dass sie groß geworden sind. 2015 wusste das niemand.
Wer alle Aktien der Liste ohne jede Regel gehalten hätte, lag gleichauf und das mit weniger Schwankung.
2025 und 2026 lag der Aktienteil sogar deutlich hinter dem ETF.

Deshalb: Der ETF ist der eigentliche Vermögensaufbau. Der Aktienteil ist ein begrenztes Experiment.
Lass das Übungsdepot **mindestens sechs Monate** laufen, bevor du echtes Geld in Einzelaktien steckst.
Auch das ist kein Beweis, aber du merkst, ob du mit den Schwankungen zurechtkommst.

## Einmonatige Simulation mit App
`python -m aktien.main simulation` rechnet ein eigenes Übungsdepot mit 1.500 € weiter (23.12.2026 bis 28.1.2027,
Einstellungen in `aktien/simulation.yaml`) und schreibt die Daten der App nach `aktien/app/daten.json`.
Der Stand liegt in `state/simulation.json`, die Nachrichtenprüfung in `state/simulation_urteile.json`.

## Einrichtung

### 1. Agent starten
1. Diesen Stand in den Standard-Branch übernehmen. Geplante Läufe startet GitHub nur dort.
2. *Actions → Aktien-Agent → Run workflow*. Die erste Mail kommt nach wenigen Minuten.

Der Mailversand nutzt dieselben Secrets wie Sneek. Danach läuft der Agent Dienstag bis Samstag früh und
schreibt nur, wenn etwas zu tun ist, dazu samstags ein kurzer Wochenbericht.
GitHub startet geplante Läufe oft einige Stunden später.

### 2. Claude-Prüfung einschalten (optional, kostet Geld)
API-Schlüssel auf [platform.claude.com](https://platform.claude.com) anlegen, dort ein **Ausgabenlimit** setzen und den Schlüssel
als Secret `ANTHROPIC_API_KEY` speichern. Geprüft wird nur, wenn Käufe anstehen, meist einmal im Monat.
An Claude gehen nur die Namen der Kandidaten, keine Depotdaten.

### 3. Depot eröffnen
- Günstige Orders (um 1 €) und kostenlose ETF-Sparpläne bieten zum Beispiel Trade Republic und Scalable Capital.
  Preise ändern sich, also vorher auf der Seite des Anbieters nachsehen.
- **Freistellungsauftrag** über bis zu 1.000 € einrichten (2.000 € bei gemeinsamer Veranlagung), sonst zahlst du
  auch auf kleine Gewinne Steuer.
- Richte einen **monatlichen Sparplan** auf den Welt-ETF ein.

### 4. Echtes Depot anbinden (erst nach der Übungsphase)
**Dieses Repo ist öffentlich.** Trag dein Depot nie in eine Datei ein, sondern nur in das Secret `AKTIEN_DEPOT`
(*Settings → Secrets and variables → Actions*):

```yaml
bargeld: 800
positionen:
  - {ticker: VWCE.DE, stueck: 30, kaufkurs: 130.50}
  - {ticker: SAP.DE, stueck: 1.5, kaufkurs: 190}
```

Die Mail rechnet dann mit deinem echten Depot. Nach jeder Order musst du das Secret anpassen.
GitHub zeigt den alten Inhalt nicht an, also heb dir eine Kopie auf. Ticker stehen in `aktien/konfig.yaml`.

## Bevor du echtes Geld investierst
- Notgroschen von drei bis sechs Monatsausgaben auf dem Tagesgeldkonto, teure Schulden zuerst tilgen.
- Nur Geld, das du mindestens zehn Jahre nicht brauchst. Der ETF fiel im Rückblick zeitweise um ein Drittel.
- Kein Handel auf Kredit, keine Hebelprodukte.
- Ab Januar 2027 gibt es das staatlich geförderte **Altersvorsorgedepot** (bis zu 540 € Grundzulage im Jahr).
  Für Geld, das bis zur Rente liegen bleibt, lohnt der Vergleich.

## Anpassen
Alles steht in `aktien/konfig.yaml`: Startkapital und Sparrate der Übung, ETF-Anteil, Anzahl der Aktien, Liste.
Teste Änderungen mit *Run workflow → rueckblick*. Dreh aber nicht so lange an den Werten, bis der Rückblick gut
aussieht: Damit passt du die Regeln nur an die Vergangenheit an.

```bash
pip install -r requirements-aktien.txt
python -m aktien.main lauf --trocken --immer --vorschau bericht.html
python -m aktien.main rueckblick
python -m pytest
```

## Grenzen
- Kurse kommen von einer inoffiziellen Yahoo-Schnittstelle. Fehlen zu viele, entscheidet der Agent nichts,
  der Lauf schlägt fehl und GitHub meldet das.
- Nach Firmenumbauten ändern sich Ticker und ISIN. Fehlt ein Wert, steht das in der Mail. Vergleiche vor jeder Order Name und ISIN.
- Die Steuer ist vereinfacht: ohne Kirchensteuer, Vorabpauschale, Steuer auf Dividenden und auf einen späteren ETF-Verkauf.
- Der Agent kennt deine finanzielle Lage nicht und ersetzt keine Anlageberatung.
