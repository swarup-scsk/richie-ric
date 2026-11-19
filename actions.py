"""v1.2 action list: what to protect, what to check, and at most three sized
order tickets. Shared by the Today page and the daily email so they never
disagree. Pure apart from the injected quote/history functions.

Groups (one primary action each):
  protect  red    stop hit, stop not resting in Trading 212, no stop, results
  check    amber  near stop, over the single-stock limit, trim zone, cash band
  ready    blue   want-to-buy or add zone, sized, within every guardrail
"""

from __future__ import annotations

import datetime as dt

import holdings
import portfolio_facts
import risk

NEAR_PCT = portfolio_facts.PLAN_NEAR_PCT


def _ticket(side, order_type, qty, units, limit=None, stop=None, sizing=None,
            rr=None, note=""):
    t = {"side": side, "order_type": order_type, "qty": qty, "units": units,
         "limit": limit, "stop": stop, "rr": rr, "note": note}
    if sizing:
        t.update({k: sizing.get(k) for k in ("risk_gbp", "risk_pct",
                                             "position_gbp", "position_pct",
                                             "capped_by")})
    return t


def _units(ccy: str | None) -> str:
    return {"GBp": "pence", "GBX": "pence", "GBP": "£", "USD": "$",
            "EUR": "€"}.get(ccy or "", ccy or "")


