"""Phase 0.5: self-updating plan levels.

A plan level (stop, buy_below, buy_below_2, add_below, trim_above) can be a
plain number, as before, or a RULE that is recalculated from price history:

    {"type": "fixed",     "price": 1250}
    {"type": "trailing",  "pct": 8, "since": "2026-10-22"}   # stops
    {"type": "atr",       "mult": 2.5, "days": 14, "lookback": 22}  # stops
    {"type": "ma",        "days": 50, "pct": 0}      # buy/add/trim zones
    {"type": "from_high", "pct": -10, "days": 252}   # buy/add zones

`resolve(plan)` returns a copy of the plan where every rule has been turned
into today's number, plus a plain-English `_basis` per level (shown in the
app and the report) and the original rule kept under `_rules`. Everything
downstream (holding_status, watch_status, the Today page, the PDF) keeps
working on plain numbers, so nothing else had to change.

Deterministic, no LLM. If price history is unavailable a rule resolves to
None (that level is simply not checked) and the basis says why.
"""

from __future__ import annotations

import copy
import datetime as dt
import time

LEVEL_FIELDS = ("stop", "buy_below", "buy_below_2", "add_below", "trim_above")
STOP_TYPES = {"fixed", "trailing", "atr"}
ZONE_TYPES = {"fixed", "ma", "from_high"}

_HIST_CACHE: dict = {}
_HIST_TTL = 1800  # seconds


def _history(symbol: str):
    """1y daily OHLC from Yahoo, cached for 30 min per process."""
    hit = _HIST_CACHE.get(symbol)
    if hit and time.time() - hit[0] < _HIST_TTL:
        return hit[1]
    try:
        import yahoo_data as yd
        df = yd.get_history(symbol, "1y")
    except Exception:
        df = None
    _HIST_CACHE[symbol] = (time.time(), df)
    return df


def _fmt(v: float) -> str:
    return f"{v:,.2f}" if v < 100 else f"{v:,.0f}"


def _atr(df, days: int) -> float | None:
    if df is None or len(df) < days + 1:
        return None
    high, low, close = df["High"], df["Low"], df["Close"]
    prev = close.shift(1)
    tr = (high - low).combine((high - prev).abs(), max).combine(
        (low - prev).abs(), max)
    val = tr.tail(days).mean()
    return float(val) if val == val else None


def resolve_level(rule, symbol: str, history=_history):
    """Return (value or None, basis text)."""
    if rule is None:
        return None, ""
    if isinstance(rule, (int, float)):
        return float(rule), "Fixed level"
    if not isinstance(rule, dict):
        return None, "Unrecognised rule"
    kind = rule.get("type", "fixed")
    if kind == "fixed":
        p = rule.get("price")
        return (float(p), "Fixed level") if p else (None, "No price set")

    df = history(symbol)
    if df is None or df.empty:
        return None, "Price history unavailable, level not checked today"
    close = df["Close"]

    if kind == "trailing":
        pct = float(rule.get("pct", 8))
        since = rule.get("since")
        window = close
        if since:
            try:
                d = dt.date.fromisoformat(since)
                idx = close.index
                mask = [ts.date() >= d for ts in idx]
                window = close[mask] if any(mask) else close.tail(1)
            except ValueError:
                pass
        else:
            window = close.tail(int(rule.get("lookback", 126)))
        peak = float(window.max())
        val = peak * (1 - pct / 100)
        since_txt = f" since {since}" if since else ""
        return val, f"Trailing {pct:g}% below the highest close{since_txt} ({_fmt(peak)})"

    if kind == "atr":
        mult = float(rule.get("mult", 2.5))
        days = int(rule.get("days", 14))
        lookback = int(rule.get("lookback", 22))
        atr = _atr(df, days)
        if atr is None:
            return None, "Not enough history for a volatility stop"
        peak = float(close.tail(lookback).max())
        val = peak - mult * atr
        return val, (f"{mult:g}x average daily range ({_fmt(atr)}) below the "
                     f"{lookback}-day high ({_fmt(peak)})")

    if kind == "ma":
        days = int(rule.get("days", 50))
        pct = float(rule.get("pct", 0))
        if len(close) < days:
            return None, f"Less than {days} days of history"
        ma = float(close.tail(days).mean())
        val = ma * (1 + pct / 100)
        adj = f" {pct:+g}%" if pct else ""
        return val, f"{days}-day average ({_fmt(ma)}){adj}"

    if kind == "from_high":
        days = int(rule.get("days", 252))
        pct = float(rule.get("pct", -10))
        hi = float(close.tail(days).max())
        val = hi * (1 + pct / 100)
        return val, f"{pct:+g}% from the {days}-day high ({_fmt(hi)})"

    return None, f"Unknown rule type '{kind}'"


# Last levels calculated by the daily run, used when price history is not
# available here (e.g. the work network blocks Yahoo). Set by the app and the
# job from run_summary.json: {"date": "2026-11-13", "levels": {sym: {field: v}}}
FALLBACK: dict = {}


def set_fallback(doc: dict | None) -> None:
    FALLBACK.clear()
    if doc and doc.get("levels"):
        FALLBACK["levels"] = doc["levels"]
        FALLBACK["date"] = doc.get("date") or (doc.get("run_at") or "")[:10]


