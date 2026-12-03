"""Batch portfolio report: build a plain-dict report model, render a PDF, email it.

Run as a module (`python build_report.py`) from GitHub Actions. It:
  1. Gates on London time: only proceeds at 07:00 (UK pre-open) or 13:00
     (US pre-open), unless REPORT_FORCE=1 (for manual test runs).
  2. Loads the portfolio headlessly (report_data), runs the deterministic
     facts engine (portfolio_facts), and derives plan-anchored buy/sell
     CONSIDERATIONS (matched against the user's own stops/trims/buy zones -
     observations to evaluate, never recommendations).
  3. Renders a PDF (render_report_pdf) and emails it (send_report).

No LLM, no advice. All numbers are computed; the LLM narration is a later phase.
"""

import datetime as dt
import json
import os
import sys
from zoneinfo import ZoneInfo

import holdings
import portfolio_facts
import report_data
import report_ideas

HERE = os.path.dirname(os.path.abspath(__file__))
LONDON = ZoneInfo("Europe/London")


def load_plan() -> dict:
    for name in ("trading_plan.json", "trading_plan.example.json"):
        path = os.path.join(HERE, name)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    plan = json.load(f)
            except (json.JSONDecodeError, OSError):
                return {}
            import plan_rules
            return plan_rules.resolve(plan)
    return {}


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _snapshot(df_pos, total, free):
    snap = {"account_value": _num(total), "cash_free": _num(free),
            "holdings_value": None, "invested": None, "cash_pct": None,
            "day_gbp": None, "day_pct": None, "pnl_gbp": None, "pnl_pct": None,
            "top_up": None, "top_down": None}
    if df_pos is None or df_pos.empty:
        return snap
    worth = df_pos["Worth now"].sum()
    snap["holdings_value"] = _num(worth)
    snap["invested"] = _num(df_pos["You paid"].sum())
    snap["pnl_gbp"] = _num(df_pos["Gain/Loss"].sum())
    if snap["invested"]:
        snap["pnl_pct"] = snap["pnl_gbp"] / snap["invested"] * 100
    if total:
        snap["cash_pct"] = (free / total * 100) if free is not None else None
    # estimated today £ from each holding's move since yesterday's close
    day = 0.0
    for _, r in df_pos.iterrows():
        w, d = r["Worth now"], r["Today"]
        if w and d is not None and not _isnan(d):
            day += w * d / (100 + d)
    snap["day_gbp"] = day
    if total:
        snap["day_pct"] = day / total * 100
    movers = df_pos[df_pos["Today"].notna() & (df_pos["Worth now"] > 0)]
    if not movers.empty:
        up = movers.loc[movers["Today"].idxmax()]
        dn = movers.loc[movers["Today"].idxmin()]
        snap["top_up"] = (up["Name"], _num(up["Today"]))
        snap["top_down"] = (dn["Name"], _num(dn["Today"]))
    return snap


def _isnan(x):
    return x != x


