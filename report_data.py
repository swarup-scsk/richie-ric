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

import holdings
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
                "short_name": i.get("shortName"),
            }
            for i in t212.get_instruments(key, secret, env)
        }
    except Exception:
        return {}


def _enrich(pos: list, lookup: dict) -> pd.DataFrame:
    """Same builder as the app (holdings.py), so the report matches the screen."""
    return holdings.build_positions(pos, lookup, quote)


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
