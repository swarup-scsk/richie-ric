"""Today page - v1.1 layout (behind the sidebar toggle).

Consensus redesign: lead with the single biggest finding, 4 metrics, a
Needs-attention list capped at 3, ONE "Holdings vs plan" table with status
badges (folding the old concentration/drawdown cards together), events, then
collapsed Considerations and an ON-DEMAND Ideas screen. Reuses the shared
engine (portfolio_facts) and v1.0 helpers (today_page) so logic can't drift.
"""

import datetime as dt

import pandas as pd
import streamlit as st

import portfolio_facts
import today_page  # reuse load_plan, _render_considerations, _render_ideas

_BADGE = {
    "error": "#B3261E;background:#fbe9e7",
    "warning": "#9a6a06;background:#fdf1dd",
    "success": "#0F7B3F;background:#eafaf0",
    "info": "#6b7280;background:#eef0f3",
}
_SEV_RANK = {"error": 0, "warning": 1, "success": 2, "info": 3}


def _pct_html(v):
    if v is None or v != v:
        return "-"
    col = "#0F7B3F" if v >= 0 else "#B3261E"
    return f"<span style='color:{col}'>{v:+.1f}%</span>"


def _holdings_table(df_pos, base, hold_rules, quote):
    st.markdown("#### Holdings vs plan")
    th = ("padding:6px;border-bottom:2px solid #00C389;text-align:left;"
          "font-size:11px;color:#5b636e;")
    td = "padding:6px;border-bottom:1px solid #f0f2f4;"
    h = [f"<table style='width:100%;border-collapse:collapse;font-size:13px;'>"
         f"<tr><th style='{th}'>Name</th>"
         f"<th style='{th}text-align:right;'>Weight</th>"
         f"<th style='{th}text-align:right;'>Today</th>"
         f"<th style='{th}text-align:right;'>Gain/Loss</th>"
         f"<th style='{th}'>Status</th></tr>"]
    for _, r in df_pos.head(12).iterrows():
        sym = r["Yahoo"]
        rule = hold_rules.get(sym, {})
        px = (quote(sym).get("last_price") if sym != "unmapped" else None) \
            or r.get("Price now")
        label, sev = portfolio_facts.holding_status(px, rule) if rule \
            else ("No plan", "info")
        wt = (r["Worth now"] / base * 100) if base else None
        wtxt = f"{wt:.1f}%" if (wt is not None and wt == wt) else "-"
        bs = _BADGE.get(sev, _BADGE["info"])
        h.append(
            f"<tr><td style='{td}font-weight:600;'>{r['Name']}</td>"
            f"<td style='{td}text-align:right;'>{wtxt}</td>"
            f"<td style='{td}text-align:right;'>{_pct_html(r['Today'])}</td>"
            f"<td style='{td}text-align:right;'>{_pct_html(r['Gain/Loss %'])}</td>"
            f"<td style='{td}'><span style='font-size:10.5px;font-weight:600;"
            f"border-radius:5px;padding:1px 7px;color:{bs};'>{label}</span>"
            f"</td></tr>")
    h.append("</table>")
    st.markdown("".join(h), unsafe_allow_html=True)
    st.caption("Concentration, drawdown and plan status folded into one table.")


