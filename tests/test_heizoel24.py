"""Tests für die Heizöl24-Integration."""

import re
from datetime import timedelta

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.heizoel24.api import parse_heizoel24_xml
from custom_components.heizoel24.const import DOMAIN
from custom_components.heizoel24.coordinator import compute_trend

XML = (
    '<?xml version="1.0" encoding="utf-8"?><result><deliveries><delivery>'
    '<price unit="EUR">98,45</price><dealer>Muster GmbH</dealer>'
    "</delivery></deliveries></result>"
)
DATA = {"zipcode": "30982", "litre": 1500, "unloading_points": 1, "hose": "hose_l"}


def _yahoo(price, closes):
    return {
        "chart": {
            "result": [
                {"meta": {"regularMarketPrice": price},
                 "indicators": {"quote": [{"close": closes}]}}
            ]
        }
    }


ECB = (
    '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" '
    'xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"><Cube>'
    + "".join(
        f'<Cube time="2026-11-{d:02d}"><Cube currency="USD" rate="1.1000"/>'
        '<Cube currency="JPY" rate="160"/></Cube>'
        for d in range(30, 20, -1)
    )
    + "</Cube></gesmes:Envelope>"
)
CNBC = {"FormattedQuoteResult": {"FormattedQuote": [{"symbol": "@LCO.1", "last": "94.50"}]}}
FRED = "observation_date,DCOILBRENTEU\n2026-11-20,70\n2026-11-21,.\n" + "".join(
    f"2026-11-2{i},{v}\n" for i, v in zip(range(2, 9), [71, 72, 73, 74, 75, 76, 80])
)


def _mock(aioclient_mock, yahoo=True, cnbc=False, fred=True, ecb=True):
    aioclient_mock.get(re.compile(r"https://www\.heizoel24\.de/.*"), text=XML)
    if yahoo:
        aioclient_mock.get(
            re.compile(r".*yahoo.*BZ=F.*"),
            json=_yahoo(80.0, [70, 71, None, 72, 73, 74, 75, 80]),
        )
        aioclient_mock.get(re.compile(r".*yahoo.*EURUSD.*"), json=_yahoo(1.1, [1.1] * 8))
    else:
        aioclient_mock.get(re.compile(r".*yahoo.*"), status=429)
    if cnbc:
        aioclient_mock.get(re.compile(r".*cnbc.*"), json=CNBC)
    else:
        aioclient_mock.get(re.compile(r".*cnbc.*"), status=503)
    aioclient_mock.get(re.compile(r".*fred.*"), text=FRED if fred else "", status=200 if fred else 500)
    aioclient_mock.get(re.compile(r".*ecb.*"), text=ECB if ecb else "", status=200 if ecb else 500)


def test_parse():
    offer = parse_heizoel24_xml(XML)
    assert offer.price_100l == 98.45
    assert offer.details == {"dealer": "Muster GmbH"}


def test_trend():
    assert compute_trend(5.0, 0.0) == (3.0, "steigend")
    assert compute_trend(-5.0, -2.0) == (-3.8, "fallend")
    assert compute_trend(None, None) == (0.0, "seitwaerts")


async def test_config_flow(hass: HomeAssistant, aioclient_mock):
    _mock(aioclient_mock)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**DATA, "litre": 1500.0}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA
    await hass.async_block_till_done()
    url = str(aioclient_mock.mock_calls[0][1])
    assert "zipcode=30982" in url and "litre=1500" in url and "hose=hose_l" in url


async def test_invalid_zip(hass: HomeAssistant, aioclient_mock):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**DATA, "zipcode": "123"}
    )
    assert result["errors"] == {"base": "invalid_zipcode"}


