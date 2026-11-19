"""Proposals tab: approve, edit or reject AI-drafted plan changes in one tap.

Design: an inbox. One card per proposal, the change shown as before -> after,
then why / against / cancel-if in one line each. Approve is the primary
button; Edit pre-fills the number; Reject offers one-tap reasons. The last
decision can be undone for 30 seconds. Decided cards disappear.

Only works where the plan file lives (the laptop app). The online app shows
a pointer instead, because it cannot write your plan.
"""

from __future__ import annotations

import datetime as dt
import html
import time

import streamlit as st

import llm_client
import plan_store
import proposer

UNDO_SECONDS = 30
_CONF = {"high": ("#0F7B3F", "#eafaf0"), "medium": ("#9a6a06", "#fdf1dd"),
         "low": ("#6b7280", "#eef0f3")}


# ---------------------------------------------------------------- data

@st.cache_data(ttl=300, show_spinner=False)
def _remote_doc():
    return plan_store.fetch_latest_proposals()


def _docs():
    return [_remote_doc(), plan_store.load_local_proposals()]


def pending_count() -> int:
    """For the nav badge. Cheap: cached fetch + local file."""
    if not plan_store.plan_is_local():
        return 0
    try:
        return len(plan_store.pending(plan_store.load_raw(), *_docs()))
    except Exception:
        return 0


# ---------------------------------------------------------------- actions

def _decide(prop: dict, action: str, value=None, reason: str = ""):
    before = plan_store.load_raw()
    try:
        new, record = plan_store.apply_decision(before, prop, action, value, reason)
    except KeyError as e:
        st.session_state["pp_error"] = str(e).strip("'\"")
        return
    msg = plan_store.save_and_sync(new)
    if msg.startswith("⚠️"):
        st.session_state["pp_error"] = msg
        return
    plan_store.append_log(record)
    ok = True
    label, _, after = proposer.describe_change(prop)
    if action == "edit":
        after = proposer._num(value)
    verb = {"approve": "Approved", "edit": "Approved (edited)",
            "reject": "Rejected"}[action]
    st.session_state["pp_undo"] = {
        "t": time.time(), "before": before, "prop_id": prop["id"],
        "text": f"{verb}: {prop.get('name', prop['symbol'])} {label.lower()}"
                + (f" → {after}" if action != "reject" else ""),
        "sync": msg, "synced": ok,
    }
    st.session_state.pop(f"pp_mode_{prop['id']}", None)


def _save_edit(prop: dict, numeric: bool):
    val = st.session_state.get(f"pp_val_{prop['id']}")
    if numeric:
        try:
            val = round(float(val), 4)
        except (TypeError, ValueError):
            st.session_state["pp_error"] = "Enter a number."
            return
    _decide(prop, "edit", val)


def _undo():
    u = st.session_state.pop("pp_undo", None)
    if not u:
        return
    restored = dict(u["before"])
    restored["_rev"] = plan_store.load_raw().get("_rev")  # undo the latest save only
    msg = plan_store.save_and_sync(restored)
    if msg.startswith("⚠️"):
        st.session_state["pp_error"] = msg
        return
    plan_store.append_log({"at": dt.datetime.now(dt.timezone.utc).isoformat(),
                           "action": "undo", "proposal_id": u["prop_id"]})
    st.toast("Undone. The plan is back as it was.")


def _draft_now(df_pos, total, quote):
    raw = plan_store.load_raw()
    previous = {"items": plan_store.pending(raw, *_docs())}
    with st.spinner("Reviewing your plan entries... (about 10-30 seconds)"):
        doc = proposer.generate(df_pos, total, raw, quote, previous=previous,
                                weekly=True, log=lambda *_: None)
    plan_store.save_local_proposals(doc)
    new = len(doc["items"]) - len(previous["items"])
    if doc.get("skipped"):
        st.warning(doc["skipped"])
    elif new > 0:
        st.toast(f"{new} new proposal{'s' if new != 1 else ''}.")
    else:
        why = (f" {len(doc['thrown_out'])} draft(s) failed the rule check."
               if doc["thrown_out"] else "")
        st.toast("No changes suggested right now." + why)


# ---------------------------------------------------------------- rendering

