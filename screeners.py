"""Large-cap screeners: index universes, price metrics, and two screens.

Universe: S&P 500 (US) + FTSE 100 (GB) + EURO STOXX 50 (EU), scraped from
Wikipedia and mapped to Yahoo symbols. Screens are decision support for
manual research, not predictions.
"""

import io
import re

import pandas as pd
import requests
import yfinance as yf

WIKI_SOURCES = {
    "US": ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", "US"),
    "GB": ("https://en.wikipedia.org/wiki/FTSE_100_Index", "GB"),
    "EU": ("https://en.wikipedia.org/wiki/EURO_STOXX_50", "EU"),
}

_HEADERS = {"User-Agent": "Mozilla/5.0 (portfolio dashboard; personal use)"}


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


def get_universe(regions: tuple = ("US", "GB", "EU")) -> pd.DataFrame:
    """DataFrame: symbol, name, region for the selected index members."""
    cleaners = {"US": _clean_us, "GB": _clean_gb, "EU": _clean_eu}
    rows = []
    errors = []
    for region in regions:
        url, _ = WIKI_SOURCES[region]
        try:
            html = requests.get(url, headers=_HEADERS, timeout=30).text
            tables = pd.read_html(io.StringIO(html))
            df, sym_col, name_col = _pick_table(tables)
            if df is None:
                errors.append(f"{region}: no constituents table found")
                continue
            for _, r in df.iterrows():
                raw = str(r[sym_col])
                if not raw or raw.lower() == "nan":
                    continue
                sym = cleaners[region](raw)
                if not sym:
                    continue
                rows.append({"symbol": sym,
                             "name": str(r[name_col]) if name_col else sym,
                             "region": region})
        except Exception as e:
            errors.append(f"{region}: {e}")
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


def download_prices(symbols: list) -> pd.DataFrame:
    """One year of daily closes, columns = symbols. Failures dropped."""
    data = yf.download(symbols, period="1y", interval="1d",
                       auto_adjust=True, progress=False, threads=True)
    close = data["Close"] if isinstance(data.columns, pd.MultiIndex) else data[["Close"]]
    return close.dropna(axis=1, how="all")


def price_metrics(close: pd.DataFrame) -> pd.DataFrame:
    """Per-symbol: last price, % off 52w high, 5d %, RSI14, % vs 200d MA."""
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
        rows.append({
            "symbol": s,
            "Fwd P/E": info.get("forwardPE"),
            "Trailing P/E": info.get("trailingPE"),
            "EPS (ttm)": info.get("trailingEps"),
            "Analyst target": info.get("targetMeanPrice"),
            "Analysts": info.get("numberOfAnalystOpinions"),
            "Rating": info.get("recommendationKey"),
            "Sector": info.get("sector"),
        })
    return pd.DataFrame(rows).set_index("symbol")


def screen_bargains(metrics: pd.DataFrame, universe: pd.DataFrame,
                    shortlist_size: int = 35) -> pd.DataFrame:
    """Screener 1: large caps meaningfully down but fundamentally intact.

    Stage 1 (fast): down >= 15% from 52w high, not in freefall this week
    (5-day > -12%). Stage 2 (slow): fundamentals for the shortlist; keep
    profitable names; score = analyst upside + cheapness + discount depth.
    """
    m = metrics.join(universe.set_index("symbol"))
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
    m = metrics.join(universe.set_index("symbol"))
    falls = m.sort_values("5-day %").head(top_n).copy()
    falls["Oversold?"] = falls["RSI"].map(
        lambda r: "Yes (RSI<30)" if pd.notna(r) and r < 30 else "")
    return falls


def screen_momentum(metrics: pd.DataFrame, universe: pd.DataFrame,
                    top_n: int = 15) -> pd.DataFrame:
    """Screener 3: momentum leaders - strongest 6-month performers whose
    long-term trend is intact (above the 200-day average)."""
    m = metrics.join(universe.set_index("symbol"))
    cand = m[(m["Vs 200d avg %"] > 0) & m["6-month %"].notna()]
    return cand.sort_values("6-month %", ascending=False).head(top_n)


def screen_dip_uptrend(metrics: pd.DataFrame, universe: pd.DataFrame,
                       top_n: int = 15) -> pd.DataFrame:
    """Screener 4: short, sharp pullbacks WITHIN a healthy long-term
    uptrend - above the 200-day average, positive 6-month return, but
    RSI under 35 right now."""
    m = metrics.join(universe.set_index("symbol"))
    cand = m[(m["Vs 200d avg %"] > 0)
             & (m["RSI"] < 35)
             & (m["6-month %"].fillna(0) > 0)]
    return cand.sort_values("RSI").head(top_n)
