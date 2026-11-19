"""One way to turn Trading 212 positions into the holdings table, shared by
the app and the GitHub job (they used to have two copies that could drift).

Two safety features:

1. Price check. Every Yahoo symbol is verified against Trading 212's own
   current price. If they disagree by more than PRICE_TOLERANCE (or Yahoo
   has no quote), alternative symbols are tried; if none match, the row is
   marked "mismatch" and Yahoo is not trusted for it.

2. Trading 212 prices first. `make_live_quote` wraps the Yahoo quote so a
   holding's price comes from Trading 212 whenever the currency units line up
   (GBX = GBp pence, USD = USD...). Yahoo then only supplies the previous
   close for "Today %", and only when its symbol passed the price check.
"""

from __future__ import annotations

import pandas as pd

import yahoo_data as yd

PRICE_TOLERANCE = 0.06   # 6%: covers the ~15 min Yahoo delay on a volatile day


def _units(t212_ccy: str | None, yahoo_ccy: str | None) -> float | None:
    """Multiplier turning a Trading 212 price into Yahoo's units, or None
    when the currencies differ (e.g. a different listing of the stock).
    Yahoo writes pence as 'GBp'; Trading 212 writes them as 'GBX'."""
    a = (t212_ccy or "").upper()
    b = yahoo_ccy or ""
    if not a or not b:
        return 1.0
    b_pence = b == "GBp" or b.upper() == "GBX"
    a_pence = a == "GBX"
    if b_pence:
        return 1.0 if a_pence else (100.0 if a == "GBP" else None)
    if a_pence:
        return 0.01 if b.upper() == "GBP" else None
    return 1.0 if a == b.upper() else None


def price_check(t212_price, t212_ccy, q: dict) -> str:
    """'ok' | 'mismatch' | 'no quote'."""
    y = (q or {}).get("last_price")
    if not y or not t212_price:
        return "no quote"
    k = _units(t212_ccy, q.get("currency"))
    if k is None:
        k = 1.0
    ratio = y / (t212_price * k)
    return "ok" if abs(ratio - 1) <= PRICE_TOLERANCE else "mismatch"


def build_positions(pos: list, lookup: dict, quote) -> pd.DataFrame:
    """Positions -> holdings DataFrame with a verified Yahoo symbol per row.
    Handles both the current nested API schema and the older flat one."""
    rows = []
    for p in pos:
        inst = p.get("instrument") or {}
        t = inst.get("ticker") or p.get("ticker", "")
        meta = lookup.get(t, {})
        name = inst.get("name") or meta.get("name", t)
        ccy = inst.get("currency") or meta.get("currency")
        short = meta.get("short_name")
        cur = p.get("currentPrice")

        ysym = yd.map_ticker(t, ccy, short)
        q = quote(ysym) if ysym else {}
        check = price_check(cur, ccy, q) if ysym else "no quote"
        if check != "ok" and cur:
            for alt in yd.alternative_symbols(t, ccy, short, ysym):
                qa = quote(alt) or {}
                if price_check(cur, ccy, qa) == "ok":
                    ysym, q, check = alt, qa, "ok"
                    break

        last, prev = q.get("last_price"), q.get("previous_close")
        k = _units(ccy, q.get("currency")) or 1.0
        px_for_day = cur * k if cur else last
        day_pct = ((px_for_day - prev) / prev * 100
                   if check == "ok" and px_for_day and prev else None)

        qty = p.get("quantity") or 0
        cur = cur or (last if check == "ok" else None) or 0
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
            "CCY": ccy or q.get("currency"), "Price check": check,
            "Opened": str(p.get("createdAt") or p.get("initialFillDate")
                          or "")[:10] or None,
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("Worth now", ascending=False).reset_index(drop=True)
    return df


def make_live_quote(df_pos: pd.DataFrame, quote):
    """Quote function for plan checks: Trading 212's price for holdings,
    Yahoo for everything else. Same dict shape as yahoo_data.get_quote."""
    held = {}
    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            sym = r["Yahoo"]
            if sym and sym != "unmapped" and r.get("Price now"):
                held[sym] = (float(r["Price now"]), r.get("CCY"),
                             r.get("Price check", "ok"))

    def live(symbol):
        q = dict(quote(symbol) or {}) if symbol else {}
        if symbol in held:
            px, ccy, check = held[symbol]
            k = _units(ccy, q.get("currency"))
            if k is not None or not q:
                q["last_price"] = px * (k or 1.0)
                q["source"] = "Trading 212"
            if check != "ok":
                q["previous_close"] = None   # Yahoo symbol not trusted
            q["check"] = check
        return q
    return live


# Positions worth less than this (in pounds) are ignored by the plan: no rules,
# no proposals, no alerts. They still count towards your limits and totals.
PLAN_MIN_GBP = 100


def planned_symbols(df_pos: pd.DataFrame, min_gbp: float = PLAN_MIN_GBP) -> set:
    """Yahoo symbols you hold at least `min_gbp` of: the ones the plan follows."""
    if df_pos is None or df_pos.empty:
        return set()
    return {r["Yahoo"] for _, r in df_pos.iterrows()
            if r["Yahoo"] and r["Yahoo"] != "unmapped"
            and float(r.get("Worth now") or 0) >= min_gbp}


def plan_for_positions(plan: dict, df_pos: pd.DataFrame) -> dict:
    """Plan without holdings rules for positions under PLAN_MIN_GBP (or sold).
    Unchanged when positions are unknown."""
    if not plan or df_pos is None or df_pos.empty:
        return plan
    keep = planned_symbols(df_pos)
    out = dict(plan)
    out["holdings"] = {s: r for s, r in (plan.get("holdings") or {}).items()
                       if s in keep}
    return out


def opened_dates(df_pos: pd.DataFrame) -> dict:
    """{yahoo symbol: first-bought date} for anchoring trailing stops."""
    if df_pos is None or df_pos.empty or "Opened" not in df_pos:
        return {}
    return {r["Yahoo"]: r["Opened"] for _, r in df_pos.iterrows()
            if r["Yahoo"] and r["Yahoo"] != "unmapped" and r.get("Opened")}


def mismatches(df_pos: pd.DataFrame) -> list[str]:
    if df_pos is None or df_pos.empty or "Price check" not in df_pos:
        return []
    bad = df_pos[df_pos["Price check"] == "mismatch"]
    return [f"{r['Name']} ({r['Yahoo']})" for _, r in bad.iterrows()]
