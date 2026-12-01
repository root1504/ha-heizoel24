"""Zugriff auf heizöl24 und Marktdaten (Yahoo Finance)."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
import io
import json
import logging
import xml.etree.ElementTree as ET

import aiohttp

from .const import (
    ECB_URL,
    FRED_URL,
    HEIZOEL24_URL,
    STOOQ_URL,
    HOSE_STANDARD,
    SYMBOL_BRENT,
    SYMBOL_EURUSD,
    USER_AGENT,
    YAHOO_URL,
)

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=30)
FETCH_ERRORS = (
    aiohttp.ClientError,
    TimeoutError,
    KeyError,
    IndexError,
    TypeError,
    ValueError,
    ET.ParseError,
)
HEADERS = {"User-Agent": USER_AGENT}


class Heizoel24Error(Exception):
    """Allgemeiner Fehler beim Abruf."""


class NoPriceError(Heizoel24Error):
    """Antwort enthielt keinen Preis."""


class RateLimitedError(Heizoel24Error):
    """heizöl24 hat mit 429 Too Many Requests geantwortet."""

    def __init__(self, retry_after: int | None) -> None:
        super().__init__("heizöl24 meldet zu viele Anfragen (429)")
        self.retry_after = retry_after


def _retry_after(value: str | None) -> int | None:
    try:
        return max(0, int(value)) if value else None
    except ValueError:
        return None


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
    brent_source: str | None = None
    eurusd_source: str | None = None
    errors: list[str] = field(default_factory=list)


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
            if resp.status == 429:
                raise RateLimitedError(_retry_after(resp.headers.get("Retry-After")))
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


async def _get(session: aiohttp.ClientSession, url: str) -> str:
    async with session.get(
        url, headers={**HEADERS, "Accept": "*/*"}, timeout=TIMEOUT
    ) as resp:
        resp.raise_for_status()
        return await resp.text()


# --- Brent ------------------------------------------------------------------


async def _brent_yahoo(session: aiohttp.ClientSession) -> tuple[float, list[float]]:
    last_err: Exception | None = None
    for host in ("query1", "query2"):
        try:
            data = json.loads(
                await _get(session, YAHOO_URL.format(host=host, symbol=SYMBOL_BRENT))
            )
            result = data["chart"]["result"][0]
            closes = [
                c for c in result["indicators"]["quote"][0].get("close") or []
                if isinstance(c, (int, float))
            ]
            price = result["meta"].get("regularMarketPrice") or (closes[-1] if closes else None)
            if price is None:
                raise ValueError("kein Kurs")
            return float(price), closes
        except FETCH_ERRORS as err:
            last_err = err
    raise Heizoel24Error(f"Yahoo: {last_err!r}")


async def _brent_stooq(session: aiohttp.ClientSession) -> tuple[float, list[float]]:
    text = await _get(session, STOOQ_URL)
    rows = list(csv.DictReader(io.StringIO(text)))
    price = float(rows[0]["Close"])  # "N/D" -> ValueError
    return price, []


async def _brent_fred(session: aiohttp.ClientSession) -> tuple[float, list[float]]:
    text = await _get(session, FRED_URL)
    values = []
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        try:
            values.append(float(row[1]))
        except (IndexError, ValueError):
            continue  # "." = kein Handelstag
    if not values:
        raise ValueError("keine Werte")
    return values[-1], values[-30:]


# --- EUR/USD (Europäische Zentralbank) ----------------------------------------


async def _eurusd_ecb(session: aiohttp.ClientSession) -> tuple[float, list[float]]:
    root = ET.fromstring(await _get(session, ECB_URL))
    rates: list[tuple[str, float]] = []
    for day in root.iter():
        if day.get("time") is None:
            continue
        for cur in day:
            if cur.get("currency") == "USD":
                rates.append((day.get("time"), float(cur.get("rate"))))
    if not rates:
        raise ValueError("kein USD-Kurs")
    rates.sort()
    closes = [r for _, r in rates][-30:]
    return closes[-1], closes


async def _eurusd_yahoo(session: aiohttp.ClientSession) -> tuple[float, list[float]]:
    data = json.loads(await _get(session, YAHOO_URL.format(host="query1", symbol=SYMBOL_EURUSD)))
    result = data["chart"]["result"][0]
    closes = [
        c for c in result["indicators"]["quote"][0].get("close") or []
        if isinstance(c, (int, float))
    ]
    return float(result["meta"]["regularMarketPrice"]), closes


async def _first_working(session, sources) -> tuple[float | None, list[float], str | None, list[str]]:
    errors: list[str] = []
    for name, fn in sources:
        try:
            price, closes = await fn(session)
            return price, closes, name, errors
        except (Heizoel24Error, *FETCH_ERRORS) as err:
            errors.append(f"{name}: {err!r}")
            _LOGGER.debug("Kursquelle %s fehlgeschlagen: %r", name, err)
    return None, [], None, errors


async def fetch_market(session: aiohttp.ClientSession) -> MarketData:
    """Brent und EUR/USD abrufen, mit Ausweichquellen.

    Fehler führen zu leeren Werten, nicht zum Abbruch der Integration.
    """
    market = MarketData()
    (
        market.brent_usd, closes, market.brent_source, errors
    ) = await _first_working(
        session, (("Yahoo", _brent_yahoo), ("Stooq", _brent_stooq), ("FRED", _brent_fred))
    )
    market.brent_change_5d = _change_5d(closes)
    market.errors.extend(errors)

    (
        market.eurusd, closes, market.eurusd_source, errors
    ) = await _first_working(session, (("EZB", _eurusd_ecb), ("Yahoo", _eurusd_yahoo)))
    market.eurusd_change_5d = _change_5d(closes)
    market.errors.extend(errors)
    return market
