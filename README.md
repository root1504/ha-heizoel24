# Heizöl24 Preis für Home Assistant

Zeigt den aktuellen Heizölpreis von **heizöl24** für deine Bestellung (PLZ, Menge,
Entladestellen, Schlauchlänge), den Verlauf und einen groben **Preistrend**.

## Installation mit einem Klick

**1. Über HACS installieren**

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=root1504&repository=ha-heizoel24&category=integration)

Im HACS-Dialog auf **Herunterladen** klicken, danach Home Assistant **neu starten**.

**2. Integration hinzufügen**

[![Integration hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=heizoel24)

Im Formular eintragen:
- **Postleitzahl:** z. B. 30982
- **Bestellmenge:** z. B. 1500 L
- **Entladestellen:** z. B. 1
- **Schlauchlänge:** z. B. 60 m

Die Angaben lassen sich später über **Konfigurieren** ändern.

**3. Optional: KI-Einschätzung der Weltlage**

[![Blueprint importieren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Froot1504%2Fha-heizoel24%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fheizoel24_ki_trend.yaml)

Aus dem Blueprint eine Automation erstellen und deine AI-Task-Entität auswählen.
Das setzt Home Assistant ab Version 2025.8 voraus, außerdem eine KI-Integration wie
Anthropic, OpenAI oder Gemini, am besten mit Websuche.

**4. Dashboard-Karte**

Dashboard bearbeiten → **Karte hinzufügen** → **Manuell** → den Inhalt von
[`dashboard_karte.yaml`](dashboard_karte.yaml) einfügen. Für Karten gibt es leider keinen Installations-Button.

## Sensoren

| Entität | Bedeutung |
|---|---|
| `sensor.heizoel24_preis` | Bestpreis in € je 100 L |
| `sensor.heizoel24_gesamtpreis` | Preis für die gesamte Bestellmenge |
| `sensor.heizoel24_trend` | `steigend` / `seitwaerts` / `fallend` |
| `sensor.heizoel24_trend_score` | Zahlenwert hinter dem Trend |
| `sensor.heizoel24_aenderung_7_tage` | Heizöl-Preisänderung über 7 Tage in % |
| `sensor.heizoel24_brent` | Brent-Rohöl in USD, Attribute `quelle` und `fehler` |
| `sensor.heizoel24_brent_eur_aenderung_5_tage` | Brent in Euro, Änderung über 5 Tage in % |
| `sensor.heizoel24_eurusd` | Wechselkurs EUR/USD |
| `sensor.heizoel24_ki_trend` | KI-Einschätzung, mit Begründung als Attribut |

Außerdem gibt es den Dienst `heizoel24.set_ki_trend`, den der Blueprint benutzt.

## So entsteht der Trend

Weltpolitische Ereignisse wie OPEC+-Beschlüsse, Konflikte, Sanktionen oder US-Lagerbestände
zeigen sich zuerst im **Brent-Ölpreis**. Für uns zählt dazu der **Euro-Dollar-Kurs**.
Der Heizölpreis folgt mit einigen Tagen Verzögerung.

```
Score = 0,6 × Brent in EUR (Änderung 5 Tage, %) + 0,4 × Heizöl (Änderung 7 Tage, %)
> +1,5 → steigend   |   < −1,5 → fallend   |   sonst seitwärts
```

Die Heizöl-Änderung fließt erst ein, wenn die Integration mindestens einen Tag läuft.
Der Trend ist ein grober Hinweis und keine Prognose.

## Hinweise

- heizöl24 wird höchstens einmal pro Stunde abgefragt, auch nicht öfter bei Neustarts.
  Meldet heizöl24 „429 Too Many Requests“, pausiert die Integration mindestens 2 Stunden
  und zeigt so lange den letzten Preis an. Im Attribut `veraltet` steht dann `true`,
  im Attribut `hinweis` der Grund. Die YAML-Variante bitte **nicht** zusätzlich aktiv lassen,
  sonst fragen beide ab.
- Der Preis wird stündlich abgefragt. Die 30-Tage-Grafik nutzt die Langzeitstatistik und
  füllt sich ab der Installation.
- `DailyPriceXml.ashx` ist eine inoffizielle Schnittstelle von heizöl24 und kann sich ändern.
  Vergleiche den Preis nach der Einrichtung einmal mit heizoel24.de.
- Marktdaten, jeweils mit Ausweichquellen:
  - **Brent:** CNBC, ersatzweise Yahoo Finance, ersatzweise FRED (dort einige Tage verzögert).
    Eine Quelle, die einen Fehler meldet, wird eine Stunde lang ausgelassen, nach
    „429 Too Many Requests“ sechs Stunden lang.
  - **EUR/USD:** Europäische Zentralbank, ersatzweise Yahoo

  Das Attribut `quelle` am Brent-Sensor zeigt, welche Quelle gerade genutzt wird. Ist keine
  Quelle erreichbar, steht der Grund im Attribut `fehler` und im Home-Assistant-Protokoll.
  Der Heizölpreis läuft in jedem Fall weiter.
- Ohne HACS gibt es die reine YAML-Variante im Ordner [`yaml-variante/`](yaml-variante/).
