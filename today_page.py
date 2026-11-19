"""Shared Today helpers: plan loading, considerations and ideas tables.

The v1.0 Today page that used to live here is retired (v1.2 build). v1.1
(today_v11.py) and v1.2 (today_v12.py) reuse these helpers.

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

import holdings
import plan_rules
import portfolio_facts
import report_ideas


@st.cache_data(ttl=86400, persist="disk", show_spinner=False)
def _daily_ideas(held_key: tuple):
    """Screened idea candidates, cached once a day (keyed on current holdings),
    so the heavy full-universe screen never runs on a 60s auto-refresh."""
    return report_ideas.build_ideas(held=set(held_key), top_n=20)


# one colour per strategy (matches the PDF report) so a tag is a visual cue
_TAG_COLOR = {
    "Bargain": "#0E7C86", "Deep value": "#0F7B3F",
    "Quality compounder": "#3F3FA3", "Momentum": "#C2600A",
    "Dip in uptrend": "#1F6FEB", "Sharp fall": "#B3261E",
}
_SELL_RED, _BUY_GREEN = "#B3261E", "#0F7B3F"
_TH = ("padding:6px;border-bottom:2px solid #00C389;text-align:left;"
       "font-weight:700;")
_TD = "padding:6px;vertical-align:top;"


def _tags_html(tags):
    sep = " <span style='color:#C8CDD3;'>&middot;</span> "
    return sep.join(f"<span style='color:{_TAG_COLOR.get(t, '#333')};"
                    f"font-weight:600;'>{t}</span>" for t in tags)


def _render_considerations(cons: dict):
    st.markdown("#### Considerations to evaluate (your call)")
    st.caption("Matched to the stops, trims and buy zones in your plan. "
               "Observations, not recommendations.")
    sell, buy = cons.get("sell", []), cons.get("buy", [])
    if not sell and not buy:
        st.caption("Nothing flagged against your plan today.")
        return
    rows = [("Trim / exit", _SELL_RED, it) for it in sell] + \
           [("Buy / add", _BUY_GREEN, it) for it in buy]
    h = ["<table style='width:100%;border-collapse:collapse;font-size:13px;'>",
         f"<tr><th style='{_TH}width:13%;'>Action</th>"
         f"<th style='{_TH}width:24%;'>Name</th>"
         f"<th style='{_TH}width:20%;'>Signal</th>"
         f"<th style='{_TH}'>Detail</th></tr>"]
    for i, (label, colour, it) in enumerate(rows):
        bg = "#F6F7F9" if i % 2 else "#FFFFFF"
        h.append(
            f"<tr style='background:{bg};'>"
            f"<td style='{_TD}color:{colour};font-weight:600;'>{label}</td>"
            f"<td style='{_TD}'>{it['subject']}</td>"
            f"<td style='{_TD}'>{it['status']}</td>"
            f"<td style='{_TD}color:#6B7280;'>{it.get('detail', '')}</td></tr>")
    h.append("</table>")
    st.markdown("".join(h), unsafe_allow_html=True)


def _render_ideas(df_pos, data_ok: bool = True):
    st.markdown("#### Ideas to evaluate (screened candidates)")
    st.caption("Top names from six strategy screens across ~1,300 US, UK and "
               "EU companies, each tagged. Refreshes once a day. Candidates "
               "for your own research, not recommendations.")
    if not data_ok:
        st.info("Idea candidates need live market data, which isn't reachable "
                "from here. They populate on the hosted app.")
        return
    held_key = tuple(sorted(
        r["Yahoo"] for _, r in df_pos.iterrows()
        if r["Yahoo"] != "unmapped")) if (df_pos is not None
                                          and not df_pos.empty) else ()
    try:
        with st.spinner("Screening ~1,300 companies (the first run each day "
                        "takes a few minutes)..."):
            ideas = _daily_ideas(held_key)
    except Exception:
        st.info("Idea candidates couldn't be generated right now (market data "
                "unreachable from here). They populate on the hosted app.")
        return
    if not ideas:
        st.info("No idea candidates today.")
        return
    h = ["<table style='width:100%;border-collapse:collapse;font-size:13px;'>",
         f"<tr><th style='{_TH}width:16%;'>Name</th>"
         f"<th style='{_TH}width:8%;text-align:right;'>Price</th>"
         f"<th style='{_TH}width:10%;text-align:right;'>Consensus avg</th>"
         f"<th style='{_TH}width:10%;text-align:right;'>Potential upside</th>"
         f"<th style='{_TH}width:20%;'>Strategy tags</th>"
         f"<th style='{_TH}'>Why</th></tr>"]
    for i, it in enumerate(ideas):
        bg = "#F6F7F9" if i % 2 else "#FFFFFF"
        dot = ("<span style='color:#0F7B3F;'>&#9679;</span> "
               if it.get("held") else "")
        price = (f"{it['price']:,.2f}"
                 if isinstance(it.get("price"), (int, float)) else "-")
        tgt = (f"{it['target']:,.2f}"
               if isinstance(it.get("target"), (int, float)) else "-")
        up = it.get("upside")
        if isinstance(up, (int, float)):
            up_col = _BUY_GREEN if up >= 0 else _SELL_RED
            up_txt = f"<span style='color:{up_col};font-weight:600;'>{up:+.0f}%</span>"
        else:
            up_txt = "-"
        h.append(
            f"<tr style='background:{bg};'>"
            f"<td style='{_TD}font-weight:600;'>{dot}{it['name']}</td>"
            f"<td style='{_TD}text-align:right;'>{price}</td>"
            f"<td style='{_TD}text-align:right;'>{tgt}</td>"
            f"<td style='{_TD}text-align:right;'>{up_txt}</td>"
            f"<td style='{_TD}'>{_tags_html(it.get('tags', []))}</td>"
            f"<td style='{_TD}color:#6B7280;'>{it.get('why', '')}</td></tr>")
    h.append("</table>")
    st.markdown("".join(h), unsafe_allow_html=True)
    st.caption("● already in your portfolio · Consensus avg = mean analyst "
               "target · Potential upside = target vs current price (opinion).")

    used = [t for t in report_ideas.TAG_EXPLAINERS
            if any(t in it["tags"] for it in ideas)]
    with st.expander("What the tags mean"):
        for t in used:
            colour = _TAG_COLOR.get(t, "#333")
            st.markdown(
                f"<b style='color:{colour}'>{t}.</b> "
                f"{report_ideas.TAG_EXPLAINERS[t]}", unsafe_allow_html=True)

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
    """Return (plan, is_example). Rule-based levels (trailing stops, moving-
    average buy zones...) are resolved to today's numbers here, so every
    consumer below works on plain numbers."""
    plan, is_example = _load_plan_file()
    # never raises: a level that can't be calculated is flagged, not dropped
    return plan_rules.resolve(plan), is_example


def _note_with_basis(rule: dict) -> str:
    note = (rule or {}).get("note", "")
    basis = plan_rules.basis_text(rule)
    return f"{note} [{basis}]" if note and basis else (note or basis)


def _load_plan_file() -> tuple[dict, bool]:
    """Return (plan, is_example) exactly as stored (GitHub master or the
    laptop file), or the example plan when yours isn't available here."""
    import plan_store
    if plan_store.plan_is_local():
        try:
            return plan_store.load_raw(), False
        except json.JSONDecodeError as e:
            st.error(f"Your trading plan has a formatting error (line {e.lineno}, "
                     f"column {e.colno}). Fix it and refresh.")
            return {}, False
    path, is_example = EXAMPLE_PATH, True
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), is_example
    except FileNotFoundError:
        return {}, True
    except json.JSONDecodeError as e:
        st.error(f"Your trading plan file has a formatting error "
                 f"(line {e.lineno}, column {e.colno}). Fix it and refresh.")
        return {}, is_example