def _resolve_entry(entry: dict, symbol: str, history) -> dict:
    """Never raises and never leaves a rule object in a level field: a level
    is a number, or it is absent and listed in _unresolved."""
    out = dict(entry)
    basis, rules, unresolved = {}, {}, []
    for field in LEVEL_FIELDS:
        if field not in entry:
            continue
        raw = entry[field]
        if isinstance(raw, dict):
            rules[field] = raw
        try:
            val, why = resolve_level(raw, symbol, history)
        except Exception as e:  # noqa: BLE001
            val, why = None, f"Could not calculate ({type(e).__name__})"
        if val is None and isinstance(raw, dict):
            fb = ((FALLBACK.get("levels") or {}).get(symbol) or {}).get(field)
            if isinstance(fb, (int, float)):
                val = fb
                why = (f"Last known level from the {FALLBACK.get('date', 'last')} "
                       "daily run (no price history here today)")
        if val is None:
            out.pop(field, None)
            unresolved.append(field)
        else:
            out[field] = round(float(val), 4)
        if why:
            basis[field] = why
    if basis:
        out["_basis"] = basis
    if rules:
        out["_rules"] = rules
    if unresolved:
        out["_unresolved"] = unresolved
    return out


# When each holding was first bought ({yahoo symbol: "YYYY-MM-DD"}), from
# Trading 212. A trailing stop with no "since" counts highs only from then:
# a high reached before you owned the stock must never trigger your stop.
OPENED: dict = {}


def set_opened(dates: dict | None) -> None:
    OPENED.clear()
    OPENED.update({k: v for k, v in (dates or {}).items() if k and v})


def _anchor(entry: dict, symbol: str) -> dict:
    """Entry with trailing rules anchored to the purchase date, if known."""
    opened = OPENED.get(symbol)
    if not opened or not isinstance(entry, dict):
        return entry
    out = dict(entry)
    for field in LEVEL_FIELDS:
        rule = out.get(field)
        if isinstance(rule, dict) and rule.get("type") == "trailing":
            since = rule.get("since")
            if not since or since < opened:
                out[field] = {**rule, "since": opened}
    return out


def resolve(plan: dict, history=None) -> dict:
    """Copy of the plan with every rule turned into today's level. Never raises."""
    if not plan:
        return plan or {}
    history = history or _history
    out = copy.deepcopy(plan)
    out["holdings"] = {
        sym: _resolve_entry(_anchor(rule or {}, sym), sym, history)
        for sym, rule in (plan.get("holdings") or {}).items()
    }
    out["watchlist"] = [
        _resolve_entry(w, w.get("symbol"), history) if w.get("symbol") else w
        for w in (plan.get("watchlist") or [])
    ]
    return out


def levels_snapshot(resolved: dict) -> dict:
    """{sym: {field: value}} for rule-based levels, for run_summary.json."""
    out = {}
    entries = list((resolved.get("holdings") or {}).items()) + [
        (w.get("symbol"), w) for w in resolved.get("watchlist") or [] if w.get("symbol")]
    for sym, e in entries:
        for field in (e.get("_rules") or {}):
            if isinstance(e.get(field), (int, float)):
                out.setdefault(sym, {})[field] = e[field]
    return out


def basis_text(entry: dict) -> str:
    """One line describing how this entry's levels were set."""
    b = (entry or {}).get("_basis") or {}
    names = {"stop": "Stop", "buy_below": "Buy", "buy_below_2": "Buy 2",
             "add_below": "Add", "trim_above": "Trim"}
    parts = []
    for f in LEVEL_FIELDS:
        if f in b and (f in entry or "unavailable" in b[f] or "Less" in b[f]):
            val = entry.get(f)
            v = f" {_fmt(val)}" if val is not None else ""
            parts.append(f"{names[f]}{v}: {b[f]}")
    return " · ".join(parts)


def _rule_short(rule) -> str:
    if not isinstance(rule, dict):
        return "fixed"
    k = rule.get("type", "fixed")
    if k == "trailing":
        return f"trailing {rule.get('pct', 8):g}%"
    if k == "atr":
        return f"{rule.get('mult', 2.5):g}x volatility"
    if k == "ma":
        p = rule.get("pct", 0)
        return f"{rule.get('days', 50)}-day avg" + (f" {p:+g}%" if p else "")
    if k == "from_high":
        return f"{rule.get('pct', -10):+g}% from high"
    return "fixed"


def short_text(entry: dict) -> str:
    """Compact levels line, e.g. 'Stop 1,288 (trailing 8%) · Add 1,333 (50-day avg -2%)'."""
    names = {"stop": "Stop", "buy_below": "Buy", "buy_below_2": "Buy 2",
             "add_below": "Add", "trim_above": "Trim"}
    rules = (entry or {}).get("_rules") or {}
    parts = []
    for f in LEVEL_FIELDS:
        v = (entry or {}).get(f)
        if v is None:
            continue
        how = _rule_short(rules.get(f))
        parts.append(f"{names[f]} {_fmt(v)}" + (f" ({how})" if how != "fixed" else ""))
    return " · ".join(parts)