def _ideas_cached(held: set) -> list:
    """The idea screens scan ~1,300 companies; run them once a day and reuse
    the result for the lunchtime report (cache restored by the workflow)."""
    day = dt.datetime.now(LONDON).date().isoformat()
    cdir = os.path.join(HERE, ".cache")
    path = os.path.join(cdir, f"ideas-{day}.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                ideas = json.load(f)
            print("Ideas: reused today's screen")
            return [i for i in ideas if i.get("symbol") not in held]
        except (OSError, json.JSONDecodeError):
            pass
    ideas = report_ideas.build_ideas(held=set(), top_n=30)
    os.makedirs(cdir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ideas, f, default=str)
    return [i for i in ideas if i.get("symbol") not in held][:20]


def build_report_model(df_pos, total, free, plan, focus, quote=None) -> dict:
    quote = quote or report_data.quote
    facts = portfolio_facts.build_facts(df_pos, plan, total, free,
                                        quote, report_data.profile)
    snap = _snapshot(df_pos, total, free)
    cons = portfolio_facts.build_considerations(df_pos, plan, facts, quote)

    # screened idea candidates (slow: screens the full universe). Non-fatal:
    # if market data is unavailable the report still goes out without them.
    held = set()
    if df_pos is not None and not df_pos.empty:
        held = {r["Yahoo"] for _, r in df_pos.iterrows()
                if r["Yahoo"] and r["Yahoo"] != "unmapped"}
    try:
        ideas = _ideas_cached(held)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: idea screens unavailable: {type(e).__name__}: {e}")
        ideas = []
    used_tags = []
    for it in ideas:
        for t in it["tags"]:
            if t not in used_tags:
                used_tags.append(t)
    idea_tags = [(t, report_ideas.TAG_EXPLAINERS.get(t, "")) for t in used_tags]

    # flatten facts breakdowns / holdings into plain python (no pandas downstream)
    bd = facts.get("breakdowns", {})

    def _series_rows(s, top=8):
        if s is None or getattr(s, "empty", True):
            return []
        return [(str(k), round(float(v), 1)) for k, v in s.head(top).items()]

    holdings = []
    h = facts.get("holdings")
    if h is not None and not getattr(h, "empty", True):
        for _, r in h.iterrows():
            holdings.append({
                "Name": r["Name"],
                "Symbol": r.get("Symbol"),
                "Weight %": _num(r["Weight %"]),
                "Worth now": _num(r["Worth now"]),
                "Gain/Loss %": _num(r["Gain/Loss %"]),
                "Off 52w high %": _num(r["Off 52w high %"]),
            })

    # full portfolio snapshot - every holding, the columns from the CSV export
    # (shares, avg buy, price now, today, worth, you paid, gain/loss, upside).
    full = []
    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            sym = r["Yahoo"]
            price_now, avg = _num(r["Price now"]), _num(r["Avg buy price"])
            tgt = _num((report_data.profile(sym) or {}).get("targetMeanPrice")
                       if sym and sym != "unmapped" else None)
            full.append({
                "Name": r["Name"], "Symbol": sym,
                "Shares": _num(r["Shares"]), "Avg buy price": avg,
                "Price now": price_now, "Today": _num(r["Today"]),
                "Worth now": _num(r["Worth now"]), "You paid": _num(r["You paid"]),
                "Gain/Loss": _num(r["Gain/Loss"]),
                "Gain/Loss %": _num(r["Gain/Loss %"]),
                "Upside %": ((tgt - price_now) / price_now * 100)
                if tgt and price_now else None,
                "Upside vs buy %": ((tgt - avg) / avg * 100) if tgt and avg else None,
            })

    return {
        "generated_at": dt.datetime.now(LONDON).strftime("%a %d %b %Y, %H:%M %Z"),
        "focus": focus,
        "data_complete": facts.get("data_complete", True),
        "snapshot": snap,
        "considerations": cons,
        "ideas": ideas,
        "idea_tags": idea_tags,
        "findings": [
            {"severity": f["severity"], "headline": f["headline"],
             "detail": f["detail"]}
            for f in facts.get("findings", [])
        ],
        "breakdowns": {
            "sector": _series_rows(bd.get("sector")),
            "country": _series_rows(bd.get("country")),
        },
        "holdings": holdings,
        "portfolio": full,
    }


def _load_raw_plan() -> dict:
    """The one plan: the encrypted GitHub variable RR_PLAN (passed in as
    RR_PLAN_ENC by the workflow), else the file written from the old secret."""
    enc = os.getenv("RR_PLAN_ENC")
    if enc and os.getenv("RR_PLAN_KEY"):
        try:
            import remote_store
            plan = remote_store.decrypt(enc)
            print(f"Plan: GitHub copy, version {plan.get('_rev')}")
            return plan
        except Exception as e:  # noqa: BLE001
            print(f"WARN: could not read RR_PLAN ({type(e).__name__}); "
                  "falling back to TRADING_PLAN_JSON")
    for name in ("trading_plan.json", "trading_plan.example.json"):
        path = os.path.join(HERE, name)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                return {}
    return {}


def _write_json(out_dir, name, doc):
    with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False, default=str)


def _run_proposer(df_pos, total, raw_aug, out_dir, live_quote) -> dict:
    """Draft plan-change proposals. Saved to out/proposals.json. Non-fatal."""
    try:
        import plan_store
        import proposer
        previous = plan_store.fetch_latest_proposals(
            os.getenv("GITHUB_TOKEN"), os.getenv("GITHUB_REPOSITORY"))
        doc = proposer.generate(df_pos, total, raw_aug, live_quote,
                                previous=previous)
        _write_json(out_dir, "proposals.json", doc)
        print(f"Proposals: {len(doc['items'])} pending, "
              f"{len(doc['thrown_out'])} thrown out"
              + (f" ({doc['skipped']})" if doc.get("skipped") else ""))
        return doc
    except Exception as e:  # noqa: BLE001
        print(f"WARN: proposer unavailable: {type(e).__name__}: {e}")
        return {"items": [], "thrown_out": [], "skipped": f"error: {type(e).__name__}"}


def _portfolio_context(df_pos, total):
    owned, names, weights = set(), {}, {}
    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            sym = r["Yahoo"]
            if not sym or sym == "unmapped":
                continue
            if float(r.get("Worth now") or 0) >= holdings.PLAN_MIN_GBP:
                owned.add(sym)   # the plan follows these; slivers are ignored
            names[sym] = r["Name"]
            if total:
                weights[sym] = float(r["Worth now"]) / total * 100
    return owned, names, weights


