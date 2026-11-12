"""Yahoo Finance research layer: ticker mapping + data enrichment.

Trading 212 tickers look like AAPL_US_EQ or VODl_EQ; Yahoo wants AAPL or VOD.L.
Mapping is heuristic + instrument metadata + a manual override table.
"""

import re

import yfinance as yf

# Manual overrides for tickers the heuristics get wrong.
# Key: Trading 212 ticker, value: Yahoo symbol. Add entries as you find gaps.
MANUAL_OVERRIDES: dict[str, str] = {
    # "VUSA_EQ": "VUSA.L",
}

# Currency -> Yahoo exchange suffix for non-US listings
CURRENCY_SUFFIX = {
    "GBX": ".L",
    "GBP": ".L",
    "EUR": "",     # ambiguous (could be .DE, .PA, .AS ...) - handled below
    "CHF": ".SW",
    "CAD": ".TO",
}


def map_ticker(t212_ticker: str, currency: str | None = None) -> str | None:
    """Best-effort map of a Trading 212 ticker to a Yahoo Finance symbol."""
    if t212_ticker in MANUAL_OVERRIDES:
        return MANUAL_OVERRIDES[t212_ticker]

    # US equities: AAPL_US_EQ -> AAPL
    m = re.match(r"^([A-Z0-9.]+)_US_EQ$", t212_ticker)
    if m:
        return m.group(1).replace(".", "-")  # BRK.B -> BRK-B on Yahoo

    # London listings: VODl_EQ (lowercase l suffix) -> VOD.L
    m = re.match(r"^([A-Z0-9]+)l_EQ$", t212_ticker)
    if m:
        return m.group(1) + ".L"

    # Generic: SYMBOL_EQ -> use currency hint
    m = re.match(r"^([A-Za-z0-9]+)_EQ$", t212_ticker)
    if m:
        base = m.group(1)
        # trailing lowercase letters are T212 exchange markers, e.g. 'd' = Deutsche Boerse
        stripped = base.rstrip("abcdefghijklmnopqrstuvwxyz")
        marker = base[len(stripped):]
        if marker == "d":
            return stripped + ".DE"
        if marker == "a":
            return stripped + ".AS"
        if marker == "p":
            return stripped + ".PA"
        if marker == "l":
            return stripped + ".L"
        suffix = CURRENCY_SUFFIX.get((currency or "").upper())
        if suffix is not None:
            return stripped + suffix
        return stripped

    return None


def get_quote(symbol: str) -> dict:
    """Quote for a symbol. Returns {} on failure.

    fast_info gives the latest price, but its `previous_close` is unreliable
    (often the wrong session), which produces bogus day-change percentages.
    So the prior close is taken from the actual daily session history instead.
    """
    try:
        t = yf.Ticker(symbol)
        fi = t.fast_info
        last = getattr(fi, "last_price", None)
        prev = getattr(fi, "previous_close", None)
        try:
            closes = t.history(period="5d", auto_adjust=False)["Close"].dropna()
            if len(closes) >= 2:
                prev = float(closes.iloc[-2])      # true prior session close
                if last is None:
                    last = float(closes.iloc[-1])
        except Exception:
            pass
        return {
            "symbol": symbol,
            "last_price": last,
            "previous_close": prev,
            "day_high": getattr(fi, "day_high", None),
            "day_low": getattr(fi, "day_low", None),
            "year_high": getattr(fi, "year_high", None),
            "year_low": getattr(fi, "year_low", None),
            "currency": getattr(fi, "currency", None),
            "market_cap": getattr(fi, "market_cap", None),
        }
    except Exception:
        return {}


def get_profile(symbol: str) -> dict:
    """Fuller fundamentals via .info (slower). Returns {} on failure."""
    try:
        info = yf.Ticker(symbol).info or {}
        keys = [
            "longName", "sector", "industry", "country", "currency",
            "marketCap", "trailingPE", "forwardPE", "dividendYield",
            "beta", "fiftyTwoWeekHigh", "fiftyTwoWeekLow",
            "targetMeanPrice", "targetHighPrice", "targetLowPrice",
            "recommendationKey", "numberOfAnalystOpinions",
            "longBusinessSummary", "quoteType",
        ]
        return {k: info.get(k) for k in keys}
    except Exception:
        return {}


def get_history(symbol: str, period: str = "1y"):
    """Price history DataFrame, or None on failure."""
    try:
        df = yf.Ticker(symbol).history(period=period, auto_adjust=True)
        return df if df is not None and not df.empty else None
    except Exception:
        return None


def get_news(symbol: str, limit: int = 8) -> list:
    """Recent news items: list of {title, publisher, link, published}."""
    try:
        raw = yf.Ticker(symbol).news or []
    except Exception:
        return []
    out = []
    for item in raw[:limit]:
        content = item.get("content", item)  # yfinance changed schema over versions
        title = content.get("title")
        if not title:
            continue
        link = content.get("canonicalUrl", {}).get("url") if isinstance(
            content.get("canonicalUrl"), dict) else content.get("link")
        out.append({
            "title": title,
            "publisher": (content.get("provider") or {}).get("displayName")
            if isinstance(content.get("provider"), dict) else content.get("publisher"),
            "link": link,
            "published": content.get("pubDate") or content.get("providerPublishTime"),
        })
    return out
