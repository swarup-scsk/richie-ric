"""Today page: one screen to decide whether anything needs action.

Reads a personal trading plan (trading_plan.json, git-ignored) with stops,
buy zones, concentration limits and upcoming events, and compares it with
live positions and prices. Falls back to trading_plan.example.json so the
page still works for other users. Read-only: it only flags; all trades
happen manually in the Trading 212 app.

Price levels in the plan use the Yahoo quote's own units: pence (GBp) for
London listings such as AZN.L or RR.L, euros for AIR.PA, dollars for US.
"""

import datetime as dt
import json
import os

import pandas as pd
import streamlit as st

import portfolio_facts

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN_PATH = os.path.join(HERE, "trading_plan.json")
EXAMPLE_PATH = os.path.join(HERE, "trading_plan.example.json")

NEAR_PCT = 3.0          # "near" a level = within this % of it
EVENT_WINDOW_DAYS = 21  # how far ahead the calendar looks

FUND_HINTS = ("ishares", "vanguard", "invesco", "wisdomtree", "global x",
              "franklin", "xtrackers", "spdr", "amundi", "lyxor", "etf",
              "(acc)", "(dist)", "msci", "ftse", "s&p 500", "all-world",
              "index")

# severity order for sorting alerts
SEV = {"error": 0, "warning": 1, "success": 2, "info": 3}


def load_plan() -> tuple[dict, bool]:
    """Return (plan, is_example)."""
    path, is_example = (PLAN_PATH, False) if os.path.exists(PLAN_PATH) \
        else (EXAMPLE_PATH, True)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), is_example
    except FileNotFoundError:
        return {}, True
    except json.JSONDecodeError as e:
        st.error(f"Your trading plan file has a formatting error "
                 f"(line {e.lineno}, column {e.colno}). Fix it and refresh.")
        return {}, is_example


def _pct(a, b):
    return (a - b) / b * 100 if a is not None and b else None


def _holding_status(price, rule: dict) -> tuple[str, str]:
    """Status of a held position against its plan levels."""
    if price is None:
        return "No price", "info"
    stop = rule.get("stop")
    if stop and price <= stop:
        return "Stop hit: sell per plan", "error"
    if stop and _pct(price, stop) <= NEAR_PCT:
        return "Near stop", "warning"
    trim = rule.get("trim_above")
    if trim and price >= trim:
        return "Trim zone", "success"
    add = rule.get("add_below")
    if add and price <= add:
        return "Add zone", "success"
    if add and _pct(price, add) <= NEAR_PCT:
        return "Near add zone", "info"
    return "On plan", "info"


def _watch_status(price, rule: dict) -> tuple[str, str]:
    """Status of a watchlist stock against its buy plan."""
    if price is None:
        return "No price", "info"
    stop = rule.get("stop")
    if stop and price <= stop:
        return "Below stop: plan void", "error"
    b1, b2 = rule.get("buy_below"), rule.get("buy_below_2")
    if b2 and price <= b2:
        return "Second buy zone", "success"
    if b1 and price <= b1:
        return "Buy zone", "success"
    if b1 and _pct(price, b1) <= NEAR_PCT:
        return "Near buy zone", "warning"
    return "Waiting", "info"


def _alert(kind: str, text: str):
    getattr(st, kind)(text)


