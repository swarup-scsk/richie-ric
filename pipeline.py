"""Backend steps shared by the daily run and the hourly alert check.

build_report.py is the single entry point (GitHub Actions). It runs:

  full  (07:00 / 13:00 UK):  read portfolio -> reconcile plan -> results
         dates -> recalculate rules -> checks -> AI proposals -> PDF ->
         email -> publish run_summary.json + proposals.json for the app
  alerts (hourly, market hours): read portfolio -> reconcile -> recalculate
         rules -> checks -> email ONLY newly crossed levels

The job never edits your plan. Results dates it finds are published for
the app, which adds them on open (facts, no approval needed). Everything
else reaches you as a proposal or a one-tap flag.
"""

from __future__ import annotations

import copy
import datetime as dt

import plan_rules
import portfolio_facts

EARNINGS_LOOKAHEAD_DAYS = 60


# ---------------------------------------------------------------- reconcile

def reconcile(raw: dict, owned: set | None) -> tuple[dict, dict]:
    """In-memory view of the plan that matches what you actually own.
    Returns (plan for checks, flags). The file itself is not changed."""
    plan = copy.deepcopy(raw or {})
    flags = {"not_owned": [], "bought": []}
    if not owned:
        return plan, flags
    holds = plan.setdefault("holdings", {})
    for sym in list(holds):
        if sym not in owned:
            flags["not_owned"].append(holds[sym].get("name") or sym)
            holds.pop(sym)
    keep = []
    for w in plan.get("watchlist") or []:
        sym = w.get("symbol")
        if sym in owned and sym not in holds:
            holds[sym] = {k: v for k, v in w.items()
                          if k not in ("symbol", "buy_below", "buy_below_2")}
            flags["bought"].append(w.get("name") or sym)
        else:
            keep.append(w)
    plan["watchlist"] = keep
    return plan, flags


# ---------------------------------------------------------------- results dates

def next_earnings(symbol: str) -> dt.date | None:
    """Next results date from Yahoo, or None. Never raises."""
    try:
        import yfinance as yf
        cal = yf.Ticker(symbol).calendar
        dates = []
        if isinstance(cal, dict):
            dates = cal.get("Earnings Date") or []
        elif cal is not None and hasattr(cal, "loc"):  # older yfinance: DataFrame
            try:
                dates = list(cal.loc["Earnings Date"].values)
            except Exception:  # noqa: BLE001
                dates = []
        import pandas as pd
        today = dt.date.today()
        out = []
        for d in dates if isinstance(dates, (list, tuple)) else [dates]:
            try:
                d = pd.Timestamp(d).date()
            except Exception:  # noqa: BLE001
                continue
            if d >= today:
                out.append(d)
        return min(out) if out else None
    except Exception:  # noqa: BLE001
        return None


def find_results_dates(plan: dict, names: dict, weights: dict,
                       min_weight: float = 2.0, lookup=None) -> list[dict]:
    """New results-date events for plan holdings, owned stocks of 2%+ and
    want-to-buy stocks, within the next 60 days, not already in the plan."""
    lookup = lookup or next_earnings
    syms = set((plan.get("holdings") or {}).keys())
    syms |= {s for s, w in weights.items()
             if w >= min_weight and not portfolio_facts._is_fund(names.get(s, ""))}
    syms |= {w.get("symbol") for w in plan.get("watchlist") or [] if w.get("symbol")}
    syms.discard("unmapped")
    have = {(e.get("symbol"), e.get("date")) for e in plan.get("events") or []}
    today = dt.date.today()
    out = []
    for sym in sorted(syms):
        d = lookup(sym)
        if not d or (d - today).days > EARNINGS_LOOKAHEAD_DAYS:
            continue
        if (sym, d.isoformat()) in have:
            continue
        name = names.get(sym) or next(
            (w.get("name") for w in plan.get("watchlist") or []
             if w.get("symbol") == sym), None) or sym
        out.append({"date": d.isoformat(), "event": f"{name} results",
                    "symbol": sym, "gap_risk": "High", "source": "auto"})
    return out


def with_events(plan: dict, events: list[dict]) -> dict:
    new = copy.deepcopy(plan)
    new["events"] = list(new.get("events") or []) + events
    return new


# ---------------------------------------------------------------- crossings

_CROSS = {"Stop hit: sell per plan", "Trim zone", "Buy zone", "Second buy zone",
          "Add zone", "Below stop: plan void"}


def crossed_levels(plan_resolved: dict, quote, names: dict) -> list[dict]:
    """Plan levels the price has actually crossed (not just 'near')."""
    out = []
    for sym, rule in (plan_resolved.get("holdings") or {}).items():
        px = (quote(sym) or {}).get("last_price")
        label, _ = portfolio_facts.holding_status(px, rule)
        if label in _CROSS:
            lvl = rule.get("stop") if "stop" in label.lower() else (
                rule.get("trim_above") if "Trim" in label else rule.get("add_below"))
            out.append({"key": f"{sym}:{label}", "symbol": sym,
                        "name": names.get(sym, rule.get("name") or sym),
                        "label": label, "price": px, "level": lvl,
                        "basis": (rule.get("_basis") or {}).get(
                            "stop" if "stop" in label.lower() else "buy_below", "")})
    for w in plan_resolved.get("watchlist") or []:
        sym = w.get("symbol")
        px = (quote(sym) or {}).get("last_price") if sym else None
        label, _ = portfolio_facts.watch_status(px, w)
        if label in _CROSS:
            lvl = (w.get("buy_below_2") if "Second" in label else
                   w.get("stop") if "stop" in label.lower() else w.get("buy_below"))
            out.append({"key": f"{sym}:{label}", "symbol": sym,
                        "name": w.get("name") or sym, "label": label,
                        "price": px, "level": lvl, "basis": ""})
    return out


def alert_email_body(alerts: list[dict]) -> str:
    lines = ["A level in your plan was crossed:", ""]
    for a in alerts:
        lvl = f"{a['level']:,.2f}" if isinstance(a.get("level"), (int, float)) else "-"
        px = f"{a['price']:,.2f}" if isinstance(a.get("price"), (int, float)) else "-"
        lines.append(f"- {a['name']}: {a['label']} (price {px}, your level {lvl})")
    lines += ["", "Open My Plan in the app to review. Every trade is your own "
              "decision in Trading 212.", "", "Information, not financial advice."]
    return "\n".join(lines)


def resolve(plan: dict) -> dict:
    try:
        return plan_rules.resolve(plan)
    except Exception:  # noqa: BLE001
        return plan