def _card(p: dict):
    pid = p["id"]
    label, before, after = proposer.describe_change(p)
    fg, bg = _CONF.get(p.get("confidence", "medium"), _CONF["medium"])
    expires = (p.get("expires") or "")[:10]
    try:
        days = (dt.date.fromisoformat(expires) - dt.date.today()).days
        exp_txt = "expires today" if days <= 0 else f"expires in {days}d"
    except ValueError:
        exp_txt = ""
    src = " · ".join(
        f"<a href='{html.escape(s.get('url') or '#')}' target='_blank'>"
        f"{html.escape((s.get('publisher') or ('Market data' if s.get('n') == 0 else s.get('title')) or 'source')[:40])}</a>"
        for s in p.get("sources", []))
    esc = html.escape

    with st.container(border=True):
        st.markdown(
            f"<div style='display:flex;justify-content:space-between;"
            f"align-items:baseline;gap:8px;flex-wrap:wrap'>"
            f"<div><span style='font-weight:700;font-size:16px'>"
            f"{esc(p.get('name') or p['symbol'])}</span> "
            f"<span style='color:#8a93a0;font-size:12px'>"
            f"{'Holding' if p['list'] == 'holdings' else 'Want to buy'} · "
            f"{esc(p.get('trigger', ''))}</span></div>"
            f"<span style='font-size:11px;font-weight:600;border-radius:5px;"
            f"padding:1px 8px;color:{fg};background:{bg}'>"
            f"{p.get('confidence', 'medium')} confidence</span></div>"
            f"<div style='font-size:20px;margin:6px 0 8px'>"
            f"<span style='color:#5b636e;font-size:14px'>{esc(label)}</span>&nbsp; "
            f"<span style='color:#8a93a0;text-decoration:line-through'>{esc(before)}</span>"
            f" &rarr; <b>{esc(after)}</b></div>"
            f"<div style='font-size:13.5px;line-height:1.55'>"
            f"<b>Why</b> {esc(p['why'])}<br>"
            f"<b>Against</b> {esc(p['against'])}<br>"
            f"<b>Cancel if</b> {esc(p['cancel_if'])}</div>"
            f"<div style='font-size:11.5px;color:#8a93a0;margin-top:6px'>"
            f"{src} · {exp_txt} · {esc(p.get('model', ''))}</div>",
            unsafe_allow_html=True)

        mode = st.session_state.get(f"pp_mode_{pid}")
        if mode == "edit":
            numeric = isinstance(p.get("new_value"), (int, float))
            c1, c2, c3 = st.columns([2, 1, 1])
            if numeric:
                val = c1.number_input("Your level", value=float(p["new_value"]),
                                      step=max(0.01, round(p["new_value"] * 0.005, 2)),
                                      key=f"pp_val_{pid}",
                                      label_visibility="collapsed")
            else:
                val = c1.text_input("Your value", value=str(p.get("new_rule")),
                                    key=f"pp_val_{pid}",
                                    label_visibility="collapsed")
            c2.button("Save & approve", type="primary", key=f"pp_save_{pid}",
                      on_click=_save_edit, args=(p, numeric),
                      use_container_width=True)
            c3.button("Cancel", key=f"pp_cancel_{pid}",
                      on_click=lambda: st.session_state.pop(f"pp_mode_{pid}", None),
                      use_container_width=True)
        elif mode == "reject":
            c = st.columns(4)
            for i, reason in enumerate(("Disagree", "Not now", "Too risky")):
                c[i].button(reason, key=f"pp_r{i}_{pid}", on_click=_decide,
                            args=(p, "reject", None, reason),
                            use_container_width=True)
            c[3].button("Back", key=f"pp_back_{pid}",
                        on_click=lambda: st.session_state.pop(f"pp_mode_{pid}", None),
                        use_container_width=True)
        else:
            c1, c2, c3, _ = st.columns([1.3, 1, 1, 2])
            c1.button("✓ Approve", type="primary", key=f"pp_ok_{pid}",
                      on_click=_decide, args=(p, "approve"),
                      use_container_width=True)
            c2.button("✎ Edit", key=f"pp_edit_{pid}", use_container_width=True,
                      on_click=lambda: st.session_state.update(
                          {f"pp_mode_{pid}": "edit"}))
            c3.button("✕ Reject", key=f"pp_rej_{pid}", use_container_width=True,
                      on_click=lambda: st.session_state.update(
                          {f"pp_mode_{pid}": "reject"}))


