"""Headless data adapter for the batch report (no Streamlit).

Pulls positions + cash from the read-only T212 client and prices from the
Yahoo layer directly, returning the same df_pos / total / free shape the
Streamlit app and portfolio_facts.build_facts() expect. Deliberately mirrors
app.enrich_positions() so the emailed report matches the on-screen numbers.

Credentials come from environment variables (set as GitHub Actions secrets):
TRADING212_API_KEY, TRADING212_API_SECRET, ENVIRONMENT (demo|live).
"""

import os

import pandas as pd

import t212_client as t212
import yahoo_data as yd

# Simple per-run in-memory caches (no Streamlit here).
_quote_cache: dict = {}
_profile_cache: dict = {}


def quote(symbol: str) -> dict:
    if not symbol or symbol == "unmapped":
        return {}
    if symbol not in _quote_cache:
        _quote_cache[symbol] = yd.get_quote(symbol) or {}
    return _quote_cache[symbol]


def profile(symbol: str) -> dict:
    if not symbol or symbol == "unmapped":
        return {}
    if symbol not in _profile_cache:
        _profile_cache[symbol] = yd.get_profile(symbol) or {}
    return _profile_cache[symbol]


def _credentials():
    key = os.getenv("TRADING212_API_KEY", "").strip()
    secret = os.getenv("TRADING212_API_SECRET", "").strip()
    env = os.getenv("ENVIRONMENT", "live").strip().lower()
    if not key:
        raise RuntimeError("TRADING212_API_KEY is not set in the environment.")
    return key, secret, env


def _instrument_lookup(key, secret, env) -> dict:
    try:
        return {
            i["ticker"]: {
                "name": i.get("name") or i.get("shortName") or i["ticker"],
                "currency": i.get("currencyCode"),
            }
            for i in t212.get_instruments(key, secret, env)
        }
    except Exception:
        return {}


def _enrich(pos: list, lookup: dict) -> pd.DataFrame:
    """Mirror of app.enrich_positions() (dual-schema: nested + flat)."""
    rows = []
    for p in pos:
        inst = p.get("instrument") or {}
        t = inst.get("ticker") or p.get("ticker", "")
        meta = lookup.get(t, {})
        name = inst.get("name") or meta.get("name", t)
        ccy = inst.get("currency") or meta.get("currency")
        ysym = yd.map_ticker(t, ccy)
        q = quote(ysym) if ysym else {}
        last = q.get("last_price")
        prev = q.get("previous_close")
        day_pct = ((last - prev) / prev * 100) if last and prev else None
        qty = p.get("quantity") or 0
        cur = p.get("currentPrice") or last or 0
        avg = p.get("averagePricePaid") or p.get("averagePrice") or 0
        wi = p.get("walletImpact") or {}
        value = wi.get("currentValue")
        if value is None:
            value = qty * cur
        cost = wi.get("totalCost")
        pnl = wi.get("unrealizedProfitLoss", p.get("ppl"))
        pnl_pct = (pnl / cost * 100) if pnl is not None and cost else None
        rows.append({
            "Name": name, "Yahoo": ysym or "unmapped", "T212 ticker": t,
            "Shares": qty, "Avg buy price": avg, "Price now": cur,
            "Today": day_pct, "Worth now": value, "You paid": cost,
            "Gain/Loss": pnl, "Gain/Loss %": pnl_pct,
            "CCY": ccy or q.get("currency"),
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("Worth now", ascending=False).reset_index(drop=True)
    return df


def load_portfolio():
    """Return (df_pos, total, free, cash_raw). Raises on auth/connection error."""
    key, secret, env = _credentials()
    pos = t212.get_positions(key, secret, env)
    cash_raw = t212.get_account_cash(key, secret, env) or {}
    lookup = _instrument_lookup(key, secret, env)
    df_pos = _enrich(pos, lookup)

    free = cash_raw.get("availableToTrade", cash_raw.get("free"))
    reserved = cash_raw.get("reservedForOrders") or 0
    pies_cash = cash_raw.get("inPies") or 0
    port_value = df_pos["Worth now"].sum() if not df_pos.empty else 0
    total = cash_raw.get("total")
    if total is None and free is not None:
        total = free + reserved + pies_cash + (port_value or 0)
    return df_pos, total, free, cash_raw