def _resolve_focus():
    """Return (focus_label, should_run).

    Always runs. GitHub's free scheduler can delay a cron by hours, so gating
    on the exact London hour would make a delayed run skip and send nothing
    (which is exactly what happened). The cron decides WHEN the report fires;
    here we only label it morning vs afternoon by the London time it runs."""
    now = dt.datetime.now(LONDON)
    focus = "UK market (pre-open)" if now.hour < 12 else "US market (pre-open)"
    return focus, True


# Full-run slot in UTC. Keep in step with the cron line in
# .github/workflows/portfolio-report.yml (2 2), minus 2 minutes.
FULL_SLOTS_UTC = (dt.time(2, 0),)


REPORT_VERSION = (os.getenv("REPORT_VERSION") or "1.1").strip()


def _run_actions(df_pos, total, free, plan, raw, live):
    """v1.2 action list. Non-fatal: the report still goes out without it."""
    try:
        import actions
        import plan_rules
        import t212_client
        key, secret, env = report_data._credentials()
        orders = t212_client.get_pending_orders(key, secret, env)
        print("Pending orders: " + ("not readable with this key" if orders is None
                                    else f"{len(orders)} read"))
        res = actions.build(df_pos, total, free, plan, raw, live, orders,
                            history=plan_rules._history)
        c = res["metrics"]["counts"]
        print(f"Actions: {c['protect']} protect, {c['check']} check, "
              f"{c['ready']} ready")
        return res
    except Exception as e:  # noqa: BLE001
        print(f"WARN: actions unavailable: {type(e).__name__}: {e}")
        return None


def _set_level_fallback() -> dict | None:
    """Last levels the daily run calculated: used if Yahoo history fails now.
    Returns the last full run's summary (or None) for the catch-up check."""
    try:
        import plan_rules
        import plan_store
        last = plan_store.fetch_latest_artifact_json(
            "proposals", "run_summary.json",
            os.getenv("GITHUB_TOKEN"), os.getenv("GITHUB_REPOSITORY"))
        plan_rules.set_fallback(last)
        return last
    except Exception as e:  # noqa: BLE001
        print(f"WARN: no level fallback: {type(e).__name__}")
        return None


def full_run_missed(last: dict | None, now_utc: dt.datetime) -> bool:
    """True when today's full-run slot passed with no full run.
    GitHub sometimes drops scheduled runs; the backup checks then catch up.
    Only a run that never started counts as missed: a run that started and
    failed is not retried, so a persistent fault cannot email every hour."""
    if now_utc.weekday() >= 5:
        return False
    slots = [dt.datetime.combine(now_utc.date(), t, tzinfo=dt.timezone.utc)
             for t in FULL_SLOTS_UTC]
    due = [s for s in slots if s <= now_utc]
    if not due:
        return False
    if not last or not last.get("run_at"):
        return True
    try:
        ran = dt.datetime.fromisoformat(last["run_at"]).astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return True
    return ran < due[-1]


def _unchecked(resolved: dict) -> list[str]:
    out = []
    for sym, e in (resolved.get("holdings") or {}).items():
        if e.get("_unresolved"):
            out.append(f"{sym}: {', '.join(e['_unresolved'])}")
    for w in resolved.get("watchlist") or []:
        if w.get("_unresolved"):
            out.append(f"{w.get('symbol')}: {', '.join(w['_unresolved'])}")
    return out


