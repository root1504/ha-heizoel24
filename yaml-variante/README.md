# Heizölpreis (heizöl24) im Home-Assistant-Dashboard

Konfiguriert für **30982 Pattensen**, **1500 L**, **1 Entladestelle**, **60 m Schlauch**.

| Datei | Inhalt |
|---|---|
| `heizoel24_package.yaml` | Preis je 100 L, Gesamtpreis 1500 L, Brent/EUR-USD, Trend-Sensor |
| `dashboard_karte.yaml` | Fertige Dashboard-Karte inkl. 30-Tage-Grafik |
| `heizoel24_ki_trend.yaml` | *Optional:* tägliche KI-Einschätzung der Weltlage |

## Installation

1. Ordner `config/packages/` anlegen und `heizoel24_package.yaml` (und optional `heizoel24_ki_trend.yaml`) hineinkopieren.
2. In `configuration.yaml`:
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
3. *Entwicklerwerkzeuge → YAML → Konfiguration prüfen*, danach Home Assistant neu starten.
4. Dashboard → Bearbeiten → Karte hinzufügen → **Manuell** → Inhalt von `dashboard_karte.yaml` einfügen.

## Entitäten

- `sensor.heizol_preis_100_l`: Preis in € je 100 L für genau diese Bestellung (60 m Schlauch über `hose=hose_l`)
- `sensor.heizol_gesamtpreis_1500_l`: Preis × 15
- `sensor.heizol_trend`: `steigend` / `seitwärts` / `fallend`, Attribute `score` und `empfehlung`
- `sensor.brent_rohol`, `sensor.eur_usd_kurs`: Marktindikatoren

## So entsteht der Trend

Weltpolitische Ereignisse (OPEC+, Nahost, Russland, Sanktionen, US-Lagerbestände)
schlagen sich zuerst im **Brent-Ölpreis** nieder. Für uns zählt außerdem der **Euro-Dollar-Kurs**.
Der Heizölpreis folgt mit einigen Tagen Verzögerung. Daraus wird ein Score gebildet:

```
Score = 0,6 × Änderung Brent in EUR (5 Tage, %) + 0,4 × Änderung Heizöl (7 Tage, %)
Score > +1,5 → steigend   |   Score < −1,5 → fallend   |   sonst seitwärts
```

Der Trend ist ein grober Hinweis und keine Prognose. Gewichte und Schwellen lassen sich im Package anpassen.

**Optional (`heizoel24_ki_trend.yaml`):** Einmal am Tag bewertet ein KI-Modell über
`ai_task.generate_data` die aktuelle Nachrichtenlage und schreibt Richtung und Begründung
in Helfer-Entitäten, die die Dashboard-Karte mit anzeigt. Dafür braucht es HA ≥ 2025.8
und eine AI-Task-Entität, z. B. von Anthropic, OpenAI oder Gemini, am besten mit
aktivierter Websuche. `ai_task.DEINE_ENTITAET` muss angepasst werden.

## Hinweise

- Die Grafik nutzt die **Langzeitstatistik**. Deshalb reicht der Monat auch dann, wenn der
  Recorder Daten nur 10 Tage aufbewahrt. Sie füllt sich ab der Installation.
- `DailyPriceXml.ashx` ist eine inoffizielle Schnittstelle von heizöl24 und kann sich ändern.
  Prüfe nach dem Start den Preis einmal mit dem Wert auf heizoel24.de mit denselben Angaben
  (1500 L, 60 m Schlauch).
- Abfrage stündlich (`scan_interval: 3600`). Häufiger ist nicht sinnvoll.
