"""Zugriff auf heizöl24 und Marktdaten (Yahoo Finance)."""

from __future__ import annotations

from dataclasses import dataclass, field
import xml.etree.ElementTree as ET

import aiohttp

from .const import (
    HEIZOEL24_URL,
    HOSE_STANDARD,
    SYMBOL_BRENT,
    SYMBOL_EURUSD,
    USER_AGENT,
    YAHOO_URL,
)

TIMEOUT = aiohttp.ClientTimeout(total=30)
HEADERS = {"User-Agent": USER_AGENT}


class Heizoel24Error(Exception):
    """Allgemeiner Fehler beim Abruf."""


class NoPriceError(Heizoel24Error):
    """Antwort enthielt keinen Preis."""


@dataclass
class OilOffer:
    """Bestpreis-Angebot von heizöl24."""

    price_100l: float
    details: dict[str, str] = field(default_factory=dict)


@dataclass
class MarketData:
    """Marktindikatoren."""

    brent_usd: float | None = None
    brent_change_5d: float | None = None
    eurusd: float | None = None
    eurusd_change_5d: float | None = None


def _to_float(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None


def parse_heizoel24_xml(text: str) -> OilOffer:
    """Preis (EUR je 100 L) aus der heizöl24-XML-Antwort lesen."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as err:
        raise NoPriceError(f"Ungültige Antwort: {err}") from err

    delivery = root.find(".//delivery")
    scope = delivery if delivery is not None else root
    price_el = scope.find(".//price")
    price = _to_float(price_el.text if price_el is not None else None)
    if price is None or price <= 0:
        raise NoPriceError("Kein Preis in der Antwort gefunden")

    details: dict[str, str] = {}
    if delivery is not None:
        for child in delivery:
            if child.tag != "price" and len(child) == 0 and child.text:
                details[child.tag] = child.text.strip()
    return OilOffer(price_100l=price, details=details)


async def fetch_offer(
    session: aiohttp.ClientSession,
    zipcode: str,
    litre: int,
    unloading_points: int,
    hose: str,
) -> OilOffer:
    """Aktuellen Bestpreis abrufen."""
    params = {
        "zipcode": zipcode,
        "litre": str(litre),
        "unloadingpoints": str(unloading_points),
        "oilgrade": "standard",
    }
    if hose and hose != HOSE_STANDARD:
        params["hose"] = hose
    try:
        async with session.get(
            HEIZOEL24_URL, params=params, headers=HEADERS, timeout=TIMEOUT
        ) as resp:
            resp.raise_for_status()
            text = await resp.text()
    except (aiohttp.ClientError, TimeoutError) as err:
        raise Heizoel24Error(f"heizöl24 nicht erreichbar: {err}") from err
    return parse_heizoel24_xml(text)


def _change_5d(closes: list) -> float | None:
    values = [c for c in closes if isinstance(c, (int, float))]
    if len(values) < 6 or not values[-6]:
        return None
    return round((values[-1] / values[-6] - 1) * 100, 2)


async def _fetch_symbol(
    session: aiohttp.ClientSession, symbol: str
) -> tuple[float | None, float | None]:
    async with session.get(
        YAHOO_URL.format(symbol=symbol), headers=HEADERS, timeout=TIMEOUT
    ) as resp:
        resp.raise_for_status()
        data = await resp.json(content_type=None)
    result = data["chart"]["result"][0]
    price = result["meta"].get("regularMarketPrice")
    closes = result["indicators"]["quote"][0].get("close") or []
    return (float(price) if price is not None else None, _change_5d(closes))


async def fetch_market(session: aiohttp.ClientSession) -> MarketData:
    """Brent und EUR/USD abrufen. Fehler führen zu leeren Werten, nicht zum Abbruch."""
    market = MarketData()
    try:
        market.brent_usd, market.brent_change_5d = await _fetch_symbol(
            session, SYMBOL_BRENT
        )
    except (aiohttp.ClientError, TimeoutError, KeyError, IndexError, TypeError, ValueError):
        pass
    try:
        market.eurusd, market.eurusd_change_5d = await _fetch_symbol(
            session, SYMBOL_EURUSD
        )
    except (aiohttp.ClientError, TimeoutError, KeyError, IndexError, TypeError, ValueError):
        pass
    return market
