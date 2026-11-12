"""My Plan tab: your rules, readable without opening trading_plan.json.

View only (editing comes next). Shows the limits with where you stand
today, every holding and watchlist level with its live distance from the
price, how each level is set (fixed or a self-updating rule), when it last
changed and whether that was an approved AI proposal, plus upcoming events
and the AI setting.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os

import streamlit as st

import llm_client
import plan_rules
import plan_store
import portfolio_facts

FIELDS = [("stop", "Stop"), ("add_below", "Add below"), ("trim_above", "Trim above")]
WATCH_FIELDS = [("buy_below", "Buy below"), ("buy_below_2", "Second buy"),
                ("stop", "Stop")]
FUND_HINTS = portfolio_facts.FUND_HINTS

_TH = ("padding:6px 8px;border-bottom:2px solid #00C389;text-align:left;"
       "font-size:11px;color:#5b636e;white-space:nowrap;")
_TD = "padding:7px 8px;border-bottom:1px solid #f0f2f4;vertical-align:top;"
_MUTED = "color:#8a93a0;font-size:11.5px;"


def _esc(v) -> str:
    return html.escape(str(v)) if v not in (None, "") else ""


def _fmt(v) -> str:
    if not isinstance(v, (int, float)):
        return "-"
    return f"{v:,.2f}" if v < 100 else f"{v:,.0f}"


def _last_changes() -> dict:
    """(symbol, field) -> 'dd Mon · approved AI proposal' from the decision log."""
    out = {}
    for r in reversed(plan_store.read_log(500)):  # oldest -> newest
        if r.get("action") in ("approve", "edit") and r.get("field"):
            how = ("approved AI proposal" if r["action"] == "approve"
                   else "AI proposal, you edited")
            when = (r.get("at") or "")[:10]
            try:
                when = dt.date.fromisoformat(when).strftime("%d %b")
            except ValueError:
                pass
            out[(r.get("symbol"), r["field"])] = f"{when} · {how}"
    return out


def _level_cell(entry: dict, field: str, price, kind: str) -> str:
    """Level, its distance from the price, and how it is set."""
    val = entry.get(field)
    if val is None:
        basis = (entry.get("_basis") or {}).get(field)
        return f"<span style='{_MUTED}'>{_esc(basis)}</span>" if basis else \
            "<span style='color:#c8cdd3'>-</span>"
    dist = portfolio_facts.pct(price, val) if price else None
    # colour: red when the price is at/through a stop, green when inside a buy/add zone
    col = "#1E2330"
    if dist is not None:
        if field == "stop" and dist <= 3:
            col = "#B3261E"
        elif field in ("buy_below", "buy_below_2", "add_below") and dist <= 0:
            col = "#0F7B3F"
        elif field == "trim_above" and dist >= 0:
            col = "#0F7B3F"
    dist_txt = (f"<div style='{_MUTED}white-space:nowrap'>price "
                f"{abs(dist):.1f}% {'above' if dist >= 0 else 'below'}</div>"
                if dist is not None else "")
    how = plan_rules._rule_short(((entry.get("_rules") or {}).get(field)))
    how_txt = f"<div style='{_MUTED}'>{_esc(how)}</div>"
    return f"<b style='color:{col}'>{_fmt(val)}</b>{dist_txt}{how_txt}"


def _table(headers, rows) -> str:
    h = ["<div style='overflow-x:auto'><table style='width:100%;"
         "border-collapse:collapse;font-size:13px;'><tr>"]
    h += [f"<th style='{_TH}'>{_esc(x)}</th>" for x in headers]
    h.append("</tr>")
    for r in rows:
        h.append("<tr>" + "".join(f"<td style='{_TD}'>{c}</td>" for c in r) + "</tr>")
    h.append("</table></div>")
    return "".join(h)


def _limits(plan: dict, df_pos, total):
    limits = plan.get("limits") or {}
    single = limits.get("single_stock_max_pct")
    trade = limits.get("max_trade_pct")
    gold = (limits.get("asset_class_max_pct") or {}).get("gold")

    top_name, top_w, gold_w = None, None, None
    if df_pos is not None and not df_pos.empty and total:
        names = df_pos["Name"].str.lower()
        is_gold = names.str.contains("gold")
        is_fund = names.apply(lambda n: any(h in n for h in FUND_HINTS))
        stocks = df_pos[~is_gold & ~is_fund]
        if not stocks.empty:
            i = stocks["Worth now"].idxmax()
            top_name = stocks.loc[i, "Name"]
            top_w = float(stocks.loc[i, "Worth now"]) / total * 100
        gold_w = float(df_pos.loc[is_gold, "Worth now"].sum()) / total * 100

    st.markdown("#### Your limits")
    c1, c2, c3 = st.columns(3)

    def _card(col, title, limit, now, now_label):
        if limit is None:
            col.metric(title, "Not set")
            return
        if now is None:
            col.metric(title, f"{limit:g}%")
            return
        over = now > limit
        col.metric(title, f"{limit:g}%",
                   delta=f"{now_label} {now:.1f}%" + (" · over" if over else ""),
                   delta_color="inverse" if over else "off")

    _card(c1, "Max in one stock", single, top_w,
          f"{top_name.split(' ')[0]}" if top_name else "Largest")
    _card(c2, "Max per trade", trade, None, "")
    _card(c3, "Max in gold", gold, gold_w, "Now")
    if limits.get("_note"):
        st.caption(limits["_note"])


def render(df_pos, total, quote):
    st.markdown("## My Plan")
    local = plan_store.plan_is_local()
    if local:
        raw = plan_store.load_raw()
        when = dt.datetime.fromtimestamp(os.path.getmtime(plan_store.PLAN_PATH))
        st.caption(f"Your rules, from trading_plan.json on this laptop · last "
                   f"saved {when:%a %d %b, %H:%M}. Prices from Yahoo (about 15 "
                   "min delay). Levels are in each stock's own units: pence "
                   "for London, euros for Paris and Frankfurt, dollars for US.")
    else:
        path = os.path.join(os.path.dirname(plan_store.PLAN_PATH),
                            "trading_plan.example.json")
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, json.JSONDecodeError):
            raw = {}
        st.info("Showing the **example plan**. Your own plan lives on your "
                "laptop and is only shown in the app running there.")

    try:
        plan = plan_rules.resolve(raw)
    except Exception:  # noqa: BLE001
        plan = raw
    changes = _last_changes() if local else {}

    _limits(plan, df_pos, total)

    # ---------------- holdings
    names = {}
    weights = {}
    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            names[r["Yahoo"]] = r["Name"]
            if total:
                weights[r["Yahoo"]] = float(r["Worth now"]) / total * 100

    st.markdown("#### Stocks you hold")
    rows = []
    holds = plan.get("holdings") or {}
    for sym, e in holds.items():
        q = quote(sym) or {}
        px = q.get("last_price")
        label, sev = portfolio_facts.holding_status(px, e)
        last = " / ".join(f"{lbl}: {changes[(sym, f)]}" for f, lbl in FIELDS
                          if (sym, f) in changes)
        w = weights.get(sym)
        rows.append([
            f"<b>{_esc(names.get(sym, e.get('name') or sym))}</b>"
            f"<div style='{_MUTED}'>{_esc(sym)}"
            + (f" · {w:.1f}% of ISA" if w is not None else "") + "</div>",
            f"<b>{_esc(e.get('view', '-'))}</b><div style='{_MUTED}'>{_esc(label)}</div>",
            _fmt(px),
            *[_level_cell(e, f, px, "holding") for f, _ in FIELDS],
            _esc(e.get("note")) + (f"<div style='{_MUTED}'>{_esc(last)}</div>"
                                    if last else ""),
        ])
    st.markdown(_table(["Stock", "View", "Price", "Stop", "Add below",
                        "Trim above", "Note · last change"], rows),
                unsafe_allow_html=True)

    unplanned = [names[s] for s in names if s not in holds]
    if unplanned:
        st.caption("No rules yet for: " + ", ".join(unplanned) +
                   ". They are only checked against your limits.")

    # ---------------- watchlist
    st.markdown("#### Watchlist")
    rows = []
    for e in plan.get("watchlist") or []:
        sym = e.get("symbol")
        q = (quote(sym) or {}) if sym else {}
        px = q.get("last_price")
        label, _ = portfolio_facts.watch_status(px, e)
        last = " / ".join(f"{lbl}: {changes[(sym, f)]}" for f, lbl in WATCH_FIELDS
                          if (sym, f) in changes)
        rows.append([
            f"<b>{_esc(e.get('name') or sym)}</b><div style='{_MUTED}'>{_esc(sym)}</div>",
            f"{_fmt(px)}<div style='{_MUTED}'>{_esc(label)}</div>",
            *[_level_cell(e, f, px, "watch") for f, _ in WATCH_FIELDS],
            _esc(e.get("note")) + (f"<div style='{_MUTED}'>{_esc(last)}</div>"
                                    if last else ""),
        ])
    if rows:
        st.markdown(_table(["Stock", "Price · status", "Buy below", "Second buy",
                            "Stop", "Note · last change"], rows),
                    unsafe_allow_html=True)
    else:
        st.caption("No watchlist stocks yet.")

    # ---------------- events
    st.markdown("#### Dates")
    today = dt.date.today()
    upcoming, past = [], []
    for e in plan.get("events") or []:
        try:
            d = dt.date.fromisoformat(e["date"])
        except (KeyError, ValueError):
            continue
        row = [d.strftime("%a %d %b"), _esc(e.get("event")), _esc(e.get("gap_risk"))]
        (upcoming if d >= today else past).append((d, row))
    if upcoming:
        st.markdown(_table(["Date", "Event", "Price-jump risk"],
                           [r for _, r in sorted(upcoming)]), unsafe_allow_html=True)
    else:
        st.warning("No upcoming dates in your plan, so the Today page has no "
                   "results days to warn you about.")
    if past:
        with st.expander(f"Past dates ({len(past)})"):
            st.markdown(_table(["Date", "Event", "Price-jump risk"],
                               [r for _, r in sorted(past, reverse=True)]),
                        unsafe_allow_html=True)

    # ---------------- AI
    s = llm_client.settings_from_plan(raw)
    saved = bool(((raw.get("settings") or {}).get("llm")))
    n_dec = len(raw.get("decided") or [])
    st.markdown("#### AI proposals")
    st.caption(
        f"Model: {llm_client.PROVIDERS[s['provider']]['label']} {s['model']}"
        + ("" if saved else " (default, not yet saved in Settings)")
        + f" · {n_dec} proposal decision{'s' if n_dec != 1 else ''} so far. "
        "Approve, edit or reject in the Proposals tab; change the model "
        "under Proposals → AI settings.")

    with st.expander("How levels can be set"):
        st.markdown(
            "- **Fixed**: a price you choose, e.g. buy below 1,340p.\n"
            "- **Trailing**: a stop a set % below the highest close, which "
            "only moves up, e.g. trailing 8%.\n"
            "- **Volatility**: a stop a multiple of the stock's normal daily "
            "move below its recent high, so jumpy stocks get more room.\n"
            "- **Moving average**: a zone at the 50- or 200-day average, "
            "optionally a few % below it.\n"
            "- **From the high**: a zone a set % below the 52-week high.\n\n"
            "Self-updating levels are recalculated from price history every "
            "time the app or the morning report runs.")