def render(df_pos, total, free, quote, research_link, profile):
    plan, _is_example = today_page.load_plan()
    hold_rules = plan.get("holdings", {})
    watch = plan.get("watchlist", [])
    events = plan.get("events", [])

    facts = portfolio_facts.build_facts(df_pos, plan, total, free, quote, profile)
    cons = portfolio_facts.build_considerations(df_pos, plan, facts, quote)

    base = total or (df_pos["Worth now"].sum()
                     if (df_pos is not None and not df_pos.empty) else 0)
    today = dt.date.today()

    # ---- build alerts (plan + events + facts findings) ----
    alerts = []
    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            rule = hold_rules.get(r["Yahoo"])
            if not rule:
                continue
            px = (quote(r["Yahoo"]).get("last_price")
                  if r["Yahoo"] != "unmapped" else None) or r.get("Price now")
            label, sev = portfolio_facts.holding_status(px, rule)
            if sev in ("error", "warning", "success"):
                alerts.append((sev, f"**{r['Name']}** - {label.lower()}"))
    for w in watch:
        px = quote(w.get("symbol")).get("last_price") if w.get("symbol") else None
        label, sev = portfolio_facts.watch_status(px, w)
        if sev in ("error", "warning", "success"):
            alerts.append((sev, f"**{w.get('name', w.get('symbol'))}** "
                                f"(watchlist) - {label.lower()}"))
    for e in events:
        try:
            d = dt.date.fromisoformat(e["date"])
        except (KeyError, ValueError):
            continue
        if 0 <= (d - today).days <= 2:
            alerts.append(("warning" if e.get("gap_risk") == "High" else "info",
                           f"**{d:%a %d %b}** - {e.get('event', '')}"))
    for f in facts.get("findings", []):
        if f["severity"] in ("high", "medium"):
            alerts.append(("error" if f["severity"] == "high" else "warning",
                           f["headline"]))
    alerts.sort(key=lambda a: _SEV_RANK.get(a[0], 9))
    actionable = [a for a in alerts if a[0] != "info"]

    # ---- status banner ----
    st.markdown("## Today")
    if actionable:
        n = len(actionable)
        st.warning(f"**{n} thing{'s' if n != 1 else ''} to look at today.** "
                   f"Biggest: {actionable[0][1]}.")
    else:
        st.success("All calm - nothing on your plan needs action right now.")

    # ---- metrics ----
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("ISA value", f"£{base:,.0f}" if base else "n/a")
    day = 0.0
    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            w, dd = r["Worth now"], r["Today"]
            if w and dd is not None and dd == dd:
                day += w * dd / (100 + dd)
    c2.metric("Today (est.)", f"£{day:+,.0f}" if day else "£0",
              delta=f"{day / base * 100:+.2f}%" if base and day else None)
    c3.metric("Cash free", f"£{free:,.0f}" if free is not None else "n/a")
    c4.metric("To look at", len(actionable))
    st.caption(f"Updated {dt.datetime.now():%H:%M} · prices lag ~15 min")

    # ---- needs attention (max 3) ----
    st.markdown("#### Needs attention")
    if actionable:
        for sev, text in actionable[:3]:
            getattr(st, sev if sev in ("error", "warning", "success")
                    else "info")(text)
    else:
        st.caption("Nothing needs attention today.")

    # ---- holdings vs plan ----
    if df_pos is not None and not df_pos.empty:
        _holdings_table(df_pos, base, hold_rules, quote)

    # ---- next 21 days ----
    st.markdown("#### Next 21 days")
    erows = []
    for e in events:
        try:
            d = dt.date.fromisoformat(e["date"])
        except (KeyError, ValueError):
            continue
        if 0 <= (d - today).days <= 21:
            erows.append({"Date": d.strftime("%a %d %b"),
                          "Event": e.get("event", ""),
                          "Gap risk": e.get("gap_risk", "")})
    if erows:
        st.dataframe(pd.DataFrame(erows), use_container_width=True,
                     hide_index=True)
    else:
        st.caption("No events in your plan for the next three weeks.")

    # ---- considerations (collapsed) ----
    n = len(cons.get("sell", [])) + len(cons.get("buy", []))
    with st.expander(f"Considerations to evaluate ({n})"):
        today_page._render_considerations(cons)

    # ---- ideas (on-demand) ----
    with st.expander("Ideas to evaluate - screened candidates"):
        if st.button("Run idea screen", key="v11_run_ideas"):
            st.session_state["v11_ideas_on"] = True
        if st.session_state.get("v11_ideas_on"):
            today_page._render_ideas(df_pos, facts.get("data_complete", True))
        else:
            st.caption("Screens ~1,300 companies on demand (first run ~3-5 "
                       "min, then cached for the day). Kept off the main view "
                       "so it never slows your daily check.")

    st.caption("Information, not financial advice. Every trade is your call "
               "in the Trading 212 app.")