def build(df_pos, total, free, plan: dict, raw_plan: dict, quote,
          orders: list | None, today: dt.date | None = None,
          history=None, hidden: dict | None = None) -> dict:
    """Return {"actions": [...], "metrics": {...}, "health": {...},
    "hidden": n}. `plan` is the resolved plan (numbers), `raw_plan` the stored
    one (for settings and health). `orders` None = orders unreadable."""
    today = today or dt.date.today()
    cfg = risk.settings(raw_plan)
    history = history or (lambda s: None)
    hidden = hidden or {}
    holds = (plan or {}).get("holdings") or {}
    events = (plan or {}).get("events") or []
    acts: list[dict] = []
    risk_rows, weights, names = [], {}, {}

    have = df_pos is not None and not df_pos.empty
    planned = holdings.planned_symbols(df_pos) if have else set()
    coverage = risk.stop_coverage(df_pos, orders) if have else None
    n_positions = len(planned)

    for _, r in (df_pos.iterrows() if have else []):
        sym, name = r["Yahoo"], r["Name"]
        if sym not in planned:
            continue
        q = quote(sym) or {}
        px = q.get("last_price")
        worth = float(r["Worth now"] or 0)
        w = worth / total * 100 if total else 0.0
        weights[sym], names[sym] = w, name
        row = dict(r)
        row["_px"] = px
        fx = risk.gbp_per_unit(row) if px else None
        units = _units(q.get("currency"))
        rule = holds.get(sym) or {}
        stop = rule.get("stop")
        single = risk.is_single_stock(name)
        cov = coverage.get(r["T212 ticker"]) if coverage is not None else None
        shares = float(r["Shares"] or 0)
        risk_rows.append({"worth": worth, "price": px, "stop": stop})
        big = w >= cfg["protect_min_weight_pct"]

        if stop is not None and px and px <= stop:
            acts.append({"key": f"{sym}:stophit", "group": "protect",
                         "symbol": sym, "name": name, "title": "Stop hit",
                         "detail": f"Price {px:,.2f} is below your stop {stop:,.2f}. "
                                   "Your rule says exit.",
                         "ticket": _ticket("SELL", "MARKET", shares, units,
                                           note="Sell all, or trim to the "
                                           "limit if you deliberately hold.")})
        elif stop is not None and cov in ("unprotected", "partly"):
            acts.append({"key": f"{sym}:unprotected", "group": "protect",
                         "symbol": sym, "name": name,
                         "title": "Stop not placed in Trading 212"
                         if cov == "unprotected" else "Stop order covers part only",
                         "detail": f"Your plan stop is {stop:,.2f}, but no stop "
                                   "order is resting, so a fall would not be caught.",
                         "ticket": _ticket("SELL", "STOP", shares, units, stop=stop,
                                           note="Good till cancelled. A gap can "
                                           "fill below the stop.")})
        elif single and big and stop is None and px:
            s, how = risk.suggested_stop(px, history(sym), cfg)
            acts.append({"key": f"{sym}:nostop", "group": "protect",
                         "symbol": sym, "name": name, "title": "No stop",
                         "detail": f"{w:.1f}% of the account with no exit rule. "
                                   f"Suggested stop {s:,.2f} ({how}); add it to "
                                   "your plan too.",
                         "ticket": _ticket("SELL", "STOP", shares, units,
                                           stop=round(s, 2))})

        days = risk.days_to_results(sym, events, today)
        if single and big and days is not None and days <= cfg["blackout_days"]:
            acts.append({"key": f"{sym}:results:{today.isoformat()}",
                         "group": "protect", "symbol": sym, "name": name,
                         "title": f"Results in {days} day{'s' if days != 1 else ''}",
                         "detail": "Results can gap straight past a stop. "
                                   "Tighten the stop or trim before the date.",
                         "ticket": None})

        if stop is not None and px and px > stop and \
                (px - stop) / px * 100 <= NEAR_PCT:
            acts.append({"key": f"{sym}:nearstop", "group": "check",
                         "symbol": sym, "name": name, "title": "Near stop",
                         "detail": f"{(px - stop) / px * 100:.1f}% above your "
                                   f"stop {stop:,.2f}.", "ticket": None})
        if single and w > cfg["single_stock_max_pct"] and px and fx:
            excess = (w - cfg["single_stock_max_pct"]) / 100 * total
            qty = int(excess / (px * fx) * 100 + 0.999) / 100
            acts.append({"key": f"{sym}:overlimit", "group": "check",
                         "symbol": sym, "name": name,
                         "title": f"Above your {cfg['single_stock_max_pct']:g}% limit",
                         "detail": f"{w:.1f}% of the account. Selling about "
                                   f"£{excess:,.0f} brings it back to the limit.",
                         "ticket": _ticket("SELL", "LIMIT", qty, units,
                                           limit=round(px, 2))})
        trim = rule.get("trim_above")
        if trim and px and px >= trim:
            acts.append({"key": f"{sym}:trim", "group": "check", "symbol": sym,
                         "name": name, "title": "Trim zone",
                         "detail": f"Price {px:,.2f} is at or above your trim "
                                   f"level {trim:,.2f}.", "ticket": None})

    # ---- buys: want-to-buy and add zones, sized and gated
    open_risk = risk.open_risk_pct(risk_rows, total)
    blocks = []
    if open_risk is not None and open_risk >= cfg["max_open_risk_pct"]:
        blocks.append(f"open risk {open_risk:.1f}% is at the "
                      f"{cfg['max_open_risk_pct']:g}% cap")
    ready = []
    for e in (plan or {}).get("watchlist") or []:
        sym, lvl = e.get("symbol"), e.get("buy_below")
        if not sym or not lvl or sym in planned:
            continue
        q = quote(sym) or {}
        px = q.get("last_price")
        if not px or px > lvl * (1 + NEAR_PCT / 100):
            continue
        why = list(blocks)
        if n_positions >= cfg["max_positions"]:
            why.append(f"{n_positions} positions vs your maximum of "
                       f"{cfg['max_positions']}; tidy the tail first")
        days = risk.days_to_results(sym, events, today)
        if days is not None and days <= cfg["blackout_days"]:
            why.append(f"results in {days} days")
        entry = min(px, lvl)
        if e.get("stop"):
            stop, how = e["stop"], "your plan stop"
        else:
            stop, how = risk.suggested_stop(entry, history(sym), cfg)
        fx = risk.gbp_per_unit(None, q.get("currency"), quote)
        size = risk.size_position(total, entry, stop, fx, cfg)
        tgt = e.get("target")
        rr = round((tgt - entry) / (entry - stop), 1) if tgt and entry > stop else None
        ready.append({"key": f"{sym}:buy", "group": "ready", "symbol": sym,
                      "name": e.get("name") or sym,
                      "title": "In buy zone" if px <= lvl else "Near buy zone",
                      "detail": f"Price {px:,.2f}, your buy level {lvl:,.2f}. "
                                f"Stop {stop:,.2f} ({how}).",
                      "blocked": "; ".join(why) or size.get("error"),
                      "ticket": None if size.get("error") else _ticket(
                          "BUY", "LIMIT", size["qty"], _units(q.get("currency")),
                          limit=round(entry, 2), stop=round(stop, 2),
                          sizing=size, rr=rr,
                          note="Place the stop order the same day.")})
    ready.sort(key=lambda a: (bool(a["blocked"]), a["name"]))
    acts += ready[:risk.MAX_TICKETS]

    band = risk.cash_band(free or 0.0, total or 0.0, cfg) if total else None
    if band and band["status"] != "in band":
        acts.append({"key": f"cash:{band['status']}", "group": "check",
                     "symbol": None, "name": "Cash",
                     "title": f"Cash {band['status']} your "
                              f"{band['low']:g}-{band['high']:g}% band",
                     "detail": (f"{band['pct']:.0f}% in cash, £{band['gap_gbp']:,.0f} "
                                f"above the band. A steady plan: about "
                                f"£{band['tranche_gbp']:,.0f} a week for "
                                f"{band['weeks']} weeks into your core fund or "
                                "ready tickets. Cash is a valid position; no rush."
                                if band["status"] == "above" else
                                f"{band['pct']:.0f}% in cash, below your band. "
                                "Keep new buys small until it recovers."),
                     "ticket": None})

    shown, n_hidden = [], 0
    for a in acts:
        until = hidden.get(a["key"])
        if until and until >= today.isoformat():
            n_hidden += 1
            continue
        shown.append(a)
    order = {"protect": 0, "check": 1, "ready": 2}
    shown.sort(key=lambda a: order[a["group"]])

    single_rows = [(r["T212 ticker"], float(r["Worth now"] or 0))
                   for _, r in (df_pos.iterrows() if have else [])
                   if r["Yahoo"] in planned and risk.is_single_stock(r["Name"])]
    cov_pct = None
    if coverage is not None and single_rows:
        tot = sum(v for _, v in single_rows)
        prot = sum(v for t, v in single_rows if coverage.get(t) == "protected")
        cov_pct = round(prot / tot * 100, 0) if tot else None
    return {
        "actions": shown,
        "hidden": n_hidden,
        "metrics": {
            "open_risk_pct": open_risk,
            "stop_coverage_pct": cov_pct,
            "orders_readable": coverage is not None,
            "cash": band,
            "positions": n_positions,
            "max_positions": cfg["max_positions"],
            "counts": {g: sum(1 for a in shown if a["group"] == g)
                       for g in ("protect", "check", "ready")},
        },
        "health": risk.plan_health(raw_plan, planned, weights, names, today),
        "settings": cfg,
    }


def ticket_text(t: dict, name: str) -> str:
    """Plain text of a ticket, ready to type into Trading 212."""
    if not t:
        return ""
    u = t.get("units") or ""
    lines = [f"{t['side']} {name}", f"Order type: {t['order_type'].title()}"]
    if t.get("qty") is not None:
        lines.append(f"Quantity: {t['qty']:g}")
    if t.get("limit") is not None:
        lines.append(f"Limit price: {t['limit']:,.2f} {u}".rstrip())
    if t.get("stop") is not None:
        lines.append(f"Stop price: {t['stop']:,.2f} {u}".rstrip())
    if t.get("risk_gbp") is not None:
        lines.append(f"Risk if stopped: £{t['risk_gbp']:,.0f} "
                     f"({t['risk_pct']:.2f}% of account)")
    if t.get("position_gbp") is not None:
        lines.append(f"Position: £{t['position_gbp']:,.0f} "
                     f"({t['position_pct']:.1f}%)"
                     + (f", capped by {t['capped_by']}" if t.get("capped_by") else ""))
    if t.get("rr") is not None:
        lines.append(f"Reward to risk: {t['rr']:g} : 1")
    if t.get("note"):
        lines.append(t["note"])
    return "\n".join(lines)
