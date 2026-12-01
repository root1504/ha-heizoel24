"""Konstanten für die Heizöl24-Integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "heizoel24"

CONF_ZIPCODE = "zipcode"
CONF_LITRE = "litre"
CONF_UNLOADING_POINTS = "unloading_points"
CONF_HOSE = "hose"

# Schlauchlängen laut heizöl24-Preisrechner
HOSE_STANDARD = "standard"  # bis 40 m, Parameter wird nicht gesendet
HOSE_60 = "hose_l"  # 60 m
HOSE_80 = "hose_xl"  # 80 m
HOSE_OPTIONS = [HOSE_STANDARD, HOSE_60, HOSE_80]

DEFAULT_ZIPCODE = "30982"
DEFAULT_LITRE = 1500
DEFAULT_UNLOADING_POINTS = 1
DEFAULT_HOSE = HOSE_60

UPDATE_INTERVAL = timedelta(hours=1)
# heizöl24 nie häufiger abfragen (auch nicht nach Neustarts)
MIN_FETCH_INTERVAL = timedelta(minutes=55)
# Pause nach "429 Too Many Requests", falls kein Retry-After geliefert wird
RATE_LIMIT_PAUSE = timedelta(hours=2)
# Wartezeit nach sonstigen Fehlern: 15 min, 30 min, 1 h, 2 h, max. 4 h
ERROR_BACKOFF_START = timedelta(minutes=15)
ERROR_BACKOFF_MAX = timedelta(hours=4)
HISTORY_DAYS = 35

HEIZOEL24_URL = "https://www.heizoel24.de/DailyPriceXml.ashx"
YAHOO_URL = "https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1mo"
CNBC_QUOTE_URL = (
    "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
    "?symbols=%40LCO.1&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json"
)
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILBRENTEU"
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
SYMBOL_BRENT = "BZ=F"
SYMBOL_EURUSD = "EURUSD=X"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0"
)

# Trend-Berechnung
WEIGHT_MARKET = 0.6
WEIGHT_OIL = 0.4
TREND_THRESHOLD = 1.5

TREND_RISING = "steigend"
TREND_SIDEWAYS = "seitwaerts"
TREND_FALLING = "fallend"
TREND_OPTIONS = [TREND_RISING, TREND_SIDEWAYS, TREND_FALLING]

SERVICE_SET_KI_TREND = "set_ki_trend"
ATTR_DIRECTION = "richtung"
ATTR_REASON = "begruendung"
