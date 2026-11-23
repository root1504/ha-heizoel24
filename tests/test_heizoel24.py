"""Tests für die Heizöl24-Integration."""

import re

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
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


def _mock(aioclient_mock):
    aioclient_mock.get(re.compile(r"https://www\.heizoel24\.de/.*"), text=XML)
    aioclient_mock.get(
        re.compile(r".*BZ=F.*"), json=_yahoo(80.0, [70, 71, None, 72, 73, 74, 75, 80])
    )
    aioclient_mock.get(
        re.compile(r".*EURUSD=X.*"), json=_yahoo(1.1, [1.1] * 8)
    )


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


async def test_yahoo_down(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.get(re.compile(r"https://www\.heizoel24\.de/.*"), text=XML)
    aioclient_mock.get(re.compile(r".*yahoo.*"), status=500)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="x")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.heizoel24_preis").state == "98.45"
    assert hass.states.get("sensor.heizoel24_brent").state == "unknown"
    assert hass.states.get("sensor.heizoel24_trend").state == "seitwaerts"