async def test_sensors_and_service(hass: HomeAssistant, aioclient_mock):
    _mock(aioclient_mock)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="x")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.heizoel24_preis").state == "98.45"
    assert hass.states.get("sensor.heizoel24_preis").attributes["dealer"] == "Muster GmbH"
    assert hass.states.get("sensor.heizoel24_gesamtpreis").state == "1476.75"
    assert hass.states.get("sensor.heizoel24_brent").state == "80.0"
    # Brent +12,68 % in 5 Tagen (80/71), EUR/USD unverändert -> steigend
    assert hass.states.get("sensor.heizoel24_brent_eur_aenderung_5_tage").state == "12.68"
    trend = hass.states.get("sensor.heizoel24_trend")
    assert trend.state == "steigend"
    assert trend.attributes["icon"] == "mdi:trending-up"
    assert hass.states.get("sensor.heizoel24_ki_trend").state == "unknown"

    await hass.services.async_call(
        DOMAIN, "set_ki_trend",
        {"richtung": "fallend", "begruendung": "OPEC erhöht Förderung"},
        blocking=True,
    )
    await hass.async_block_till_done()
    ki = hass.states.get("sensor.heizoel24_ki_trend")
    assert ki.state == "fallend"
    assert ki.attributes["begruendung"] == "OPEC erhöht Förderung"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def _setup(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="x")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_cnbc_and_ecb(hass: HomeAssistant, aioclient_mock):
    _mock(aioclient_mock, yahoo=False, cnbc=True)
    await _setup(hass)
    brent = hass.states.get("sensor.heizoel24_brent")
    assert brent.state == "94.5"
    assert brent.attributes["quelle"] == "CNBC"
    # Yahoo wird gar nicht erst gefragt, wenn CNBC liefert
    assert not any("yahoo" in str(c[1]) and "BZ" in str(c[1]) for c in aioclient_mock.mock_calls)
    eurusd = hass.states.get("sensor.heizoel24_eurusd")
    assert eurusd.state == "1.1"
    assert eurusd.attributes["quelle"] == "EZB"
    # CNBC liefert keinen Verlauf -> am ersten Tag noch keine Änderung
    assert hass.states.get("sensor.heizoel24_brent_eur_aenderung_5_tage").state == "unknown"


async def test_fallback_fred(hass: HomeAssistant, aioclient_mock):
    _mock(aioclient_mock, yahoo=False)
    await _setup(hass)
    assert hass.states.get("sensor.heizoel24_brent").attributes["quelle"] == "FRED"
    assert hass.states.get("sensor.heizoel24_brent").state == "80.0"
    # 80 / 72 - 1 = 11,11 %, EUR/USD unverändert
    assert hass.states.get("sensor.heizoel24_brent_eur_aenderung_5_tage").state == "11.11"


async def test_all_market_sources_down(hass: HomeAssistant, aioclient_mock, caplog):
    _mock(aioclient_mock, yahoo=False, fred=False, ecb=False)
    await _setup(hass)
    assert "Brent-Kurs konnte von keiner Quelle geladen werden" in caplog.text
    assert hass.states.get("sensor.heizoel24_preis").state == "98.45"
    assert hass.states.get("sensor.heizoel24_brent").state == "unknown"
    assert hass.states.get("sensor.heizoel24_brent").attributes["fehler"]
    assert hass.states.get("sensor.heizoel24_trend").state == "seitwaerts"


def _heizoel_calls(aioclient_mock):
    return sum(1 for c in aioclient_mock.mock_calls if "heizoel24.de" in str(c[1]))


def _mock_market(aioclient_mock):
    aioclient_mock.get(re.compile(r".*cnbc.*"), status=503)
    aioclient_mock.get(re.compile(r".*yahoo.*BZ=F.*"), json=_yahoo(80.0, [80] * 8))
    aioclient_mock.get(re.compile(r".*yahoo.*EURUSD.*"), json=_yahoo(1.1, [1.1] * 8))
    aioclient_mock.get(re.compile(r".*ecb.*"), text=ECB)


