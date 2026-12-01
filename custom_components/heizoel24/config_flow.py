"""Einrichtungsdialog für Heizöl24."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .api import Heizoel24Error, NoPriceError, RateLimitedError, fetch_offer
from .const import (
    CONF_HOSE,
    CONF_LITRE,
    CONF_UNLOADING_POINTS,
    CONF_ZIPCODE,
    DEFAULT_HOSE,
    DEFAULT_LITRE,
    DEFAULT_UNLOADING_POINTS,
    DEFAULT_ZIPCODE,
    DOMAIN,
    HOSE_OPTIONS,
)


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_ZIPCODE, default=defaults[CONF_ZIPCODE]): TextSelector(),
            vol.Required(CONF_LITRE, default=defaults[CONF_LITRE]): NumberSelector(
                NumberSelectorConfig(
                    min=500, max=32000, step=100, unit_of_measurement="L",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_UNLOADING_POINTS, default=defaults[CONF_UNLOADING_POINTS]
            ): NumberSelector(
                NumberSelectorConfig(min=1, max=10, step=1, mode=NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_HOSE, default=defaults[CONF_HOSE]): SelectSelector(
                SelectSelectorConfig(
                    options=HOSE_OPTIONS,
                    translation_key="hose",
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


def _normalize(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_ZIPCODE: str(user_input[CONF_ZIPCODE]).strip(),
        CONF_LITRE: int(user_input[CONF_LITRE]),
        CONF_UNLOADING_POINTS: int(user_input[CONF_UNLOADING_POINTS]),
        CONF_HOSE: user_input[CONF_HOSE],
    }


async def _validate(flow, data: dict[str, Any]) -> str | None:
    if not (len(data[CONF_ZIPCODE]) == 5 and data[CONF_ZIPCODE].isdigit()):
        return "invalid_zipcode"
    try:
        await fetch_offer(
            async_get_clientsession(flow.hass),
            data[CONF_ZIPCODE],
            data[CONF_LITRE],
            data[CONF_UNLOADING_POINTS],
            data[CONF_HOSE],
        )
    except NoPriceError:
        return "no_price"
    except RateLimitedError:
        return "rate_limited"
    except Heizoel24Error:
        return "cannot_connect"
    return None


class Heizoel24ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtung über die Oberfläche."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        defaults = {
            CONF_ZIPCODE: DEFAULT_ZIPCODE,
            CONF_LITRE: DEFAULT_LITRE,
            CONF_UNLOADING_POINTS: DEFAULT_UNLOADING_POINTS,
            CONF_HOSE: DEFAULT_HOSE,
        }
        if user_input is not None:
            data = _normalize(user_input)
            defaults = data
            await self.async_set_unique_id(
                f"{data[CONF_ZIPCODE]}_{data[CONF_LITRE]}_{data[CONF_HOSE]}"
            )
            self._abort_if_unique_id_configured()
            if (error := await _validate(self, data)) is None:
                return self.async_create_entry(
                    title=f"Heizöl {data[CONF_ZIPCODE]} – {data[CONF_LITRE]} L",
                    data=data,
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="user", data_schema=_schema(defaults), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> Heizoel24OptionsFlow:
        return Heizoel24OptionsFlow()


class Heizoel24OptionsFlow(OptionsFlow):
    """Bestellung nachträglich ändern."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            data = _normalize(user_input)
            current = data
            if (error := await _validate(self, data)) is None:
                return self.async_create_entry(data=data)
            errors["base"] = error
        return self.async_show_form(
            step_id="init", data_schema=_schema(current), errors=errors
        )
