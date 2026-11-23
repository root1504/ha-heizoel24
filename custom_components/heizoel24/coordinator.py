"""DataUpdateCoordinator für Heizöl24."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Heizoel24Error, MarketData, OilOffer, fetch_market, fetch_offer
from .const import (
    CONF_HOSE,
    CONF_LITRE,
    CONF_UNLOADING_POINTS,
    CONF_ZIPCODE,
    DOMAIN,
    HISTORY_DAYS,
    TREND_FALLING,
    TREND_RISING,
    TREND_SIDEWAYS,
    TREND_THRESHOLD,
    UPDATE_INTERVAL,
    WEIGHT_MARKET,
    WEIGHT_OIL,
)

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1

type Heizoel24ConfigEntry = ConfigEntry[Heizoel24Coordinator]


@dataclass
class Heizoel24Data:
    """Alle Werte für die Sensoren."""

    offer: OilOffer
    total_price: float
    market: MarketData
    brent_eur_change_5d: float | None
    oil_change_7d: float | None
    score: float
    trend: str


def compute_trend(
    brent_eur_change_5d: float | None, oil_change_7d: float | None
) -> tuple[float, str]:
    """Score und Richtung berechnen."""
    score = round(
        WEIGHT_MARKET * (brent_eur_change_5d or 0.0)
        + WEIGHT_OIL * (oil_change_7d or 0.0),
        2,
    )
    if score > TREND_THRESHOLD:
        return score, TREND_RISING
    if score < -TREND_THRESHOLD:
        return score, TREND_FALLING
    return score, TREND_SIDEWAYS


class Heizoel24Coordinator(DataUpdateCoordinator[Heizoel24Data]):
    """Holt stündlich Preis und Marktdaten."""

    config_entry: Heizoel24ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: Heizoel24ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._session = async_get_clientsession(hass)
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.history: list[tuple[datetime, float]] = []
        self.ki_trend: dict[str, Any] = {}

    @property
    def settings(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_load(self) -> None:
        """Gespeicherte Historie und KI-Einschätzung laden."""
        stored = await self._store.async_load() or {}
        for ts, price in stored.get("history", []):
            parsed = dt_util.parse_datetime(ts)
            if parsed is not None:
                self.history.append((parsed, float(price)))
        self.ki_trend = stored.get("ki_trend", {})

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {
                "history": [(ts.isoformat(), p) for ts, p in self.history],
                "ki_trend": self.ki_trend,
            },
            10,
        )

    def set_ki_trend(self, direction: str, reason: str) -> None:
        """KI-Einschätzung speichern (vom Dienst aufgerufen)."""
        self.ki_trend = {
            "richtung": direction,
            "begruendung": reason,
            "aktualisiert": dt_util.now().isoformat(),
        }
        self._save()
        self.async_update_listeners()

    def _oil_change_7d(self, now: datetime, price: float) -> float | None:
        cutoff = now - timedelta(days=7)
        window = [p for ts, p in self.history if ts >= cutoff]
        oldest = next((ts for ts, _ in self.history if ts >= cutoff), None)
        # Erst aussagekräftig, wenn mindestens ein Tag Daten vorliegt
        if not window or oldest is None or now - oldest < timedelta(days=1):
            return None
        return round((price / window[0] - 1) * 100, 2)

    async def _async_update_data(self) -> Heizoel24Data:
        s = self.settings
        try:
            offer = await fetch_offer(
                self._session,
                s[CONF_ZIPCODE],
                int(s[CONF_LITRE]),
                int(s[CONF_UNLOADING_POINTS]),
                s[CONF_HOSE],
            )
        except Heizoel24Error as err:
            raise UpdateFailed(str(err)) from err

        market = await fetch_market(self._session)

        now = dt_util.utcnow()
        self.history.append((now, offer.price_100l))
        cutoff = now - timedelta(days=HISTORY_DAYS)
        self.history = [(ts, p) for ts, p in self.history if ts >= cutoff]
        self._save()

        brent_eur = None
        if market.brent_change_5d is not None:
            e = (market.eurusd_change_5d or 0.0) / 100
            brent_eur = round(((1 + market.brent_change_5d / 100) / (1 + e) - 1) * 100, 2)

        oil_change = self._oil_change_7d(now, offer.price_100l)
        score, trend = compute_trend(brent_eur, oil_change)

        return Heizoel24Data(
            offer=offer,
            total_price=round(offer.price_100l * int(s[CONF_LITRE]) / 100, 2),
            market=market,
            brent_eur_change_5d=brent_eur,
            oil_change_7d=oil_change,
            score=score,
            trend=trend,
        )
