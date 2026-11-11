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

HERE = os.path.dirname(os.path.abspath(__file__))
LONDON = ZoneInfo("Europe/London")

# Plan statuses that count as an action to consider
_SELL_STATUSES = {"Stop hit: sell per plan", "Near stop", "Trim zone"}
_ADD_STATUSES = {"Add zone", "Near add zone"}
_BUY_STATUSES = {"Buy zone", "Second buy zone", "Near buy zone"}


def load_plan() -> dict:
    for name in ("trading_plan.json", "trading_plan.example.json"):
        path = os.path.join(HERE, name)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                return {}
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


def _considerations(df_pos, plan, facts):
    """Plan-anchored observations to evaluate. Never directives."""
    hold_rules = (plan or {}).get("holdings", {})
    watch = (plan or {}).get("watchlist", [])
    sell, buy = [], []

    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            sym = r["Yahoo"]
            rule = hold_rules.get(sym)
            if not rule:
                continue
            q = report_data.quote(sym)
            price = q.get("last_price") or r.get("Price now")
            label, _ = portfolio_facts.holding_status(price, rule)
            note = rule.get("note", "")
            if label in _SELL_STATUSES:
                lvl = rule.get("stop") if "stop" in label.lower() else rule.get("trim_above")
                sell.append({"subject": r["Name"], "status": label,
                             "detail": _level_text(price, lvl, note)})
            elif label in _ADD_STATUSES:
                buy.append({"subject": r["Name"] + " (add to holding)",
                            "status": label,
                            "detail": _level_text(price, rule.get("add_below"), note)})

    for w in watch:
        sym = w.get("symbol")
        price = report_data.quote(sym).get("last_price") if sym else None
        label, _ = portfolio_facts.watch_status(price, w)
        if label in _BUY_STATUSES:
            lvl = w.get("buy_below_2") if "second" in label.lower() else w.get("buy_below")
            buy.append({"subject": w.get("name", sym), "status": label,
                        "detail": _level_text(price, lvl, w.get("note", ""))})

    # rebalance considerations from concentration findings (over single-stock limit)
    for f in facts.get("findings", []):
        if f["category"] == "Concentration" and "limit" in f.get("metrics", {}):
            sell.append({"subject": f["subject"],
                         "status": "Above your single-stock limit",
                         "detail": f["detail"]})

    # cash available to deploy (buy-side context, not a directive)
    free = facts.get("totals", {}).get("cash_free")
    if free and free > 0:
        buy.append({"subject": "Cash available",
                    "status": "Dry powder",
                    "detail": f"£{free:,.0f} is uninvested and available to "
                              "deploy against your plan."})
    return {"sell": sell, "buy": buy}


def _level_text(price, level, note):
    parts = []
    if price is not None:
        parts.append(f"Price {price:,.2f}")
    if level is not None:
        parts.append(f"your level {level:,.2f}")
    txt = " vs ".join(parts) if parts else ""
    if note:
        txt = f"{txt}. {note}" if txt else note
    return txt + ("." if txt and not txt.endswith(".") else "")


def build_report_model(df_pos, total, free, plan, focus) -> dict:
    facts = portfolio_facts.build_facts(df_pos, plan, total, free,
                                        report_data.quote, report_data.profile)
    snap = _snapshot(df_pos, total, free)
    cons = _considerations(df_pos, plan, facts)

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


def _resolve_focus():
    """Return (focus_label, should_run)."""
    now = dt.datetime.now(LONDON)
    hour = now.hour
    if os.getenv("REPORT_FORCE") == "1":
        label = {7: "UK market (pre-open)", 13: "US market (pre-open)"}.get(
            hour, "Manual run")
        return label, True
    if hour == 7:
        return "UK market (pre-open)", True
    if hour == 13:
        return "US market (pre-open)", True
    return None, False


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
