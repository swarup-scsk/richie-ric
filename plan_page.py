"""My Plan tab: your rules and the AI's proposed changes to them, in one place.

Layout (top to bottom):
1. Proposals waiting: one-tap Approve / Edit / Reject (proposals_page).
2. Your limits, with where you stand today.
3. Stocks you hold: driven by your LIVE positions, not the file. Rules attach
   to them; a pending proposal shows in place on its row. Positions under
   0.5% are hidden unless you ask. Plan entries for stocks you no longer own
   are flagged with a one-tap Remove.
4. Want to buy: stocks you don't own yet. One you have bought moves to
   holdings automatically (keeping its stop). Entries with no buy level are
   flagged as ideas.
5. Dates, then AI settings and the plan change log.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os

import streamlit as st

import plan_rules
import plan_store
import portfolio_facts
import proposals_page
import proposer
import holdings as holdings_mod

HOLD_FIELDS = [("stop", "Stop"), ("add_below", "Add below"), ("trim_above", "Trim above")]
WANT_FIELDS = [("buy_below", "Buy below"), ("buy_below_2", "Second buy"),
               ("stop", "Stop")]
SMALL_PCT = 0.5

_TH = ("padding:6px 8px;border-bottom:2px solid #00C389;text-align:left;"
       "font-size:11px;color:#5b636e;white-space:nowrap;")
_TD = "padding:7px 8px;border-bottom:1px solid #f0f2f4;vertical-align:top;"
_MUTED = "color:#8a93a0;font-size:11.5px;"
_PROP = ("display:inline-block;margin-top:3px;font-size:11.5px;font-weight:600;"
         "color:#9a6a06;background:#fdf1dd;border-radius:5px;padding:1px 6px;")


def _esc(v) -> str:
    return html.escape(str(v)) if v not in (None, "") else ""


def _fmt(v) -> str:
    if not isinstance(v, (int, float)):
        return "-"
    return f"{v:,.2f}" if v < 100 else f"{v:,.0f}"


def _last_changes() -> dict:
    out = {}
    for r in reversed(plan_store.read_log(500)):  # oldest -> newest
        if r.get("action") in ("approve", "edit") and r.get("field"):
            how = ("approved AI proposal" if r["action"] == "approve"
                   else "AI proposal, you edited")
            try:
                when = dt.date.fromisoformat((r.get("at") or "")[:10]).strftime("%d %b")
            except ValueError:
                when = ""
            out[(r.get("symbol"), r["field"])] = f"{when} · {how}"
    return out


def _level_cell(entry: dict, field: str, price, proposal: dict | None) -> str:
    val = entry.get(field)
    prop = ""
    if proposal:
        _, _, after = proposer.describe_change(proposal)
        prop = f"<div><span style='{_PROP}'>→ {_esc(after)} proposed</span></div>"
    if val is None:
        basis = (entry.get("_basis") or {}).get(field)
        base = (f"<span style='{_MUTED}'>{_esc(basis)}</span>" if basis
                else "<span style='color:#c8cdd3'>-</span>")
        return base + prop
    dist = portfolio_facts.pct(price, val) if price else None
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
    return (f"<b style='color:{col}'>{_fmt(val)}</b>{dist_txt}"
            f"<div style='{_MUTED}'>{_esc(how)}</div>{prop}")


def _table(headers, rows) -> str:
    h = ["<div style='overflow-x:auto'><table style='width:100%;"
         "border-collapse:collapse;font-size:13px;'><tr>"]
    h += [f"<th style='{_TH}'>{_esc(x)}</th>" for x in headers]
    h.append("</tr>")
    for r in rows:
        h.append("<tr>" + "".join(f"<td style='{_TD}'>{c}</td>" for c in r) + "</tr>")
    h.append("</table></div>")
    return "".join(h)


def _limits(plan: dict, df_pos, total, look: dict | None = None):
    limits = plan.get("limits") or {}
    single = limits.get("single_stock_max_pct")
    trade = limits.get("max_trade_pct")
    gold = (limits.get("asset_class_max_pct") or {}).get("gold")
    top_name = top_w = gold_w = None
    if df_pos is not None and not df_pos.empty and total:
        names = df_pos["Name"].str.lower()
        is_gold = names.str.contains("gold") & ~names.str.contains("miner")
        is_fund = names.apply(portfolio_facts._is_fund)
        stocks = df_pos[~is_gold & ~is_fund]
        if not stocks.empty:
            i = stocks["Worth now"].idxmax()
            top_name = stocks.loc[i, "Name"]
            top_sym = stocks.loc[i, "Yahoo"]
            top_w = float(stocks.loc[i, "Worth now"]) / total * 100
            via = ((look or {}).get(top_sym) or {}).get("funds") or 0
            if via >= 0.1:
                top_w += via
                top_name = f"{top_name} (incl. {via:.1f}% via funds)"
        gold_w = float(df_pos.loc[is_gold, "Worth now"].sum()) / total * 100

    st.markdown("#### Your limits")
    c1, c2, c3 = st.columns(3)

    def _card(col, title, limit, now, label):
        if limit is None:
            col.metric(title, "Not set")
        elif now is None:
            col.metric(title, f"{limit:g}%")
        else:
            over = now > limit
            col.metric(title, f"{limit:g}%",
                       delta=f"{label} {now:.1f}%" + (" · over" if over else ""),
                       delta_color="inverse" if over else "off")

    _card(c1, "Max in one stock", single, top_w,
          top_name.split(" (")[0] if top_name else "Largest")
    _card(c2, "Max per trade", trade, None, "")
    _card(c3, "Max in gold", gold, gold_w, "Now")
    if look:
        top = [f"{s} {v['total']:.1f}% ({v['direct']:.1f}% direct + "
               f"{v['funds']:.1f}% via funds)"
               for s, v in list(look.items())[:3] if v.get("funds")]
        if top:
            st.caption("Biggest single-company exposures, counting the top "
                       "holdings of your index funds: " + " · ".join(top))
    if limits.get("_note"):
        st.caption(limits["_note"])


def _remove(sym: str, kind: str, name: str):
    raw = plan_store.load_raw()
    new = plan_store.remove_entry(raw, sym, kind)
    msg = plan_store.save_and_sync(new)
    plan_store._log_edit("remove", sym, name, "", "in plan", "removed",
                         "not owned" if kind == "holding" else "removed idea")
    st.toast(f"Removed {name} from your plan · {msg}")


@st.cache_data(ttl=300, show_spinner=False)
def _run_summary():
    return plan_store.fetch_latest_run_summary()


def _last_run_line(s: dict | None) -> str:
    if not s:
        return ("Daily run: no results yet (it runs weekdays about 7am and 1pm "
                "UK time)." if plan_store.github_ready() else
                "Daily run status needs RICHIE_GITHUB_TOKEN in .env.")
    try:
        when = dt.datetime.fromisoformat(s["run_at"]).strftime("%a %d %b, %H:%M")
    except (KeyError, ValueError):
        when = "?"
    if not s.get("ok"):
        return f"⚠️ Last daily run {when} failed: {s.get('error', 'see GitHub Actions log')}"
    parts = [f"Last daily run {when}", f"{s.get('positions', 0)} positions read",
             f"{s.get('proposals_pending', 0)} proposals"]
    if s.get("new_events"):
        parts.append(f"{len(s['new_events'])} results dates found")
    if s.get("crossed"):
        parts.append(f"{len(s['crossed'])} levels crossed")
    parts.append("email sent ✓" if s.get("email_sent") else "⚠️ email not sent")
    if s.get("proposals_skipped"):
        parts.append(f"AI: {s['proposals_skipped']}")
    return " · ".join(parts)


def _load_plan(local: bool) -> dict:
    if local:
        return plan_store.load_raw()
    path = os.path.join(os.path.dirname(plan_store.PLAN_PATH),
                        "trading_plan.example.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _owner_gate() -> bool:
    """Online app only: unlock your plan with RR_OWNER_PASSCODE."""
    import hmac
    import remote_store
    code = os.getenv("RR_OWNER_PASSCODE")
    if not (remote_store.enabled() and code):
        return False
    with st.form("rr_unlock"):
        st.markdown("**Unlock your plan** to approve proposals from here.")
        entered = st.text_input("Owner passcode", type="password")
        if st.form_submit_button("Unlock", type="primary"):
            if hmac.compare_digest(entered.encode(), code.encode()):
                st.session_state["rr_owner"] = True
                st.rerun()
            st.error("That passcode didn't match.")
    return True


def render(df_pos, total, quote):
    st.markdown("## My Plan")
    local = plan_store.plan_is_local()
    if not local and _owner_gate():
        return
    live = df_pos is not None and not df_pos.empty
    owned = ({s for s in df_pos["Yahoo"] if s and s != "unmapped"} if live else set())
    planned = holdings_mod.planned_symbols(df_pos) if live else set()
    names = {r["Yahoo"]: r["Name"] for _, r in df_pos.iterrows()} if live else {}
    weights = ({r["Yahoo"]: float(r["Worth now"]) / total * 100
                for _, r in df_pos.iterrows()} if live and total else {})

    raw = _load_plan(local)

    # want-to-buy stocks you now own move to holdings, keeping their stop
    if local and live:
        new, moved = plan_store.move_bought_to_holdings(raw, planned)
        if moved:
            msg = plan_store.save_and_sync(new)
            for n in moved:
                plan_store._log_edit("auto-move", "", n, "", "want to buy",
                                     "holding", "you bought it")
            st.success(f"Moved to holdings because you now own "
                       f"{'it' if len(moved) == 1 else 'them'}: "
                       f"{', '.join(moved)} · {msg}")
            raw = new

    # results dates found by the daily run are facts: add them automatically
    summary = _run_summary() if local else None
    if local and summary and summary.get("new_events"):
        new, added = plan_store.apply_new_events(raw, summary["new_events"])
        if added:
            msg = plan_store.save_and_sync(new)
            plan_store._log_edit("auto-dates", "", "", "events", "",
                                 f"{added} results dates", "daily run")
            st.toast(f"Added {added} results date{'s' if added != 1 else ''} "
                     f"from the daily run · {msg}")
            raw = new
    if local:
        st.caption(_last_run_line(summary))
        rev = (raw.get("reviewed") or "")[:10]
        c1, c2 = st.columns([4, 1])
        c1.caption(f"Plan last reviewed: {rev or 'never'} (v1.2 plan health "
                   "asks for a review every 30 days)")
        if c2.button("Mark reviewed", key="plan_reviewed"):
            new = dict(raw)
            new["reviewed"] = dt.date.today().isoformat()
            st.toast(plan_store.save_and_sync(new))
            st.rerun()

    if local:
        src = plan_store.LAST_SOURCE
        where = (f"stored on GitHub (version {raw.get('_rev', 1)}), the one copy "
                 "the app, the online app and the daily run all use"
                 if src == "github" else f"read from {src}")
        st.caption(f"Your rules and the AI's suggested changes, in one place · "
                   f"plan {where}. Levels are in each stock's own units (pence "
                   "for London, euros for Paris and Frankfurt, dollars for US).")
        if src.startswith("laptop (GitHub"):
            st.warning("Couldn't reach the GitHub copy of your plan, so this "
                       "is the laptop backup. Changes are saved locally only.")
        bad = holdings_mod.mismatches(df_pos)
        if bad:
            st.warning("Price check failed for " + ", ".join(bad) + ": the "
                       "Yahoo symbol doesn't match Trading 212's price, so "
                       "Trading 212's price is used and Today % is hidden. "
                       "Add the right symbol to MANUAL_OVERRIDES in yahoo_data.py.")
    else:
        st.info("Showing the **example plan**. Your own plan and proposals "
                "live in the app on your laptop.")

    plan = plan_rules.resolve(raw)  # never raises; unresolved levels flagged

    # ---------------- 1. proposals
    items = proposals_page.pending_items(df_pos) if local else []
    if local:
        with st.container(border=True):
            proposals_page.render_inbox(df_pos, total, quote, items)
    pending = {(p["symbol"], p["field"]): p for p in items}
    changes = _last_changes() if local else {}

    # ---------------- 2. limits
    _limits(plan, df_pos, total, (summary or {}).get("lookthrough") if local else None)

    # ---------------- 3. holdings (live positions)
    holds = plan.get("holdings") or {}
    st.markdown("#### Stocks you hold")
    show_small = st.toggle(f"Show positions under {SMALL_PCT:g}%",
                           key="plan_show_small", value=False)
    syms = sorted(owned, key=lambda s: -(weights.get(s) or 0)) if live else list(holds)
    rows, hidden = [], 0
    for sym in syms:
        e = (holds.get(sym) or {}) if (not live or sym in planned) else {}
        w = weights.get(sym)
        has_rule = bool(e) or any(k[0] == sym for k in pending)
        if live and not has_rule and not show_small and (w or 0) < SMALL_PCT:
            hidden += 1
            continue
        px = (quote(sym) or {}).get("last_price") if sym != "unmapped" else None
        if e:
            label, _ = portfolio_facts.holding_status(px, e)
            view = (f"<b>{_esc(e.get('view', '-'))}</b>"
                    f"<div style='{_MUTED}'>{_esc(label)}</div>")
        elif portfolio_facts._is_fund(names.get(sym, "")) or \
                "gold" in names.get(sym, "").lower():
            view = f"<span style='{_MUTED}'>Fund · checked against limits</span>"
        else:
            view = f"<span style='{_MUTED}'>No rules yet</span>"
        last = " / ".join(f"{lbl}: {changes[(sym, f)]}" for f, lbl in HOLD_FIELDS
                          if (sym, f) in changes)
        rows.append([
            f"<b>{_esc(names.get(sym, e.get('name') or sym))}</b>"
            f"<div style='{_MUTED}'>{_esc(sym)}"
            + (f" · {w:.1f}% of ISA" if w is not None else "") + "</div>",
            view, _fmt(px),
            *[_level_cell(e, f, px, pending.get((sym, f))) for f, _ in HOLD_FIELDS],
            _esc(e.get("note")) + (f"<div style='{_MUTED}'>{_esc(last)}</div>"
                                    if last else ""),
        ])
    st.markdown(_table(["Stock", "View", "Price", "Stop", "Add below",
                        "Trim above", "Note · last change"], rows),
                unsafe_allow_html=True)
    if hidden:
        st.caption(f"{hidden} small positions (under {SMALL_PCT:g}% each, no "
                   "rules) hidden. They still count towards your limits.")

    not_owned = [s for s in holds if live and s not in planned]
    if local and not_owned:
        st.warning("In your plan as holdings, but you don't own them (or hold "
                   f"less than £{holdings_mod.PLAN_MIN_GBP}). The plan and the AI "
                   "ignore them; remove them to keep the plan honest.")
        for s in not_owned:
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"**{_esc(holds[s].get('name') or s)}** · {_esc(s)}")
            c2.button("Remove", key=f"plan_rm_h_{s}", use_container_width=True,
                      on_click=_remove, args=(s, "holding", holds[s].get("name") or s))

    # ---------------- 4. want to buy
    st.markdown("#### Want to buy")
    rows, ideas = [], []
    for e in plan.get("watchlist") or []:
        sym = e.get("symbol")
        if live and sym in planned:
            continue
        px = (quote(sym) or {}).get("last_price") if sym else None
        label, _ = portfolio_facts.watch_status(px, e)
        if not e.get("buy_below") and (sym, "buy_below") not in pending:
            ideas.append(e)
            label = "Idea only, no buy level"
        last = " / ".join(f"{lbl}: {changes[(sym, f)]}" for f, lbl in WANT_FIELDS
                          if (sym, f) in changes)
        rows.append([
            f"<b>{_esc(e.get('name') or sym)}</b><div style='{_MUTED}'>{_esc(sym)}</div>",
            f"{_fmt(px)}<div style='{_MUTED}'>{_esc(label)}</div>",
            *[_level_cell(e, f, px, pending.get((sym, f))) for f, _ in WANT_FIELDS],
            _esc(e.get("note")) + (f"<div style='{_MUTED}'>{_esc(last)}</div>"
                                    if last else ""),
        ])
    if rows:
        st.markdown(_table(["Stock", "Price · status", "Buy below", "Second buy",
                            "Stop", "Note · last change"], rows),
                    unsafe_allow_html=True)
    else:
        st.caption("Nothing on your want-to-buy list.")
    if local and ideas:
        st.caption("Ideas without a buy level never trigger an alert. Give "
                   "them a level or remove them:")
        for e in ideas:
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"**{_esc(e.get('name') or e['symbol'])}** · "
                        f"{_esc(e.get('note'))}")
            c2.button("Remove", key=f"plan_rm_w_{e['symbol']}",
                      use_container_width=True, on_click=_remove,
                      args=(e["symbol"], "want", e.get("name") or e["symbol"]))

    # ---------------- 5. dates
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

    # ---------------- 6. settings, log, help
    if local:
        proposals_page.render_footer(quote)
    with st.expander("How levels can be set"):
        st.markdown(
            "- **Fixed**: a price you choose, e.g. buy below 1,340p.\n"
            "- **Trailing**: a stop a set % below the highest close, which "
            "only moves up, e.g. trailing 10%.\n"
            "- **Volatility**: a stop a multiple of the stock's normal daily "
            "move below its recent high, so jumpy stocks get more room.\n"
            "- **Moving average**: a zone at the 50- or 200-day average, "
            "optionally a few % below it.\n"
            "- **From the high**: a zone a set % below the 52-week high.\n\n"
            "Self-updating levels are recalculated from price history every "
            "time the app or the morning report runs.")
