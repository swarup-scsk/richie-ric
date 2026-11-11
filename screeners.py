"""Large-cap screeners: index universes, price metrics, and two screens.

Universe: S&P 500 (US) + FTSE 100 (GB) + EURO STOXX 50 (EU), scraped from
Wikipedia and mapped to Yahoo symbols. Screens are decision support for
manual research, not predictions.
"""

import io
import re
import time
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

# On some Windows/corporate setups, yfinance's default user-cache location is
# not writable. Keep its tiny cookie/timezone database beside this app instead.
YF_CACHE_DIR = Path(__file__).resolve().parent / ".yfinance-cache"
YF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
yf.cache.set_cache_location(str(YF_CACHE_DIR))

# (url, region, cap tier, symbol cleaner name)
WIKI_SOURCES = {
    "US-L": ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
             "US", "Large", "us"),
    "GB-L": ("https://en.wikipedia.org/wiki/FTSE_100_Index", "GB", "Large", "gb"),
    "EU-L": ("https://en.wikipedia.org/wiki/EURO_STOXX_50", "EU", "Large", "eu"),
    "US-M": ("https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
             "US", "Mid", "us"),
    "GB-M": ("https://en.wikipedia.org/wiki/FTSE_250_Index", "GB", "Mid", "gb"),
}

_HEADERS = {"User-Agent": "Mozilla/5.0 (portfolio dashboard; personal use)"}

# Yahoo becomes unreliable when asked for the whole universe at once. Smaller
# batches are much less likely to be throttled or return an empty response.
PRICE_BATCH_SIZE = 50
PRICE_RETRIES = 2


def _pick_table(tables: list, min_rows: int = 30):
    """Return (df, symbol_col, name_col) for the first plausible table."""
    for df in tables:
        cols = [str(c) for c in df.columns]
        sym = next((c for c in cols if re.search(r"^(symbol|ticker|epic)", c, re.I)), None)
        name = next((c for c in cols if re.search(r"company|name|constituent", c, re.I)), None)
        if sym and len(df) >= min_rows:
            return df, sym, name or sym
    return None, None, None


def _clean_us(sym: str) -> str:
    return sym.strip().replace(".", "-")          # BRK.B -> BRK-B


def _clean_gb(sym: str) -> str:
    s = sym.strip().replace(".", "-").rstrip("-")  # BT.A -> BT-A
    return s + ".L"


def _clean_eu(sym: str) -> str:
    s = sym.strip()
    return s if "." in s else ""                   # keep only Yahoo-style tickers


def get_universe() -> pd.DataFrame:
    """DataFrame: symbol, name, region, cap for all configured indices.

    Large = S&P 500, FTSE 100, EURO STOXX 50.
    Mid   = S&P MidCap 400, FTSE 250.
    """
    cleaners = {"us": _clean_us, "gb": _clean_gb, "eu": _clean_eu}
    rows = []
    errors = []
    for source, (url, region, cap, cleaner) in WIKI_SOURCES.items():
        try:
            html = requests.get(url, headers=_HEADERS, timeout=30).text
            tables = pd.read_html(io.StringIO(html))
            df, sym_col, name_col = _pick_table(tables)
            if df is None:
                errors.append(f"{source}: no constituents table found")
                continue
            for _, r in df.iterrows():
                raw = str(r[sym_col])
                if not raw or raw.lower() == "nan":
                    continue
                sym = cleaners[cleaner](raw)
                if not sym:
                    continue
                rows.append({"symbol": sym,
                             "name": str(r[name_col]) if name_col else sym,
                             "region": region, "cap": cap})
        except Exception as e:
            errors.append(f"{source}: {e}")
    if not rows:
        raise RuntimeError(
            "Couldn't build the list of companies to screen. Most likely "
            "fix: run 'pip install -r requirements.txt' (the lxml package "
            "is needed to read the index lists). Details: "
            + ("; ".join(errors) if errors else "no rows parsed")
        )
    uni = pd.DataFrame(rows).drop_duplicates(subset="symbol")
    uni.attrs["errors"] = errors
    return uni


