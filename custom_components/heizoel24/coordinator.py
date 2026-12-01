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
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import (
    Heizoel24Error,
    MarketData,
    OilOffer,
    RateLimitedError,
    fetch_market,
    fetch_offer,
)
from .const import (
    CONF_HOSE,
    CONF_LITRE,
    CONF_UNLOADING_POINTS,
    CONF_ZIPCODE,
    DOMAIN,
    ERROR_BACKOFF_MAX,
    ERROR_BACKOFF_START,
    HISTORY_DAYS,
    MIN_FETCH_INTERVAL,
    RATE_LIMIT_PAUSE,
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

    offer: OilOffer | None
    fetched_at: datetime | None
    stale: bool
    fetch_error: str | None
    total_price: float | None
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
        self.market_history: list[tuple[datetime, float, float | None]] = []
        self.ki_trend: dict[str, Any] = {}
        self._market_warned = False
        self.last_offer: OilOffer | None = None
        self.last_fetch: datetime | None = None
        self.blocked_until: datetime | None = None
        self._fail_count = 0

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
        for ts, brent, eurusd in stored.get("market_history", []):
            parsed = dt_util.parse_datetime(ts)
            if parsed is not None:
                self.market_history.append((parsed, float(brent), eurusd))
        self.ki_trend = stored.get("ki_trend", {})
        if last := stored.get("last_offer"):
            self.last_offer = OilOffer(
                price_100l=float(last["price"]), details=last.get("details", {})
            )
            self.last_fetch = dt_util.parse_datetime(last["fetched_at"])
        if blocked := stored.get("blocked_until"):
            self.blocked_until = dt_util.parse_datetime(blocked)
        self._fail_count = int(stored.get("fail_count", 0))

    def _save(self) -> None:
        self._store.async_delay_save(self._stored_data, 2)

    async def async_flush(self) -> None:
        """Sofort speichern (z. B. beim Entladen)."""
        await self._store.async_save(self._stored_data())

    def _stored_data(self) -> dict[str, Any]:
        return {
            "history": [(ts.isoformat(), p) for ts, p in self.history],
            "market_history": [
                (ts.isoformat(), b, e) for ts, b, e in self.market_history
            ],
            "ki_trend": self.ki_trend,
            "last_offer": (
                {
                    "price": self.last_offer.price_100l,
                    "details": self.last_offer.details,
                    "fetched_at": self.last_fetch.isoformat(),
                }
                if self.last_offer and self.last_fetch
                else None
            ),
            "blocked_until": (
                self.blocked_until.isoformat() if self.blocked_until else None
            ),
            "fail_count": self._fail_count,
            }

    def set_ki_trend(self, direction: str, reason: str) -> None:
        """KI-Einschätzung speichern (vom Dienst aufgerufen)."""
        self.ki_trend = {
            "richtung": direction,
            "begruendung": reason,
            "aktualisiert": dt_util.now().isoformat(),
        }
        self._save()
        self.async_update_listeners()

    @staticmethod
    def _change_since(
        series: list[tuple[datetime, float]], now: datetime, days: int, value: float
    ) -> float | None:
        """Änderung in % gegenüber dem ältesten Wert im Zeitfenster.

        Erst aussagekräftig, wenn mindestens ein Tag Daten vorliegt.
        """
        cutoff = now - timedelta(days=days)
        oldest = next(((ts, v) for ts, v in series if ts >= cutoff and v), None)
        if oldest is None or now - oldest[0] < timedelta(days=1):
            return None
        return round((value / oldest[1] - 1) * 100, 2)

    def _oil_change_7d(self, now: datetime, price: float) -> float | None:
        return self._change_since(self.history, now, 7, price)

    async def _get_offer(
        self, now: datetime
    ) -> tuple[OilOffer | None, bool, str | None]:
        """Preis holen, dabei heizöl24 schonen.

        Rückgabe: (Angebot, veraltet, Fehlermeldung)
        """
        blocked = self.blocked_until is not None and now < self.blocked_until
        recent = self.last_fetch is not None and now - self.last_fetch < MIN_FETCH_INTERVAL

        if self.last_offer is not None and (recent or blocked):
            error = None
            if blocked:
                error = f"Pausiert bis {dt_util.as_local(self.blocked_until):%d.%m. %H:%M}"
            return self.last_offer, blocked, error
        if blocked:
            # Noch kein Preis bekannt: heizöl24 trotzdem nicht anfragen.
            # Marktdaten und KI-Trend laufen unabhängig davon weiter.
            return None, True, (
                f"heizöl24 pausiert bis {dt_util.as_local(self.blocked_until):%d.%m. %H:%M}"
            )

        s = self.settings
        try:
            offer = await fetch_offer(
                self._session,
                s[CONF_ZIPCODE],
                int(s[CONF_LITRE]),
                int(s[CONF_UNLOADING_POINTS]),
                s[CONF_HOSE],
            )
        except RateLimitedError as err:
            pause = max(
                RATE_LIMIT_PAUSE, timedelta(seconds=err.retry_after or 0)
            )
            self.blocked_until = now + pause
            message = str(err)
        except Heizoel24Error as err:
            self._fail_count += 1
            pause = min(
                ERROR_BACKOFF_START * 2 ** (self._fail_count - 1), ERROR_BACKOFF_MAX
            )
            self.blocked_until = now + pause
            message = str(err)
        else:
            self.last_offer = offer
            self.last_fetch = now
            self.blocked_until = None
            self._fail_count = 0
            self.history.append((now, offer.price_100l))
            return offer, False, None

        _LOGGER.warning(
            "%s – nächster Versuch frühestens %s",
            message,
            dt_util.as_local(self.blocked_until).strftime("%d.%m. %H:%M"),
        )
        self._save()
        return self.last_offer, True, message

    async def _async_update_data(self) -> Heizoel24Data:
        s = self.settings
        now = dt_util.utcnow()
        offer, stale, fetch_error = await self._get_offer(now)

        market = await fetch_market(self._session)

        cutoff = now - timedelta(days=HISTORY_DAYS)
        self.history = [(ts, p) for ts, p in self.history if ts >= cutoff]

        if market.brent_usd is not None:
            self.market_history.append((now, market.brent_usd, market.eurusd))
            self._market_warned = False
        elif not self._market_warned:
            _LOGGER.warning(
                "Brent-Kurs konnte von keiner Quelle geladen werden: %s",
                "; ".join(market.errors),
            )
            self._market_warned = True
        self.market_history = [m for m in self.market_history if m[0] >= cutoff]

        # Quellen ohne Kursverlauf (z. B. Stooq): Änderung aus eigener Historie
        if market.brent_change_5d is None and market.brent_usd is not None:
            market.brent_change_5d = self._change_since(
                [(ts, b) for ts, b, _ in self.market_history], now, 5, market.brent_usd
            )
        if market.eurusd_change_5d is None and market.eurusd is not None:
            market.eurusd_change_5d = self._change_since(
                [(ts, e) for ts, _, e in self.market_history if e], now, 5, market.eurusd
            )

        brent_eur = None
        if market.brent_change_5d is not None:
            e = (market.eurusd_change_5d or 0.0) / 100
            brent_eur = round(((1 + market.brent_change_5d / 100) / (1 + e) - 1) * 100, 2)

        self._save()
        oil_change = (
            self._oil_change_7d(now, offer.price_100l) if offer is not None else None
        )
        score, trend = compute_trend(brent_eur, oil_change)

        return Heizoel24Data(
            offer=offer,
            fetched_at=self.last_fetch,
            stale=stale,
            fetch_error=fetch_error,
            total_price=(
                round(offer.price_100l * int(s[CONF_LITRE]) / 100, 2)
                if offer is not None
                else None
            ),
            market=market,
            brent_eur_change_5d=brent_eur,
            oil_change_7d=oil_change,
            score=score,
            trend=trend,
        )
