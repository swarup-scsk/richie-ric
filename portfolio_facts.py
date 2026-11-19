"""Phase 0 of the portfolio-doctor feature: a DETERMINISTIC facts engine.

Takes the data already flowing into the Today page (positions, the trading
plan, total/free cash) plus the Yahoo `quote`/`profile` callables the app
already uses, and produces a structured "facts pack": concentration by stock,
sector, geography and asset type; cash drag; drawdowns; and a per-holding
fact table.

No LLM, no advice. It only computes and flags. A later phase can hand this
same facts pack to a cheap model for narration; keeping the computation here
means it is testable, reproducible, and costs zero tokens.

Design notes:
- All weights are a share of the TOTAL account value (holdings + cash), to
  match the Today page's existing 'Weight %'. Cash is part of the 100%.
- Everything degrades gracefully when Yahoo fields are missing (e.g. the
  owner's laptop proxy blocks yfinance): unknown sector/country just groups
  under 'Unknown', and the finding is skipped rather than crashing.
- `build_facts` is pure given the `quote`/`profile` callables, so it can be
  unit-tested with stubs. `render_facts` is the only Streamlit-aware part.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

# ---- thresholds (plan limits override where provided) ----
DEFAULT_SINGLE_STOCK_MAX = 10.0   # % of account in one stock
SECTOR_WARN, SECTOR_HIGH = 30.0, 40.0
GEO_WARN = 60.0                   # one country as % of account
CASH_WARN, CASH_HIGH = 25.0, 40.0
DRAWDOWN_WARN, DRAWDOWN_HIGH = -20.0, -35.0   # Gain/Loss % from cost
MIN_WEIGHT_FOR_FINDING = 0.75   # ignore per-holding flags below this % of account
DRAWDOWN_MAX = 8                # cap the number of drawdown cards

FUND_HINTS = ("ishares", "vanguard", "invesco", "wisdomtree", "global x",
              "franklin", "xtrackers", "spdr", "amundi", "lyxor", "etf",
              "(acc)", "(dist)", "msci", "ftse", "s&p 500", "all-world",
              "index")

# Yahoo suffix -> country, used when profile() has no country (or is blocked)
_SUFFIX_COUNTRY = {
    ".L": "United Kingdom", ".PA": "France", ".DE": "Germany",
    ".AS": "Netherlands", ".SW": "Switzerland", ".TO": "Canada",
    ".MI": "Italy", ".MC": "Spain", ".ST": "Sweden", ".HE": "Finland",
    ".BR": "Belgium", ".IR": "Ireland", ".LS": "Portugal", ".VI": "Austria",
}

_SEV_RANK = {"high": 0, "medium": 1, "low": 2, "info": 3}

# ---- plan-matching helpers (shared by the Today page and the batch report) ----
# Price levels are in each stock's own Yahoo quote units (pence for .L etc.).
PLAN_NEAR_PCT = 3.0   # "near" a level = within this % of it


def pct(a, b):
    return (a - b) / b * 100 if a is not None and b else None


def holding_status(price, rule: dict, near_pct: float = PLAN_NEAR_PCT):
    """Status of a HELD position against its plan levels -> (label, severity)."""
    if price is None:
        return "No price", "info"
    if "stop" in (rule.get("_unresolved") or []):
        return "Stop not checked: no price history", "warning"
    stop = rule.get("stop")
    if stop and price <= stop:
        return "Stop hit: sell per plan", "error"
    if stop and pct(price, stop) <= near_pct:
        return "Near stop", "warning"
    trim = rule.get("trim_above")
    if trim and price >= trim:
        return "Trim zone", "success"
    add = rule.get("add_below")
    if add and price <= add:
        return "Add zone", "success"
    if add and pct(price, add) <= near_pct:
        return "Near add zone", "info"
    return "On plan", "info"


def watch_status(price, rule: dict, near_pct: float = PLAN_NEAR_PCT):
    """Status of a WATCHLIST stock against its buy plan -> (label, severity)."""
    if price is None:
        return "No price", "info"
    if "buy_below" in (rule.get("_unresolved") or []):
        return "Buy level not checked: no price history", "warning"
    stop = rule.get("stop")
    if stop and price <= stop:
        return "Below stop: plan void", "error"
    b1, b2 = rule.get("buy_below"), rule.get("buy_below_2")
    if b2 and price <= b2:
        return "Second buy zone", "success"
    if b1 and price <= b1:
        return "Buy zone", "success"
    if b1 and pct(price, b1) <= near_pct:
        return "Near buy zone", "warning"
    return "Waiting", "info"


# plan statuses that count as an action worth considering
_SELL_STATUSES = {"Stop hit: sell per plan", "Near stop", "Trim zone"}
_ADD_STATUSES = {"Add zone", "Near add zone"}
_BUY_STATUSES = {"Buy zone", "Second buy zone", "Near buy zone"}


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


def build_considerations(df_pos, plan: dict, facts: dict, quote,
                         include_cash: bool = True) -> dict:
    """Plan-anchored observations to evaluate, shared by the app and the batch
    report. Never directives: every item reflects a level the user set."""
    hold_rules = (plan or {}).get("holdings", {})
    watch = (plan or {}).get("watchlist", [])
    sell, buy = [], []

    if df_pos is not None and not df_pos.empty:
        for _, r in df_pos.iterrows():
            sym = r["Yahoo"]
            rule = hold_rules.get(sym)
            if not rule:
                continue
            q = quote(sym) if sym and sym != "unmapped" else {}
            price = q.get("last_price") or r.get("Price now")
            label, _ = holding_status(price, rule)
            note = rule.get("note", "")
            if label in _SELL_STATUSES:
                lvl = rule.get("stop") if "stop" in label.lower() \
                    else rule.get("trim_above")
                sell.append({"subject": r["Name"], "status": label,
                             "detail": _level_text(price, lvl, note)})
            elif label in _ADD_STATUSES:
                buy.append({"subject": r["Name"] + " (add to holding)",
                            "status": label,
                            "detail": _level_text(price, rule.get("add_below"),
                                                  note)})

    for w in watch:
        sym = w.get("symbol")
        price = quote(sym).get("last_price") if sym else None
        label, _ = watch_status(price, w)
        if label in _BUY_STATUSES:
            lvl = w.get("buy_below_2") if "second" in label.lower() \
                else w.get("buy_below")
            buy.append({"subject": w.get("name", sym), "status": label,
                        "detail": _level_text(price, lvl, w.get("note", ""))})

    for f in (facts or {}).get("findings", []):
        if f["category"] == "Concentration" and "limit" in f.get("metrics", {}):
            sell.append({"subject": f["subject"],
                         "status": "Above your single-stock limit",
                         "detail": f["detail"]})

    free = (facts or {}).get("totals", {}).get("cash_free")
    if include_cash and free and free > 0:
        buy.append({"subject": "Cash available", "status": "Dry powder",
                    "detail": f"£{free:,.0f} is uninvested and available to "
                              "deploy against your plan."})
    return {"sell": sell, "buy": buy}


def _is_fund(name: str) -> bool:
    n = (name or "").lower()
    return any(h in n for h in FUND_HINTS)


def _country_from_symbol(sym: str) -> str:
    if not sym or sym == "unmapped":
        return "Unknown"
    for suffix, country in _SUFFIX_COUNTRY.items():
        if sym.endswith(suffix):
            return country
    # no suffix on Yahoo => US listing
    return "United States"


def _finding(category, subject, severity, headline, detail, metrics=None):
    return {
        "category": category, "subject": subject, "severity": severity,
        "headline": headline, "detail": detail, "metrics": metrics or {},
    }


def build_facts(df_pos: pd.DataFrame, plan: dict, total, free,
                quote, profile) -> dict:
    """Return a structured facts pack. Pure given quote()/profile()."""
    limits = (plan or {}).get("limits", {})
    single_max = limits.get("single_stock_max_pct") or DEFAULT_SINGLE_STOCK_MAX
    gold_max = (limits.get("asset_class_max_pct") or {}).get("gold")

    facts = {
        "as_of": dt.datetime.now(),
        "totals": {"account_value": total, "cash_free": free},
        "findings": [],
        "breakdowns": {},
        "holdings": pd.DataFrame(),
        "data_complete": True,
    }

    if df_pos is None or df_pos.empty:
        facts["findings"].append(_finding(
            "Portfolio", "Account", "info", "No holdings to analyse",
            "Nothing is invested yet, so there is nothing to flag."))
        return facts

    base = total if total else df_pos["Worth now"].sum()
    if not base:
        return facts

    rows = []
    missing_profile = 0
    for _, r in df_pos.iterrows():
        sym = r["Yahoo"]
        name = r["Name"]
        worth = r["Worth now"] or 0
        weight = worth / base * 100 if base else None
        pr = profile(sym) if sym and sym != "unmapped" else {}
        if not pr:
            missing_profile += 1
        fund = _is_fund(name) or pr.get("quoteType") in ("ETF", "MUTUALFUND")
        sector = "Funds (ETFs)" if fund else (pr.get("sector") or "Unknown")
        country = "Funds (mixed)" if fund else (
            pr.get("country") or _country_from_symbol(sym))
        q = quote(sym) if sym and sym != "unmapped" else {}
        last = q.get("last_price") or r.get("Price now")
        yhigh = q.get("year_high")
        off_high = ((last - yhigh) / yhigh * 100) if last and yhigh else None
        rows.append({
            "Name": name, "Symbol": sym, "Weight %": weight,
            "Worth now": worth, "Gain/Loss %": r.get("Gain/Loss %"),
            "Off 52w high %": off_high, "Type": "Fund" if fund else "Stock",
            "Sector": sector, "Country": country,
            "P/E": pr.get("trailingPE"),
        })
    hold = pd.DataFrame(rows)
    facts["holdings"] = hold
    if missing_profile and missing_profile >= len(hold) / 2:
        facts["data_complete"] = False

    # ---- breakdowns (share of total account) ----
    def _weights_by(col):
        g = hold.groupby(col)["Worth now"].sum() / base * 100
        return g.sort_values(ascending=False)

    by_sector = _weights_by("Sector")
    by_country = _weights_by("Country")
    by_type = _weights_by("Type")
    facts["breakdowns"] = {
        "sector": by_sector, "country": by_country, "type": by_type}

    # ---- cash drag ----
    if free is not None and base:
        cash_pct = free / base * 100
        if cash_pct >= CASH_HIGH:
            sev = "high"
        elif cash_pct >= CASH_WARN:
            sev = "medium"
        else:
            sev = None
        if sev:
            facts["findings"].append(_finding(
                "Cash", "Uninvested cash", sev,
                f"{cash_pct:.0f}% of your account is sitting in cash",
                f"£{free:,.0f} of £{base:,.0f} is uninvested. Idle cash is a "
                "drag on long-term returns; it is also dry powder. Worth a "
                "deliberate decision rather than drift.",
                {"cash_pct": round(cash_pct, 1), "cash": free}))

    # ---- single-stock concentration ----
    stocks = hold[hold["Type"] == "Stock"]
    for _, r in stocks.iterrows():
        w = r["Weight %"]
        if w and w > single_max:
            sev = "high" if w > single_max * 1.5 else "medium"
            facts["findings"].append(_finding(
                "Concentration", r["Name"], sev,
                f"{r['Name']} is {w:.1f}% of your account",
                f"That is above your {single_max:.0f}% single-stock guide. "
                "One company moving hard would swing the whole portfolio.",
                {"weight_pct": round(w, 1), "limit": single_max}))

    # ---- sector concentration ----
    for sector, w in by_sector.items():
        if sector in ("Unknown", "Funds (ETFs)"):
            continue
        if w >= SECTOR_WARN:
            sev = "high" if w >= SECTOR_HIGH else "medium"
            names = ", ".join(hold[hold["Sector"] == sector]["Name"].head(4))
            facts["findings"].append(_finding(
                "Concentration", sector, sev,
                f"{w:.0f}% of your account is in {sector}",
                f"Mostly: {names}. Sector bets can look like diversification "
                "while really being one theme.",
                {"weight_pct": round(w, 1)}))

    # ---- geography concentration (direct stocks only) ----
    direct = hold[hold["Country"] != "Funds (mixed)"]
    if not direct.empty and base:
        geo = direct.groupby("Country")["Worth now"].sum() / base * 100
        for country, w in geo.sort_values(ascending=False).items():
            if country == "Unknown":
                continue
            if w >= GEO_WARN:
                facts["findings"].append(_finding(
                    "Concentration", country, "medium",
                    f"{w:.0f}% of your directly-held stock is in {country}",
                    "Funds may add more of the same market underneath. One "
                    "country means one currency and one policy regime.",
                    {"weight_pct": round(w, 1)}))

    # ---- gold (optional plan limit) ----
    if gold_max:
        gold_w = hold[hold["Name"].str.lower().str.contains("gold")][
            "Worth now"].sum() / base * 100
        if gold_w > gold_max:
            facts["findings"].append(_finding(
                "Concentration", "Gold", "medium",
                f"Gold is {gold_w:.0f}% of your account",
                f"Above your {gold_max:.0f}% limit for gold.",
                {"weight_pct": round(gold_w, 1), "limit": gold_max}))

    # ---- drawdowns from cost (only for positions that actually move the
    # needle, worst first, capped - a big loss on a 0.1% lot is noise) ----
    dd = []
    for _, r in hold.iterrows():
        gl, w = r["Gain/Loss %"], r["Weight %"]
        if gl is None or pd.isna(gl) or gl > DRAWDOWN_WARN:
            continue
        if w is None or pd.isna(w) or w < MIN_WEIGHT_FOR_FINDING:
            continue
        dd.append((float(gl), float(w), r))
    dd.sort(key=lambda x: x[0])   # most negative first
    for gl, w, r in dd[:DRAWDOWN_MAX]:
        sev = "high" if gl <= DRAWDOWN_HIGH else "medium"
        off = r["Off 52w high %"]
        off_txt = (f" and {off:.0f}% below its 52-week high"
                   if off is not None and pd.notna(off) else "")
        facts["findings"].append(_finding(
            "Drawdown", r["Name"], sev,
            f"{r['Name']} is down {gl:.0f}% on what you paid",
            f"It is {w:.1f}% of your account{off_txt}. A loss is not a "
            "verdict, but a deep one is worth a reason check.",
            {"gain_loss_pct": round(gl, 1), "weight_pct": round(w, 1)}))

    # ---- stock vs fund mix (informational) ----
    fund_w = by_type.get("Fund", 0.0)
    stock_w = by_type.get("Stock", 0.0)
    if fund_w and stock_w:
        facts["findings"].append(_finding(
            "Mix", "Funds vs single stocks", "info",
            f"{fund_w:.0f}% funds, {stock_w:.0f}% single stocks "
            f"(rest cash)",
            "Funds spread risk; single stocks concentrate it. This is your "
            "balance between the two.",
            {"fund_pct": round(float(fund_w), 1),
             "stock_pct": round(float(stock_w), 1)}))

    facts["findings"].sort(key=lambda f: _SEV_RANK.get(f["severity"], 9))
    return facts


def actionable_count(facts: dict) -> int:
    """Number of high/medium findings, for the Today-page headline tally."""
    return sum(1 for f in facts.get("findings", [])
               if f["severity"] in ("high", "medium"))


# ---------------------------------------------------------------- rendering

_SEV_UI = {
    "high": ("🔴", "error"), "medium": ("🟠", "warning"),
    "low": ("🟡", "info"), "info": ("🔵", "info"),
}


def render_facts(facts: dict):
    import streamlit as st

    st.markdown("#### Portfolio check")
    st.caption("Plain-English observations computed from your holdings and "
               "live prices. Information, not advice: every decision is yours "
               "in the Trading 212 app.")

    if not facts.get("data_complete", True):
        st.info("Some company details (sector, country, valuation) could not "
                "be loaded, so sector and geography checks may be partial. "
                "They populate on the hosted app where market data is "
                "reachable.")

    findings = facts.get("findings", [])
    actionable = [f for f in findings if f["severity"] in ("high", "medium")]
    if not actionable:
        st.success("Nothing in your portfolio stands out as a concentration "
                   "or drawdown risk right now.")
    for f in findings:
        emoji, _ = _SEV_UI.get(f["severity"], ("🔵", "info"))
        with st.container(border=True):
            st.markdown(f"{emoji} **{f['headline']}**  \n"
                        f"<span style='color:#555'>{f['detail']}</span>",
                        unsafe_allow_html=True)

    with st.expander("See the numbers"):
        b = facts.get("breakdowns", {})
        hold = facts.get("holdings")
        if isinstance(b.get("sector"), pd.Series) and not b["sector"].empty:
            st.markdown("**By sector (% of account)**")
            st.dataframe(b["sector"].round(1).rename("Weight %").to_frame(),
                         use_container_width=True)
        if isinstance(b.get("country"), pd.Series) and not b["country"].empty:
            st.markdown("**By country (% of account)**")
            st.dataframe(b["country"].round(1).rename("Weight %").to_frame(),
                         use_container_width=True)
        if isinstance(hold, pd.DataFrame) and not hold.empty:
            st.markdown("**Every holding**")
            st.dataframe(
                hold.drop(columns=["Symbol"]).style.format({
                    "Weight %": "{:.1f}%", "Worth now": "£{:,.0f}",
                    "Gain/Loss %": "{:+.1f}%", "Off 52w high %": "{:+.1f}%",
                    "P/E": "{:.1f}",
                }, na_rep="-"),
                use_container_width=True, hide_index=True)

    st.caption("Information, not financial advice.")