def _close_prices(data: pd.DataFrame | None) -> pd.DataFrame:
    """Extract closing prices from either of yfinance's table shapes."""
    if data is None or data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        if "Close" not in data.columns.get_level_values(0):
            return pd.DataFrame(index=data.index)
        return data["Close"]
    if "Close" not in data.columns:
        return pd.DataFrame(index=data.index)
    close = data["Close"]
    return close.to_frame() if isinstance(close, pd.Series) else close


def download_prices(symbols: list) -> pd.DataFrame:
    """One year of daily closes, columns = symbols.

    Yahoo Finance is an unofficial source and can reject very large requests.
    Downloading a few dozen symbols at a time, with one retry, is slower on a
    cold cache but makes the daily screener materially more reliable.
    """
    symbols = list(dict.fromkeys(s for s in symbols if s))
    batches = [symbols[i:i + PRICE_BATCH_SIZE]
               for i in range(0, len(symbols), PRICE_BATCH_SIZE)]
    closes = []
    failed_batches = 0

    for batch in batches:
        close = pd.DataFrame()
        for attempt in range(PRICE_RETRIES):
            try:
                data = yf.download(
                    batch, period="1y", interval="1d", auto_adjust=True,
                    progress=False, threads=True, timeout=20,
                )
                close = _close_prices(data).dropna(axis=1, how="all")
                if not close.empty:
                    break
            except Exception:
                # The retry below is deliberate: transient Yahoo failures are
                # common, but the app should not expose a raw stack trace.
                pass
            if attempt < PRICE_RETRIES - 1:
                time.sleep(1)
        if close.empty:
            failed_batches += 1
        else:
            closes.append(close)

    if not closes:
        raise RuntimeError(
            "Yahoo Finance did not return any price data. Check your internet "
            "connection, then try again in a minute. If you are on a work "
            "network, make sure a stale web-proxy setting is not blocking it."
        )

    combined = pd.concat(closes, axis=1)
    combined = combined.loc[:, ~combined.columns.duplicated()].sort_index()
    combined.attrs["requested_symbols"] = len(symbols)
    combined.attrs["loaded_symbols"] = combined.shape[1]
    combined.attrs["failed_batches"] = failed_batches
    return combined


def price_metrics(close: pd.DataFrame) -> pd.DataFrame:
    """Per-symbol: last price, % off 52w high, 5d %, RSI14, % vs 200d MA."""
    if close is None or close.empty:
        raise ValueError(
            "No usable price data was returned by Yahoo Finance. Please try "
            "the screener again shortly."
        )
    close = close.ffill()
    latest = close.iloc[-1]
    off_high = (latest / close.max() - 1) * 100
    ret_5d = (latest / close.iloc[-6] - 1) * 100 if len(close) > 6 else pd.Series(dtype=float)

    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean().iloc[-1]
    loss = (-delta.clip(upper=0)).rolling(14).mean().iloc[-1]
    rs = gain / loss.replace(0, pd.NA)
    rsi = 100 - 100 / (1 + rs)

    ma200 = close.rolling(200, min_periods=100).mean().iloc[-1]
    vs_ma200 = (latest / ma200 - 1) * 100

    empty = pd.Series(index=close.columns, dtype=float)
    ret_1m = (latest / close.iloc[-22] - 1) * 100 if len(close) > 22 else empty
    # classic momentum: 6-month return EXCLUDING the most recent 2 weeks
    # (short-term reversals otherwise pollute the signal)
    ret_6m = ((close.iloc[-11] / close.iloc[-127] - 1) * 100
              if len(close) > 127 else empty)

    return pd.DataFrame({
        "Price": latest, "Off 52w high %": off_high, "5-day %": ret_5d,
        "1-month %": ret_1m, "6-month %": ret_6m,
        "RSI": rsi, "Vs 200d avg %": vs_ma200,
    })


