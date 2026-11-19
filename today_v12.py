"""Today page - v1.2 (behind the sidebar layout choice, A/B with v1.1).

One job: in two minutes, protect what you hold and see at most three sized
order tickets. Every card has one next step. Green is used for gains only,
never for buy cues; cash is a valid position.
"""

from __future__ import annotations

import datetime as dt

import streamlit as st

import actions
import holdings
import plan_rules
import plan_store
import today_page

_GROUP = {
    "protect": ("PROTECT", "#B3261E", "#fbe9e7"),
    "check": ("CHECK", "#9a6a06", "#fdf1dd"),
    "ready": ("READY", "#1d4ed8", "#e8efff"),
}
_SNOOZE = {"Tomorrow": 1, "3 days": 3, "1 week": 7}


def _chip(group: str) -> str:
    label, fg, bg = _GROUP[group]
    return (f"<span style='font-size:11px;font-weight:700;letter-spacing:.04em;"
            f"color:{fg};background:{bg};border-radius:5px;padding:2px 8px;'>"
            f"{label}</span>")


def _tile(col, label: str, value: str, sub: str, tone: str = "#111827"):
    col.markdown(
        f"<div style='background:#f6f7f9;border-radius:10px;padding:10px 12px;'>"
        f"<div style='font-size:12px;color:#6b7280'>{label}</div>"
        f"<div style='font-size:20px;font-weight:700;color:{tone}'>{value}</div>"
        f"<div style='font-size:12px;color:#6b7280'>{sub}</div></div>",
        unsafe_allow_html=True)


def _last_report_line(s: dict | None) -> str:
    if not s:
        return "Last report: not available here"
    try:
        when = dt.datetime.fromisoformat(s["run_at"]).strftime("%a %d %b %H:%M")
    except (KeyError, ValueError):
        when = "?"
    sent = "email sent" if s.get("email_sent") else "email NOT sent"
    return f"Last report {when} · {sent}"


def _card(a: dict, research_link):
    with st.container(border=True):
        c1, c2 = st.columns([5, 2])
        name = a["name"]
        link = (f"[{name}]({research_link(a['symbol'])})" if a.get("symbol")
                else name)
        c1.markdown(f"{_chip(a['group'])} &nbsp; **{a['title']}** · {link}",
                    unsafe_allow_html=True)
        c1.caption(a["detail"])
        if a.get("blocked"):
            c1.warning(f"Not now: {a['blocked']}.")
        t = a.get("ticket")
        if t and not a.get("blocked"):
            with st.expander("Order ticket for Trading 212", expanded=a["group"] == "protect"):
                st.code(actions.ticket_text(t, name), language=None)
        key = a["key"].replace(":", "_").replace(".", "_")
        if c2.button("Mark done", key=f"done_{key}", use_container_width=True):
            plan_store.record_action(a["key"], "done", dt.date.today().isoformat(),
                                     name=name)
            st.rerun()
        with c2.popover("Snooze", use_container_width=True):
            days = st.radio("For", list(_SNOOZE), horizontal=True,
                            key=f"sn_d_{key}")
            reason = st.text_input(
                "Why?" + (" (required for protect items)"
                          if a["group"] == "protect" else ""), key=f"sn_r_{key}")
            if st.button("Snooze", key=f"sn_b_{key}"):
                if a["group"] == "protect" and len(reason.strip()) < 4:
                    st.error("Give a short reason: this item protects your money.")
                else:
                    until = dt.date.today() + dt.timedelta(days=_SNOOZE[days])
                    plan_store.record_action(a["key"], "snoozed",
                                             until.isoformat(), reason, name)
                    st.rerun()


def render(df_pos, total, free, quote, research_link, orders=None):
    raw, _is_example = today_page._load_plan_file()
    plan = holdings.plan_for_positions(plan_rules.resolve(raw), df_pos)
    state = plan_store.load_action_state()
    res = actions.build(df_pos, total, free, plan, raw, quote, orders,
                        history=plan_rules._history,
                        hidden=state.get("hidden"))
    m, acts, cfg = res["metrics"], res["actions"], res["settings"]
    c = m["counts"]

    st.markdown("### Today")
    head = " · ".join(f"{n} {lbl}" for n, lbl in
                      ((c["protect"], "to protect"), (c["check"], "to check"),
                       (c["ready"], "ready")) if n) or "Nothing needs you today"
    try:
        summary = plan_store.fetch_latest_run_summary()
    except Exception:  # noqa: BLE001
        summary = None
    st.markdown(f"**{head}**")
    st.caption(_last_report_line(summary)
               + (f" · {res['hidden']} done or snoozed" if res["hidden"] else ""))

    # ---- risk tiles
    t1, t2, t3, t4 = st.columns(4)
    dd = (summary or {}).get("drawdown_pct")
    _tile(t1, "Drawdown from peak",
          f"{dd:+.1f}%" if isinstance(dd, (int, float)) else "-",
          f"review at {cfg['drawdown_review_pct']:g}%" if dd is not None
          else "tracking starts with the daily run",
          "#B3261E" if isinstance(dd, (int, float)) and dd <= cfg["drawdown_review_pct"]
          else "#111827")
    orisk = m["open_risk_pct"]
    _tile(t2, "Open risk", f"{orisk:.1f}%" if orisk is not None else "-",
          f"cap {cfg['max_open_risk_pct']:g}% · positions with a stop",
          "#B3261E" if orisk and orisk >= cfg["max_open_risk_pct"] else "#111827")
    cov = m["stop_coverage_pct"]
    _tile(t3, "Stop orders resting",
          f"{cov:.0f}%" if cov is not None else "unknown",
          "of single-stock value" if m["orders_readable"]
          else "orders not readable with this key")
    band = m["cash"]
    if band:
        _tile(t4, "Cash", f"{band['pct']:.0f}%",
              f"band {band['low']:g}-{band['high']:g}% · {band['status']}")

    # ---- plan health
    hl = res["health"]
    if hl["issues"]:
        with st.expander(f"Plan health {hl['score']}% · {len(hl['issues'])} "
                         "thing(s) to fix in My Plan"):
            for i in hl["issues"]:
                st.markdown(f"- {i}")

    # ---- actions
    if not acts:
        st.success("Nothing to protect, check or buy today. Cash is a valid "
                   "position.")
    for a in acts:
        _card(a, research_link)

    # ---- coming up
    today = dt.date.today()
    ev = []
    for e in plan.get("events") or []:
        try:
            if 0 <= (dt.date.fromisoformat(str(e.get("date"))[:10]) - today).days <= 14:
                ev.append(e)
        except ValueError:
            continue
    if ev:
        st.markdown("#### Coming up")
        for e in sorted(ev, key=lambda e: e["date"]):
            st.markdown(f"- {dt.date.fromisoformat(e['date'][:10]):%a %d %b} · "
                        f"{e.get('event')}"
                        + (f" · gap risk {e['gap_risk']}" if e.get("gap_risk") else ""))

    st.caption(f"{m['positions']} positions of £{holdings.PLAN_MIN_GBP}+ "
               f"(maximum {m['max_positions']}). Ideas live in Explore and the "
               "weekly scan. Information, not financial advice; every trade is "
               "yours in Trading 212.")