def _settings_panel():
    raw = plan_store.load_raw()
    cur = llm_client.settings_from_plan(raw)
    keys = list(llm_client.PROVIDERS)
    with st.expander(f"⚙️ AI settings · {llm_client.PROVIDERS[cur['provider']]['label']}"):
        prov = st.selectbox("Provider", keys, index=keys.index(cur["provider"]),
                            format_func=lambda k: llm_client.PROVIDERS[k]["label"],
                            key="pp_provider")
        default_model = llm_client.PROVIDERS[prov]["default_model"]
        model = st.text_input(
            "Model", value=cur["model"] if prov == cur["provider"] else default_model,
            key=f"pp_model_{prov}", disabled=prov == "off",
            help=f"Default: {default_model or 'n/a'}")
        env = llm_client.PROVIDERS[prov]["key_env"]
        if env:
            st.caption(f"API key {env}: "
                       + ("found ✓" if llm_client.key_available(prov)
                          else "missing. Add it to .env here and to the GitHub "
                               "repo secrets."))
        c1, c2 = st.columns(2)
        if c1.button("Test connection", key="pp_test", disabled=prov == "off",
                     use_container_width=True):
            ok, msg = llm_client.test_connection({"provider": prov, "model": model})
            (st.success if ok else st.error)(msg)
        if c2.button("Save", type="primary", key="pp_save_settings",
                     use_container_width=True):
            raw.setdefault("settings", {})["llm"] = {"provider": prov,
                                                     "model": model}
            msg = plan_store.save_and_sync(raw)
            st.toast(f"Settings saved · {msg}")
        st.caption("The report job reads the same setting from your synced plan, "
                   "so the app and the morning PDF always use one model.")


def pending_items(df_pos=None) -> list:
    raw = plan_store.load_raw()
    owned = None
    if df_pos is not None and not df_pos.empty:
        owned = {s for s in df_pos["Yahoo"] if s and s != "unmapped"}
    return plan_store.pending(raw, *_docs(), owned=owned)


def render_inbox(df_pos, total, quote, items: list):
    """Proposals strip shown at the top of My Plan."""
    raw = plan_store.load_raw()
    settings = llm_client.settings_from_plan(raw)
    c1, c2, c3 = st.columns([3, 1, 1])
    sync = ("synced to GitHub" if plan_store.github_ready()
            else "GitHub sync off (no token)")
    head = (f"**{len(items)} proposal{'s' if len(items) != 1 else ''} waiting**"
            if items else "**No proposals waiting**")
    c1.markdown(f"{head}<br><span style='font-size:12px;color:#8a93a0'>"
                f"{llm_client.PROVIDERS[settings['provider']]['label']} · {sync}. "
                "Drafted by AI from your rules; nothing changes until you "
                "approve.</span>", unsafe_allow_html=True)
    if c2.button("↻ Check", use_container_width=True, key="pp_check",
                 help="Fetch the latest proposals from the report job"):
        _remote_doc.clear()
        st.rerun()
    if c3.button("✨ Draft now", use_container_width=True, key="pp_draft",
                 help="Review your plan now (max 3 proposals a week)"):
        _draft_now(df_pos, total, quote)
        st.rerun()

    err = st.session_state.pop("pp_error", None)
    if err:
        st.error(err)
    u = st.session_state.get("pp_undo")
    if u and time.time() - u["t"] < UNDO_SECONDS:
        b1, b2 = st.columns([5, 1])
        b1.success(f"{u['text']} · {u['sync']}")
        b2.button("↶ Undo", on_click=_undo, use_container_width=True,
                  key="pp_undo_btn")
    elif u:
        st.session_state.pop("pp_undo", None)

    for p in items:
        _card(p)


def _since(r: dict, quote) -> str:
    """How the price has moved since an approved change: the start of
    measuring whether the AI's proposals help."""
    if not quote or r.get("action") not in ("approve", "edit"):
        return ""
    then = r.get("price_at")
    now = (quote(r.get("symbol")) or {}).get("last_price") if r.get("symbol") else None
    if not then or not now:
        return ""
    return f"{(now - then) / then * 100:+.1f}%"


def render_footer(quote=None):
    """AI settings and the decision log, shown at the bottom of My Plan."""
    _settings_panel()
    log = plan_store.read_log(20)
    if log:
        with st.expander(f"🗒️ Plan change log ({len(log)})"):
            rows = [{"When": (r.get("at") or "")[:16].replace("T", " "),
                     "Action": r.get("action"), "Stock": r.get("name") or r.get("symbol"),
                     "Field": r.get("field") or "",
                     "Before": proposer._num(r.get("before")) if r.get("before") is not None else "",
                     "After": proposer._num(r.get("after")) if r.get("after") is not None else "",
                     "Since": _since(r, quote),
                     "Reason": r.get("reason") or ""}
                    for r in log]
            st.dataframe(rows, hide_index=True, use_container_width=True)
