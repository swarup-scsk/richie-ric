"""v1.2 risk engine: settings, position sizing, order tickets, stop-order
coverage, open risk, cash band, results blackout and plan health.

Pure functions (no Streamlit, no network) so the app, the daily job and the
tests share one implementation. Levels are in each stock's Yahoo units
(pence for London, euros, dollars); money is in pounds. The app never trades:
a ticket is text for the owner to type into Trading 212.
"""

from __future__ import annotations

import datetime as dt
import math

import portfolio_facts

# Owner-editable in the plan under "risk". These are the agreed defaults.
DEFAULTS = {
    "risk_per_trade_pct": 0.75,   # loss if a new trade hits its stop
    "max_open_risk_pct": 6.0,     # all positions hitting their stops at once
    "drawdown_review_pct": -6.0,  # amber: review only, no new tickets
    "drawdown_pause_pct": -10.0,  # red: no new buys until the monthly review
    "cash_band_pct": [10.0, 20.0],
    "max_positions": 40,          # positions worth PLAN_MIN_GBP or more
    "max_entries_week": 3,
    "blackout_days": 5,           # no new entries this close to results
    "protect_min_weight_pct": 1.0,  # single stocks this big need a stop
    "default_stop_atr": 2.5,      # suggested stop when the plan has none
    "default_stop_pct": 10.0,     # fallback when no price history
    "benchmark": "VWRL.L",
}
MAX_TICKETS = 3


def settings(plan: dict | None) -> dict:
    """Defaults overlaid with the plan's own "risk" block and limits."""
    out = dict(DEFAULTS)
    out.update({k: v for k, v in ((plan or {}).get("risk") or {}).items()
                if v is not None})
    lim = (plan or {}).get("limits") or {}
    out["max_trade_pct"] = float(lim.get("max_trade_pct") or 5.0)
    out["single_stock_max_pct"] = float(lim.get("single_stock_max_pct") or 10.0)
    return out


# ------------------------------------------------------------- classification

def is_gold(name: str) -> bool:
    """Physical gold only (ETCs), not miners. One definition app-wide."""
    n = (name or "").lower()
    return "gold" in n and "miner" not in n


def is_single_stock(name: str) -> bool:
    return not portfolio_facts._is_fund(name) and not is_gold(name)


# ------------------------------------------------------------- currency

def gbp_per_unit(df_row=None, ccy: str | None = None, quote=None):
    """Pounds per one unit of the level currency.
    Held: derived from Trading 212's own value (exact). Otherwise from FX."""
    if df_row is not None:
        try:
            qty, px, worth = (float(df_row["Shares"]), float(df_row["_px"]),
                              float(df_row["Worth now"]))
            if qty > 0 and px > 0 and worth > 0:
                return worth / (qty * px)
        except (KeyError, TypeError, ValueError):
            pass
    if ccy in ("GBp", "GBX", "GBx"):   # pence: check before upper-casing
        return 0.01
    ccy = (ccy or "").upper()
    if ccy == "GBP":
        return 1.0
    if quote and ccy:
        rate = (quote(f"GBP{ccy}=X") or {}).get("last_price")
        if rate:
            return 1.0 / float(rate)
    return None


# ------------------------------------------------------------- sizing

def size_position(account_gbp: float, entry: float, stop: float, fx: float | None,
                  cfg: dict, already_gbp: float = 0.0) -> dict:
    """Shares to buy so that hitting the stop loses about risk_per_trade_pct of
    the account, capped by max_trade_pct and the single-stock limit.
    Returns {"qty", "risk_gbp", "risk_pct", "position_gbp", "position_pct",
    "capped_by", "error"}."""
    out = {"qty": None, "risk_gbp": None, "risk_pct": None,
           "position_gbp": None, "position_pct": None, "capped_by": None,
           "error": None}
    if not account_gbp or not entry or stop is None or fx is None:
        out["error"] = "missing price, stop or currency"
        return out
    if stop >= entry:
        out["error"] = "stop must be below the entry price"
        return out
    per_share_risk = (entry - stop) * fx
    per_share_cost = entry * fx
    qty = account_gbp * cfg["risk_per_trade_pct"] / 100 / per_share_risk
    caps = {
        "max per trade": account_gbp * cfg["max_trade_pct"] / 100 / per_share_cost,
        "single-stock limit": max(0.0, account_gbp * cfg["single_stock_max_pct"]
                                  / 100 - already_gbp) / per_share_cost,
    }
    for why, cap in caps.items():
        if cap < qty:
            qty, out["capped_by"] = cap, why
    qty = math.floor(qty * 100) / 100  # Trading 212 takes fractional shares
    if qty <= 0:
        out["error"] = f"no room ({out['capped_by'] or 'size'})"
        return out
    out.update({
        "qty": qty,
        "risk_gbp": round(qty * per_share_risk, 2),
        "risk_pct": round(qty * per_share_risk / account_gbp * 100, 2),
        "position_gbp": round(qty * per_share_cost, 2),
        "position_pct": round(qty * per_share_cost / account_gbp * 100, 2),
    })
    return out