def fetch_fundamentals(symbols: list) -> pd.DataFrame:
    """Slow per-symbol fundamentals for a SHORTLIST only."""
    rows = []
    for s in symbols:
        try:
            info = yf.Ticker(s).info or {}
        except Exception:
            info = {}
        fcf = info.get("freeCashflow")
        mcap = info.get("marketCap")
        roe = info.get("returnOnEquity")
        opm = info.get("operatingMargins")
        growth = info.get("revenueGrowth")
        rows.append({
            "symbol": s,
            "Fwd P/E": info.get("forwardPE"),
            "Trailing P/E": info.get("trailingPE"),
            "EPS (ttm)": info.get("trailingEps"),
            "Analyst target": info.get("targetMeanPrice"),
            "Analysts": info.get("numberOfAnalystOpinions"),
            "Rating": info.get("recommendationKey"),
            "Sector": info.get("sector"),
            "ROE %": roe * 100 if roe is not None else None,
            "Op margin %": opm * 100 if opm is not None else None,
            "Rev growth %": growth * 100 if growth is not None else None,
            "Debt/Equity": info.get("debtToEquity"),
            "FCF yield %": (fcf / mcap * 100) if fcf and mcap else None,
        })
    return pd.DataFrame(rows).set_index("symbol")


def screen_bargains(metrics: pd.DataFrame, universe: pd.DataFrame,
                    shortlist_size: int = 35) -> pd.DataFrame:
    """Screener 1: large caps meaningfully down but fundamentally intact.

    Stage 1 (fast): down >= 15% from 52w high, not in freefall this week
    (5-day > -12%). Stage 2 (slow): fundamentals for the shortlist; keep
    profitable names; score = analyst upside + cheapness + discount depth.
    """
    m = metrics.join(universe.set_index("symbol"), how="inner")
    stage1 = m[(m["Off 52w high %"] <= -15) & (m["5-day %"] > -12)]
    stage1 = stage1.sort_values("Off 52w high %").head(shortlist_size)
    if stage1.empty:
        return stage1

    fund = fetch_fundamentals(list(stage1.index))
    out = stage1.join(fund)

    out = out[out["EPS (ttm)"].fillna(0) > 0]                      # profitable
    out = out[out["Trailing P/E"].fillna(999) < 40]                # not silly-priced
    out["Upside to target %"] = (out["Analyst target"] / out["Price"] - 1) * 100

    # transparent 0-100 score: 50% analyst upside, 25% discount, 25% cheapness
    upside = out["Upside to target %"].clip(0, 60) / 60
    discount = (-out["Off 52w high %"]).clip(0, 50) / 50
    cheap = (40 - out["Trailing P/E"].clip(5, 40)) / 35
    out["Score"] = ((0.5 * upside.fillna(0) + 0.25 * discount
                     + 0.25 * cheap.fillna(0)) * 100).round(0)
    return out.sort_values("Score", ascending=False)


def screen_recent_falls(metrics: pd.DataFrame, universe: pd.DataFrame,
                        top_n: int = 15) -> pd.DataFrame:
    """Screener 2: the sharpest fallers over the past 5 trading days."""
    m = metrics.join(universe.set_index("symbol"), how="inner")
    falls = m.sort_values("5-day %").head(top_n).copy()
    falls["Oversold?"] = falls["RSI"].map(
        lambda r: "Yes (RSI<30)" if pd.notna(r) and r < 30 else "")
    return falls


def screen_momentum(metrics: pd.DataFrame, universe: pd.DataFrame,
                    top_n: int = 15) -> pd.DataFrame:
    """Screener 3: momentum leaders - strongest 6-month performers whose
    long-term trend is intact (above the 200-day average)."""
    m = metrics.join(universe.set_index("symbol"), how="inner")
    cand = m[(m["Vs 200d avg %"] > 0) & m["6-month %"].notna()]
    return cand.sort_values("6-month %", ascending=False).head(top_n)


