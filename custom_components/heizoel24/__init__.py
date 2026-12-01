"""Heizöl24 – Heizölpreis, Verlauf und Trend für Home Assistant."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import ATTR_DIRECTION, ATTR_REASON, DOMAIN, SERVICE_SET_KI_TREND, TREND_OPTIONS
from .coordinator import Heizoel24ConfigEntry, Heizoel24Coordinator

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SET_KI_TREND_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DIRECTION): vol.In(TREND_OPTIONS),
        vol.Optional(ATTR_REASON, default=""): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Dienst registrieren."""

    async def _set_ki_trend(call: ServiceCall) -> None:
        reason = call.data[ATTR_REASON][:500]
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            entry.runtime_data.set_ki_trend(call.data[ATTR_DIRECTION], reason)

    hass.services.async_register(
        DOMAIN, SERVICE_SET_KI_TREND, _set_ki_trend, schema=SET_KI_TREND_SCHEMA
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: Heizoel24ConfigEntry) -> bool:
    """Eintrag einrichten."""
    coordinator = Heizoel24Coordinator(hass, entry)
    await coordinator.async_load()
    # Kein first_refresh: ein Fehler soll keine schnelle Wiederholungsschleife
    # auslösen (das verlängert eine 429-Sperre). Der Coordinator versucht es
    # selbst mit Pausen erneut.
    await coordinator.async_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload(hass: HomeAssistant, entry: Heizoel24ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: Heizoel24ConfigEntry) -> bool:
    """Eintrag entladen."""
    await entry.runtime_data.async_flush()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