def atr(history, days: int = 14):
    """Average true range from a Yahoo history frame, or None."""
    try:
        h, l, c = history["High"], history["Low"], history["Close"]
        prev = c.shift(1)
        tr = (h - l).combine((h - prev).abs(), max).combine((l - prev).abs(), max)
        v = float(tr.tail(days).mean())
        return v if v == v and v > 0 else None
    except Exception:  # noqa: BLE001
        return None


def suggested_stop(price: float, history, cfg: dict) -> tuple[float, str]:
    a = atr(history) if history is not None else None
    if a:
        return price - cfg["default_stop_atr"] * a, f"{cfg['default_stop_atr']:g}x ATR"
    return price * (1 - cfg["default_stop_pct"] / 100), f"{cfg['default_stop_pct']:g}% below"


# ------------------------------------------------------------- orders

def _is_sell(o: dict) -> bool:
    side = str(o.get("side") or "").upper()
    return side == "SELL" or float(o.get("quantity") or 0) < 0


def _ticker(o: dict) -> str:
    return (o.get("instrument") or {}).get("ticker") or o.get("ticker") or ""


def stop_coverage(df_pos, orders: list | None) -> dict:
    """{t212 ticker: "protected" | "partly" | "unprotected"} or None when the
    orders could not be read (key without permission, network)."""
    if orders is None:
        return None
    out = {}
    stops = {}
    for o in orders:
        if _is_sell(o) and "STOP" in str(o.get("type") or "").upper():
            stops[_ticker(o)] = stops.get(_ticker(o), 0.0) + abs(
                float(o.get("quantity") or 0))
    if df_pos is None or df_pos.empty:
        return out
    for _, r in df_pos.iterrows():
        t, held = r["T212 ticker"], float(r["Shares"] or 0)
        covered = stops.get(t, 0.0)
        out[t] = ("protected" if held and covered >= held * 0.95
                  else "partly" if covered > 0 else "unprotected")
    return out


# ------------------------------------------------------------- portfolio metrics

def open_risk_pct(rows: list[dict], account_gbp: float) -> float | None:
    """Sum over positions with a stop of (price - stop)/price x value, as % of
    the account. rows: {"worth", "price", "stop"}."""
    if not account_gbp:
        return None
    risk = 0.0
    for r in rows:
        p, s, w = r.get("price"), r.get("stop"), r.get("worth") or 0
        if p and s is not None and p > 0:
            risk += max(0.0, (p - s) / p) * w
    return round(risk / account_gbp * 100, 2)


def cash_band(cash_gbp: float, account_gbp: float, cfg: dict) -> dict:
    lo, hi = cfg["cash_band_pct"]
    pct_now = cash_gbp / account_gbp * 100 if account_gbp else 0.0
    status = "above" if pct_now > hi else "below" if pct_now < lo else "in band"
    gap = (cash_gbp - account_gbp * hi / 100 if status == "above"
           else account_gbp * lo / 100 - cash_gbp if status == "below" else 0.0)
    tranche = min(gap, account_gbp * cfg["max_trade_pct"] / 100) \
        if status == "above" else 0.0
    weeks = math.ceil(gap / tranche) if tranche else 0
    return {"pct": round(pct_now, 1), "low": lo, "high": hi, "status": status,
            "gap_gbp": round(gap, 0), "tranche_gbp": round(tranche, 0),
            "weeks": weeks}


def days_to_results(symbol: str, events: list, today: dt.date) -> int | None:
    best = None
    for e in events or []:
        if e.get("symbol") != symbol:
            continue
        try:
            d = (dt.date.fromisoformat(str(e.get("date"))[:10]) - today).days
        except ValueError:
            continue
        if d >= 0 and (best is None or d < best):
            best = d
    return best


def plan_health(raw_plan: dict, planned: set, weights: dict, names: dict,
                today: dt.date) -> dict:
    """Score 0-100 plus the issues behind it."""
    issues = []
    holds = (raw_plan or {}).get("holdings") or {}
    for sym in sorted(planned, key=lambda s: -(weights.get(s) or 0)):
        nm = names.get(sym, sym)
        if (weights.get(sym) or 0) >= DEFAULTS["protect_min_weight_pct"] \
                and is_single_stock(nm) and not (holds.get(sym) or {}).get("stop"):
            issues.append(f"{nm}: no stop in the plan")
    for sym, e in holds.items():
        if e.get("view") in ("Trim", "Add") and not (
                e.get("trim_above") or e.get("add_below")):
            issues.append(f"{e.get('name') or sym}: view '{e['view']}' has no level")
    for w in (raw_plan or {}).get("watchlist") or []:
        if not w.get("buy_below"):
            issues.append(f"{w.get('name') or w.get('symbol')}: want-to-buy has no buy level")
    past = [e for e in (raw_plan or {}).get("events") or []
            if str(e.get("date", ""))[:10] < today.isoformat()]
    if past:
        issues.append(f"{len(past)} past event(s) still in the plan")
    reviewed = (raw_plan or {}).get("reviewed")
    if not reviewed or (today - dt.date.fromisoformat(reviewed[:10])).days > 30:
        issues.append("Plan not marked as reviewed in the last 30 days")
    score = max(0, 100 - 8 * len(issues))
    return {"score": score, "issues": issues}