def screen_dip_uptrend(metrics: pd.DataFrame, universe: pd.DataFrame,
                       top_n: int = 15) -> pd.DataFrame:
    """Screener 4: short, sharp pullbacks WITHIN a healthy long-term
    uptrend - above the 200-day average, positive 6-month return, but
    RSI under 35 right now."""
    m = metrics.join(universe.set_index("symbol"), how="inner")
    cand = m[(m["Vs 200d avg %"] > 0)
             & (m["RSI"] < 35)
             & (m["6-month %"].fillna(0) > 0)]
    return cand.sort_values("RSI").head(top_n)


def screen_compounders(metrics: pd.DataFrame, universe: pd.DataFrame,
                       shortlist_size: int = 45,
                       top_n: int = 15) -> pd.DataFrame:
    """Screener 5: quality compounders - the long-term lens.

    Stage 1 (fast): trend intact (above 200-day average), ranked by
    6-month strength - durable quality tends to be in demand.
    Stage 2 (slow): fundamentals; keep businesses with high return on
    equity, real margins, growing revenue, and manageable debt.
    Score = 40% ROE + 30% margin + 30% growth (each capped, transparent).
    """
    m = metrics.join(universe.set_index("symbol"), how="inner")
    stage1 = m[m["Vs 200d avg %"] > 0].sort_values(
        "6-month %", ascending=False).head(shortlist_size)
    if stage1.empty:
        return stage1

    fund = fetch_fundamentals(list(stage1.index))
    out = stage1.join(fund)

    out = out[(out["ROE %"].fillna(0) > 15)
              & (out["Op margin %"].fillna(0) > 12)
              & (out["Rev growth %"].fillna(-1) > 5)
              & (out["Debt/Equity"].fillna(0) < 150)]

    roe = out["ROE %"].clip(0, 40) / 40
    margin = out["Op margin %"].clip(0, 35) / 35
    growth = out["Rev growth %"].clip(0, 30) / 30
    out["Score"] = ((0.4 * roe + 0.3 * margin + 0.3 * growth) * 100).round(0)
    return out.sort_values("Score", ascending=False).head(top_n)


def screen_deep_value(metrics: pd.DataFrame, universe: pd.DataFrame,
                      shortlist_size: int = 45,
                      top_n: int = 15) -> pd.DataFrame:
    """Screener 6: deep value - profitable businesses priced cheaply.

    Stage 1 (fast): meaningfully below the 52-week high but not in
    freefall this week. Stage 2 (slow): fundamentals; keep profitable
    names that are cheap on forward earnings, generate real free cash
    flow, and aren't drowning in debt.
    Score = 40% earnings cheapness + 40% FCF yield + 20% discount depth.
    """
    m = metrics.join(universe.set_index("symbol"), how="inner")
    stage1 = m[(m["Off 52w high %"] <= -15) & (m["5-day %"] > -10)]
    stage1 = stage1.sort_values("Off 52w high %").head(shortlist_size)
    if stage1.empty:
        return stage1

    fund = fetch_fundamentals(list(stage1.index))
    out = stage1.join(fund)

    out = out[(out["EPS (ttm)"].fillna(0) > 0)
              & (out["Fwd P/E"].fillna(999) < 14)
              & (out["FCF yield %"].fillna(-1) > 0)
              & (out["Debt/Equity"].fillna(0) < 200)]

    cheap = (14 - out["Fwd P/E"].clip(4, 14)) / 10
    fcf = out["FCF yield %"].clip(0, 15) / 15
    discount = (-out["Off 52w high %"]).clip(0, 50) / 50
    out["Score"] = ((0.4 * cheap + 0.4 * fcf + 0.2 * discount) * 100).round(0)
    return out.sort_values("Score", ascending=False).head(top_n)