async def test_429_without_cache(hass: HomeAssistant, aioclient_mock, freezer):
    """429 beim ersten Start: Einrichtung klappt, keine Wiederholungsschleife."""
    aioclient_mock.get(
        re.compile(r"https://www\.heizoel24\.de/.*"),
        status=429,
        headers={"Retry-After": "10800"},
    )
    _mock_market(aioclient_mock)
    entry = await _setup(hass)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.states.get("sensor.heizoel24_preis").state == "unavailable"
    assert hass.states.get("sensor.heizoel24_gesamtpreis").state == "unavailable"
    # Marktdaten und KI-Trend laufen unabhängig von heizöl24
    assert hass.states.get("sensor.heizoel24_brent").state == "80.0"
    assert hass.states.get("sensor.heizoel24_trend").state == "seitwaerts"
    assert hass.states.get("sensor.heizoel24_ki_trend").state == "unknown"
    await hass.services.async_call(
        DOMAIN, "set_ki_trend", {"richtung": "steigend", "begruendung": "Test"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.heizoel24_ki_trend").state == "steigend"
    coordinator = entry.runtime_data
    # Retry-After 3 h > Mindestpause 2 h
    assert (coordinator.blocked_until - dt_util.utcnow()).total_seconds() > 10000

    calls = _heizoel_calls(aioclient_mock)
    freezer.tick(timedelta(hours=1, minutes=1))
    await coordinator.async_refresh()
    assert _heizoel_calls(aioclient_mock) == calls  # während der Pause kein Abruf

    # Pause gilt auch nach dem Neuladen der Integration
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _heizoel_calls(aioclient_mock) == calls


async def test_restart_uses_cache(hass: HomeAssistant, aioclient_mock):
    """Neustart innerhalb einer Stunde fragt heizöl24 nicht erneut ab."""
    _mock(aioclient_mock)
    entry = await _setup(hass)
    assert _heizoel_calls(aioclient_mock) == 1
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _heizoel_calls(aioclient_mock) == 1
    state = hass.states.get("sensor.heizoel24_preis")
    assert state.state == "98.45"
    assert state.attributes["veraltet"] is False


async def test_429_with_cache(hass: HomeAssistant, aioclient_mock, freezer):
    """429 bei vorhandenem Preis: alter Preis bleibt sichtbar, als veraltet markiert."""
    _mock(aioclient_mock)
    entry = await _setup(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(r"https://www\.heizoel24\.de/.*"), status=429)
    _mock_market(aioclient_mock)
    freezer.tick(timedelta(hours=1))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get("sensor.heizoel24_preis")
    assert state.state == "98.45"
    assert state.attributes["veraltet"] is True
    assert "429" in state.attributes["hinweis"]


async def test_backoff_on_errors(hass: HomeAssistant, aioclient_mock, freezer):
    """Sonstige Fehler: Wartezeit verdoppelt sich."""
    aioclient_mock.get(re.compile(r"https://www\.heizoel24\.de/.*"), status=500)
    _mock_market(aioclient_mock)
    entry = await _setup(hass)
    c = entry.runtime_data
    first = c.blocked_until - dt_util.utcnow()
    assert timedelta(minutes=14) < first <= timedelta(minutes=15)
    freezer.tick(timedelta(minutes=16))
    await c.async_refresh()
    second = c.blocked_until - dt_util.utcnow()
    assert timedelta(minutes=29) < second <= timedelta(minutes=30)


async def test_yahoo_429_cooldown(hass: HomeAssistant, aioclient_mock, freezer):
    """Nach 429 wird Yahoo 6 Stunden nicht mehr angefragt, Fehler sind kurz."""
    _mock(aioclient_mock, yahoo=False)
    entry = await _setup(hass)
    errors = hass.states.get("sensor.heizoel24_brent").attributes["fehler"]
    assert "Yahoo: 429 Too Many Requests" in errors
    assert "CNBC: 503 Service Unavailable" in errors

    def yahoo_calls():
        return sum(1 for c in aioclient_mock.mock_calls if "yahoo" in str(c[1]) and "BZ" in str(c[1]))

    before = yahoo_calls()
    freezer.tick(timedelta(hours=2))
    await entry.runtime_data.async_refresh()
    assert yahoo_calls() == before
    freezer.tick(timedelta(hours=5))
    await entry.runtime_data.async_refresh()
    assert yahoo_calls() == before + 1
