"""Sensoren für Heizöl24."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import CURRENCY_EURO, PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_HOSE,
    CONF_LITRE,
    CONF_UNLOADING_POINTS,
    CONF_ZIPCODE,
    DOMAIN,
    TREND_FALLING,
    TREND_OPTIONS,
    TREND_RISING,
)
from .coordinator import Heizoel24ConfigEntry, Heizoel24Coordinator, Heizoel24Data

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class Heizoel24SensorDescription(SensorEntityDescription):
    """Beschreibung eines Sensors."""

    value_fn: Callable[[Heizoel24Coordinator, Heizoel24Data], Any]
    attrs_fn: Callable[[Heizoel24Coordinator, Heizoel24Data], dict[str, Any]] | None = None
    # Nur verfügbar, wenn heizöl24 schon einen Preis geliefert hat
    needs_offer: bool = False


def _trend_icon(trend: str | None) -> str:
    if trend == TREND_RISING:
        return "mdi:trending-up"
    if trend == TREND_FALLING:
        return "mdi:trending-down"
    return "mdi:trending-neutral"


SENSORS: tuple[Heizoel24SensorDescription, ...] = (
    Heizoel24SensorDescription(
        key="preis",
        translation_key="preis",
        icon="mdi:oil",
        native_unit_of_measurement=CURRENCY_EURO,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        needs_offer=True,
        value_fn=lambda c, d: d.offer.price_100l,
        attrs_fn=lambda c, d: {
            "postleitzahl": c.settings[CONF_ZIPCODE],
            "menge_liter": c.settings[CONF_LITRE],
            "entladestellen": c.settings[CONF_UNLOADING_POINTS],
            "schlauch": c.settings[CONF_HOSE],
            "abgerufen": d.fetched_at.isoformat() if d.fetched_at else None,
            "veraltet": d.stale,
            "hinweis": d.fetch_error,
            **d.offer.details,
        },
    ),
    Heizoel24SensorDescription(
        key="gesamtpreis",
        translation_key="gesamtpreis",
        icon="mdi:cash",
        native_unit_of_measurement=CURRENCY_EURO,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        needs_offer=True,
        value_fn=lambda c, d: d.total_price,
    ),
    Heizoel24SensorDescription(
        key="trend",
        translation_key="trend",
        device_class=SensorDeviceClass.ENUM,
        options=TREND_OPTIONS,
        value_fn=lambda c, d: d.trend,
        attrs_fn=lambda c, d: {
            "score": d.score,
            "heizoel_aenderung_7_tage": d.oil_change_7d,
            "brent_eur_aenderung_5_tage": d.brent_eur_change_5d,
        },
    ),
    Heizoel24SensorDescription(
        key="trend_score",
        translation_key="trend_score",
        icon="mdi:scale-balance",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c, d: d.score,
    ),
    Heizoel24SensorDescription(
        key="aenderung_7_tage",
        translation_key="aenderung_7_tage",
        icon="mdi:percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        needs_offer=True,
        value_fn=lambda c, d: d.oil_change_7d,
    ),
    Heizoel24SensorDescription(
        key="brent",
        translation_key="brent",
        icon="mdi:barrel",
        native_unit_of_measurement="USD/bbl",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c, d: d.market.brent_usd,
        attrs_fn=lambda c, d: {
            "quelle": d.market.brent_source,
            "aenderung_5_tage": d.market.brent_change_5d,
            "fehler": d.market.errors or None,
        },
    ),
    Heizoel24SensorDescription(
        key="brent_eur_aenderung_5_tage",
        translation_key="brent_eur_aenderung_5_tage",
        icon="mdi:chart-line",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c, d: d.brent_eur_change_5d,
    ),
    Heizoel24SensorDescription(
        key="eurusd",
        translation_key="eurusd",
        icon="mdi:currency-eur",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
        value_fn=lambda c, d: d.market.eurusd,
        attrs_fn=lambda c, d: {"quelle": d.market.eurusd_source},
    ),
    Heizoel24SensorDescription(
        key="ki_trend",
        translation_key="ki_trend",
        icon="mdi:robot",
        device_class=SensorDeviceClass.ENUM,
        options=TREND_OPTIONS,
        value_fn=lambda c, d: c.ki_trend.get("richtung"),
        attrs_fn=lambda c, d: {
            "begruendung": c.ki_trend.get("begruendung"),
            "aktualisiert": c.ki_trend.get("aktualisiert"),
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Heizoel24ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen."""
    coordinator = entry.runtime_data
    async_add_entities(Heizoel24Sensor(coordinator, desc) for desc in SENSORS)


class Heizoel24Sensor(CoordinatorEntity[Heizoel24Coordinator], SensorEntity):
    """Ein Heizöl24-Sensor."""

    _attr_has_entity_name = True
    _attr_attribution = "Daten: heizoel24.de, CNBC/Yahoo/FRED, EZB"
    entity_description: Heizoel24SensorDescription

    def __init__(
        self, coordinator: Heizoel24Coordinator, description: Heizoel24SensorDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        # Feste, sprachunabhängige Entity-IDs, damit Dashboard-Karte und Blueprint passen
        self.entity_id = f"sensor.{DOMAIN}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="HeizOel24",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.heizoel24.de/",
        )

    @property
    def available(self) -> bool:
        if self.entity_description.key == "ki_trend":
            return True  # gespeicherte KI-Einschätzung, unabhängig vom Abruf
        data = self.coordinator.data
        if not super().available or data is None:
            return False
        return not self.entity_description.needs_offer or data.offer is not None

    @property
    def native_value(self) -> Any:
        if not self.available:
            return None
        return self.entity_description.value_fn(self.coordinator, self.coordinator.data)

    @property
    def icon(self) -> str | None:
        if self.entity_description.key in ("trend", "ki_trend"):
            return _trend_icon(self.native_value)
        return self.entity_description.icon

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None or not self.available:
            return None
        return self.entity_description.attrs_fn(self.coordinator, self.coordinator.data)