def main():
    out_dir = os.path.join(HERE, "out")
    os.makedirs(out_dir, exist_ok=True)
    last = _set_level_fallback()
    if os.getenv("REPORT_MODE") == "catchup":
        if not full_run_missed(last, dt.datetime.now(dt.timezone.utc)):
            print("Today's report already ran. Nothing to do.")
            return 0
        print("No report yet today; running it now.")

    focus, run = _resolve_focus()
    if not run:
        return 0

    import pipeline
    import render_report_email
    import render_report_pdf
    import send_report

    started = dt.datetime.now(LONDON)
    summary = {"run_at": started.isoformat(), "mode": "full", "focus": focus,
               "ok": False, "email_sent": False}

    # 1. read portfolio
    try:
        df_pos, total, free, _ = report_data.load_portfolio()
    except Exception as e:  # noqa: BLE001 - surface cleanly in CI logs
        print(f"ERROR loading portfolio: {type(e).__name__}: {e}")
        summary["error"] = f"Could not read Trading 212: {type(e).__name__}"
        _write_json(out_dir, "run_summary.json", summary)
        return 1
    owned, names, weights = _portfolio_context(df_pos, total)
    __import__("plan_rules").set_opened(holdings.opened_dates(df_pos))
    print(f"Purchase dates known for {len(holdings.opened_dates(df_pos))} holdings")

    # 2. reconcile the plan with what you own (in memory; the file is untouched)
    raw = _load_raw_plan()
    plan_view, flags = pipeline.reconcile(raw, owned)

    # 3. results dates for holdings, big owned stocks and want-to-buy stocks
    try:
        new_events = pipeline.find_results_dates(plan_view, names, weights)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: results dates unavailable: {type(e).__name__}: {e}")
        new_events = []
    print(f"Results dates found: {len(new_events)}")
    raw_aug = pipeline.with_events(raw, new_events)
    plan_view = pipeline.with_events(plan_view, new_events)

    # 4-5. recalculate rules, check plan + limits (inside the model builder)
    plan = pipeline.resolve(plan_view)
    live = holdings.make_live_quote(df_pos, report_data.quote)
    model = build_report_model(df_pos, total, free, plan, focus, quote=live)
    crossed = pipeline.crossed_levels(plan, live, names)

    # 5b. exposure including what your index funds hold
    try:
        lookthrough = pipeline.fund_lookthrough(df_pos, total)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: fund look-through unavailable: {type(e).__name__}")
        lookthrough = {}

    # 6. AI proposals
    doc = _run_proposer(df_pos, total, raw_aug, out_dir, live)
    model["proposals"] = doc.get("items", [])
    model.update({"crossed": crossed, "events": plan.get("events") or [],
                  "unchecked": _unchecked(plan),
                  "price_mismatches": holdings.mismatches(df_pos)})

    # 6b. v1.2 actions: protect, check, sized tickets (also feeds the app)
    v12 = _run_actions(df_pos, total, free, plan, raw_aug, live)

    # 7. PDF
    stamp = started.strftime("%Y-%m-%d-%H%M")
    pdf_path = os.path.join(out_dir, f"portfolio-report-{stamp}.pdf")
    render_report_pdf.render(model, pdf_path)
    print(f"Wrote {pdf_path}")

    # 7b. publish a public page + machine-readable copies for an agent to read.
    # Only the safe portfolio/market sections (no name/email, no proposals or
    # approval links). GitHub Pages serves this site/ folder, nothing else.
    try:
        import render_report_html
        site = os.path.join(HERE, "site")
        os.makedirs(site, exist_ok=True)
        with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as f:
            f.write(render_report_html.render_html(model))
        with open(os.path.join(site, "report.md"), "w", encoding="utf-8") as f:
            f.write(render_report_html.render_markdown(model))
        _write_json(site, "report.json", render_report_html.safe_subset(model))
        print("Wrote site/ (index.html, report.md, report.json)")
    except Exception as e:  # noqa: BLE001
        print(f"WARN: site build failed: {type(e).__name__}: {e}")

    # 8. email
    if os.getenv("REPORT_SKIP_EMAIL") != "1":
        try:
            if REPORT_VERSION == "1.2" and v12:
                verdict, _ = render_report_email.verdict_v12(v12)
                body = render_report_email.plain_text_v12(model, v12)
                html = render_report_email.render_v12(model, v12)
            else:
                verdict, _ = render_report_email.verdict(model)
                body = render_report_email.plain_text(model)
                html = render_report_email.render(model)
            subject = f"Portfolio report {started:%a %d %b}: {verdict}"
            send_report.send(pdf_path, subject, body=body, html=html)
            summary["email_sent"] = True
            print("Email sent.")
        except Exception as e:  # noqa: BLE001
            summary["email_error"] = f"{type(e).__name__}"
            print(f"ERROR sending email: {type(e).__name__}: {e}")
    else:
        print("REPORT_SKIP_EMAIL=1; not sending email.")

    # 9. publish for the app
    summary.update({
        "ok": True,
        "finished_at": dt.datetime.now(LONDON).isoformat(),
        "positions": 0 if df_pos is None else len(df_pos),
        "new_events": new_events,
        "plan_flags": flags,
        "crossed": crossed,
        "date": started.date().isoformat(),
        "levels": __import__("plan_rules").levels_snapshot(plan),
        "unchecked": _unchecked(plan),
        "price_mismatches": holdings.mismatches(df_pos),
        "lookthrough": lookthrough,
        "findings": [f["headline"] for f in model.get("findings", [])
                     if f["severity"] in ("high", "medium")],
        "proposals_pending": len(model["proposals"]),
        "proposals_skipped": doc.get("skipped"),
        "email_version": REPORT_VERSION,
        "v12": ({"metrics": v12["metrics"], "health": v12["health"],
                 "actions": [{k: a.get(k) for k in ("key", "group", "name",
                                                    "title", "blocked")}
                             for a in v12["actions"]]} if v12 else None),
    })
    _write_json(out_dir, "run_summary.json", summary)
    return 0 if summary.get("email_sent") or os.getenv("REPORT_SKIP_EMAIL") == "1" else 1


if __name__ == "__main__":
    sys.exit(main())