def render(df_pos: pd.DataFrame, total, free, quote, research_link,
           profile=None):
    plan, is_example = load_plan()
    limits = plan.get("limits", {})
    hold_rules = plan.get("holdings", {})
    watch = plan.get("watchlist", [])
    events = plan.get("events", [])

    now = dt.datetime.now()
    st.markdown("## Today")
    st.caption(f"Updated {now:%a %d %b, %H:%M}. Prices from Yahoo can lag "
               "about 15 minutes. Flags only: every trade is your call, in "
               "the Trading 212 app.")
    if is_example:
        st.info("Showing the **example plan**. Copy "
                "`trading_plan.example.json` to `trading_plan.json` in the "
                "dashboard folder and edit your own stops, buy zones and "
                "dates.")

    alerts: list[tuple[str, str]] = []

    # ---------- holdings ----------
    hold = df_pos.copy() if not df_pos.empty else pd.DataFrame()
    base = total if total else (hold["Worth now"].sum() if not hold.empty else 0)
    if not hold.empty:
        hold["Weight %"] = hold["Worth now"] / base * 100 if base else None
        hold["Today £"] = [
            w * d / (100 + d) if pd.notna(d) and w else None
            for w, d in zip(hold["Worth now"], hold["Today"])]
        prices, plans, stops, to_stop, status, notes = [], [], [], [], [], []
        for _, r in hold.iterrows():
            sym = r["Yahoo"]
            rule = hold_rules.get(sym, {})
            q = quote(sym) if sym != "unmapped" else {}
            px = q.get("last_price")
            prices.append(px)
            plans.append(rule.get("view", ""))
            stops.append(rule.get("stop"))
            to_stop.append(_pct(px, rule["stop"]) if rule.get("stop") else None)
            label, sev = _holding_status(px, rule) if rule else ("No plan", "info")
            status.append(label)
            notes.append(rule.get("note", ""))
            if rule and sev in ("error", "warning", "success"):
                alerts.append((sev, f"**{r['Name']}**: {label} "
                                    f"(price {px:,.2f}). {rule.get('note', '')}"))
        hold["Quote"] = prices
        hold["Plan"] = plans
        hold["Stop"] = stops
        hold["To stop %"] = to_stop
        hold["Status"] = status
        hold["Note"] = notes

        # concentration
        single_max = limits.get("single_stock_max_pct")
        names = hold["Name"].str.lower()
        is_gold = names.str.contains("gold")
        is_fund = names.apply(lambda n: any(h in n for h in FUND_HINTS))
        if single_max:
            for _, r in hold[~is_gold & ~is_fund].iterrows():
                if r["Weight %"] and r["Weight %"] > single_max:
                    alerts.append(("warning",
                        f"**{r['Name']}** is **{r['Weight %']:.1f}%** of the "
                        f"ISA, above your {single_max}% single-stock limit."))
        gold_max = (limits.get("asset_class_max_pct") or {}).get("gold")
        gold_w = hold.loc[is_gold, "Weight %"].sum()
        if gold_max and gold_w > gold_max:
            alerts.append(("warning",
                f"Gold is **{gold_w:.1f}%** of the ISA, above your "
                f"{gold_max}% limit."))

    # ---------- watchlist ----------
    wrows = []
    for w in watch:
        sym = w.get("symbol")
        q = quote(sym) if sym else {}
        px, prev = q.get("last_price"), q.get("previous_close")
        label, sev = _watch_status(px, w)
        wrows.append({
            "Name": w.get("name", sym), "Symbol": sym, "Price": px,
            "CCY": q.get("currency"), "Today": _pct(px, prev),
            "Buy below": w.get("buy_below"),
            "Gap to buy %": _pct(px, w["buy_below"]) if w.get("buy_below") and px else None,
            "Stop": w.get("stop"), "Status": label, "Note": w.get("note", ""),
        })
        if sev in ("error", "warning", "success"):
            alerts.append((sev, f"**{w.get('name', sym)}** (watchlist): "
                                f"{label} at {px:,.2f}. {w.get('note', '')}"))

    # ---------- events ----------
    today = dt.date.today()
    erows = []
    for e in events:
        try:
            d = dt.date.fromisoformat(e["date"])
        except (KeyError, ValueError):
            continue
        days = (d - today).days
        if 0 <= days <= EVENT_WINDOW_DAYS:
            erows.append({"Date": d.strftime("%a %d %b"), "In": f"{days} d",
                          "Event": e.get("event", ""),
                          "Gap risk": e.get("gap_risk", "")})
            if days <= 2:
                alerts.append(("warning" if e.get("gap_risk") == "High" else "info",
                               f"**{d:%a %d %b}**: {e.get('event', '')}. "
                               "Decide now whether to hold through it."))

    # ---------- headline ----------
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("ISA value", f"£{base:,.0f}" if base else "n/a")
    day_total = hold["Today £"].sum() if not hold.empty else None
    c2.metric("Today (est.)", f"£{day_total:+,.0f}" if day_total is not None else "n/a",
              delta=f"{day_total / base * 100:+.2f}%" if day_total is not None and base else None,
              help="Estimated from each holding's move since yesterday's close.")
    c3.metric("Cash free", f"£{free:,.0f}" if free is not None else "n/a")
    c4.metric("Things to look at", len([a for a in alerts if a[0] != "info"]))

    # ---------- alerts ----------
    st.markdown("#### Needs attention")
    if alerts:
        for kind, text in sorted(alerts, key=lambda a: SEV[a[0]]):
            _alert(kind, text)
    else:
        st.success("Nothing on your plan needs action right now.")

    # ---------- tables ----------
    if not hold.empty:
        st.markdown("#### Holdings against plan")
        cols = ["Name", "Weight %", "Worth now", "Today", "Today £",
                "Gain/Loss %", "Quote", "Plan", "Stop", "To stop %",
                "Status", "Note"]
        st.dataframe(
            hold[cols].style.format({
                "Weight %": "{:.1f}%", "Worth now": "£{:,.0f}",
                "Today": "{:+.2f}%", "Today £": "£{:+,.0f}",
                "Gain/Loss %": "{:+.1f}%", "Quote": "{:,.2f}",
                "Stop": "{:,.2f}", "To stop %": "{:+.1f}%",
            }, na_rep="-"),
            use_container_width=True, hide_index=True)
        st.caption("'Quote', 'Stop' and levels are in each stock's own "
                   "units: pence for London, euros for Paris and Frankfurt, "
                   "dollars for US.")

    if wrows:
        st.markdown("#### Watchlist")
        wdf = pd.DataFrame(wrows)
        wdf["Research"] = wdf["Symbol"].map(research_link)
        st.dataframe(
            wdf[["Name", "Research", "Price", "CCY", "Today", "Buy below",
                 "Gap to buy %", "Stop", "Status", "Note"]].style.format({
                "Price": "{:,.2f}", "Today": "{:+.2f}%",
                "Buy below": "{:,.2f}", "Gap to buy %": "{:+.1f}%",
                "Stop": "{:,.2f}",
            }, na_rep="-"),
            use_container_width=True, hide_index=True,
            column_config={"Research": st.column_config.LinkColumn(
                "Research", display_text="🔬", width="small")})

    st.markdown(f"#### Next {EVENT_WINDOW_DAYS} days")
    if erows:
        st.dataframe(pd.DataFrame(erows), use_container_width=True,
                     hide_index=True)
    else:
        st.caption("No events in your plan for the next three weeks.")

    # ---------- portfolio check (deterministic facts engine) ----------
    if profile is not None:
        st.divider()
        facts = portfolio_facts.build_facts(df_pos, plan, total, free,
                                            quote, profile)
        portfolio_facts.render_facts(facts)
    else:
        st.caption("Information, not financial advice.")
