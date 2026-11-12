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
            try:
                import plan_rules
                return plan_rules.resolve(plan)
            except Exception:
                return plan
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


def build_report_model(df_pos, total, free, plan, focus) -> dict:
    facts = portfolio_facts.build_facts(df_pos, plan, total, free,
                                        report_data.quote, report_data.profile)
    snap = _snapshot(df_pos, total, free)
    cons = portfolio_facts.build_considerations(df_pos, plan, facts,
                                                report_data.quote)

    # screened idea candidates (slow: screens the full universe). Non-fatal:
    # if market data is unavailable the report still goes out without them.
    held = set()
    if df_pos is not None and not df_pos.empty:
        held = {r["Yahoo"] for _, r in df_pos.iterrows()
                if r["Yahoo"] and r["Yahoo"] != "unmapped"}
    try:
        ideas = report_ideas.build_ideas(held=held, top_n=20)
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
                "Weight %": _num(r["Weight %"]),
                "Worth now": _num(r["Worth now"]),
                "Gain/Loss %": _num(r["Gain/Loss %"]),
                "Off 52w high %": _num(r["Off 52w high %"]),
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
    }


def _run_proposer(df_pos, total, out_dir) -> list:
    """Phase 1: draft plan-change proposals just before the PDF is built.
    Saved to out/proposals.json (uploaded as the 'proposals' artifact for the
    app to fetch). Non-fatal: any failure just means no proposals section."""
    try:
        import plan_store
        import proposer
        raw = {}
        for name in ("trading_plan.json", "trading_plan.example.json"):
            path = os.path.join(HERE, name)
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                break
        previous = plan_store.fetch_latest_proposals(
            os.getenv("GITHUB_TOKEN"), os.getenv("GITHUB_REPOSITORY"))
        doc = proposer.generate(df_pos, total, raw, report_data.quote,
                                previous=previous)
        with open(os.path.join(out_dir, "proposals.json"), "w",
                  encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False, default=str)
        print(f"Proposals: {len(doc['items'])} pending, "
              f"{len(doc['thrown_out'])} thrown out"
              + (f" ({doc['skipped']})" if doc.get("skipped") else ""))
        return doc["items"]
    except Exception as e:  # noqa: BLE001
        print(f"WARN: proposer unavailable: {type(e).__name__}: {e}")
        return []


def _resolve_focus():
    """Return (focus_label, should_run).

    Always runs. GitHub's free scheduler can delay a cron by hours, so gating
    on the exact London hour would make a delayed run skip and send nothing
    (which is exactly what happened). The cron decides WHEN the report fires;
    here we only label it morning vs afternoon by the London time it runs."""
    now = dt.datetime.now(LONDON)
    focus = "UK market (pre-open)" if now.hour < 12 else "US market (pre-open)"
    return focus, True


def main():
    focus, run = _resolve_focus()
    if not run:
        print(f"Not a scheduled report hour (London {dt.datetime.now(LONDON):%H:%M}); "
              "skipping.")
        return 0

    import render_report_pdf
    import send_report

    try:
        df_pos, total, free, _ = report_data.load_portfolio()
    except Exception as e:  # noqa: BLE001 - surface cleanly in CI logs
        print(f"ERROR loading portfolio: {type(e).__name__}: {e}")
        return 1

    plan = load_plan()
    model = build_report_model(df_pos, total, free, plan, focus)

    out_dir = os.path.join(HERE, "out")
    os.makedirs(out_dir, exist_ok=True)
    model["proposals"] = _run_proposer(df_pos, total, out_dir)
    stamp = dt.datetime.now(LONDON).strftime("%Y-%m-%d-%H%M")
    pdf_path = os.path.join(out_dir, f"portfolio-report-{stamp}.pdf")
    render_report_pdf.render(model, pdf_path)
    print(f"Wrote {pdf_path}")

    if os.getenv("REPORT_SKIP_EMAIL") == "1":
        print("REPORT_SKIP_EMAIL=1; not sending email.")
        return 0

    subject = f"Portfolio report - {focus} - {dt.datetime.now(LONDON):%d %b %Y}"
    send_report.send(pdf_path, subject,
                     body=f"Your {focus} portfolio report is attached.\n\n"
                          "Information, not financial advice.")
    print("Email sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
