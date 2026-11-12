"""Tagged idea candidates for the batch report.

Runs the six deterministic screeners across the full universe, merges the
results into one list keyed by symbol (so a stock can carry several strategy
tags), ranks by a combined strength score, and returns the top N.

Information only: these are mechanical screen results, candidates for your own
research, never recommendations. The report prints an appendix explaining what
each tag means. No LLM, no advice.
"""

import pandas as pd

import screeners

# (tag label, screen function, strength kind)
STRATEGIES = [
    ("Bargain", screeners.screen_bargains, "score"),
    ("Deep value", screeners.screen_deep_value, "score"),
    ("Quality compounder", screeners.screen_compounders, "score"),
    ("Momentum", screeners.screen_momentum, "momentum"),
    ("Dip in uptrend", screeners.screen_dip_uptrend, "dip"),
    ("Sharp fall", screeners.screen_recent_falls, "falls"),
]

# plain-English explainer printed in the report appendix (fine print)
TAG_EXPLAINERS = {
    "Bargain": "Profitable companies trading well below their 52-week high "
               "where analysts still see upside. A screen for 'quality on "
               "sale' - but cheap can get cheaper.",
    "Deep value": "Profitable and cheap on forward earnings and free cash "
                  "flow, with debt checks so 'cheap' doesn't mean 'dying'. "
                  "Cheapness usually has a reason worth finding.",
    "Quality compounder": "High return on equity, healthy operating margins, "
                          "growing revenue and manageable debt - the traits of "
                          "durable businesses. Quality rarely comes cheap.",
    "Momentum": "Among the strongest performers over six months with the "
                "long-term trend intact. Momentum persists for a while, then "
                "reverses hard when markets turn.",
    "Dip in uptrend": "In a healthy long-term uptrend but just pulled back "
                      "sharply (low RSI). A disciplined 'buy the dip' - but a "
                      "dip can always deepen.",
    "Sharp fall": "Among the biggest fallers of the past five trading days. "
                  "Sometimes an overreaction, often deserved - the point is to "
                  "find out which. Falling knives cut.",
}


def _val(row, col):
    v = row.get(col)
    return v if (v is not None and v == v) else None   # filter NaN


def _strength(row, kind) -> float:
    if kind == "score":
        s = _val(row, "Score")
        return float(s) if s is not None else 50.0
    if kind == "momentum":
        m = _val(row, "6-month %")
        return max(0.0, min(60.0, m)) / 60 * 100 if m is not None else 50.0
    if kind == "dip":
        r = _val(row, "RSI")
        return max(0.0, min(35.0, 35 - r)) / 35 * 100 if r is not None else 50.0
    if kind == "falls":
        d = _val(row, "5-day %")
        return max(0.0, min(30.0, -d)) / 30 * 100 if d is not None else 50.0
    return 50.0


_WHY_LEAD = {
    "Bargain": "Quality on sale",
    "Deep value": "Cheap on earnings and cash flow",
    "Quality compounder": "Durable, high-return business",
    "Momentum": "Strong uptrend, trend intact",
    "Dip in uptrend": "Pullback inside an uptrend",
    "Sharp fall": "Sharp recent drop to investigate",
}


def _why(row, tag, extra_tags=None) -> str:
    """A fuller plain-English rationale: a lead phrase for the strongest
    strategy, its key numbers, and a nod to any other screens it matched."""
    def f(col, fmt):
        v = _val(row, col)
        return fmt.format(v) if v is not None else None

    if tag == "Bargain":
        bits = [f("Upside to target %", "{:+.0f}% analyst upside"),
                f("Off 52w high %", "{:+.0f}% below its 52-week high"),
                f("Trailing P/E", "P/E {:.0f}")]
    elif tag == "Deep value":
        bits = [f("Fwd P/E", "forward P/E {:.1f}"),
                f("FCF yield %", "free-cash-flow yield {:.1f}%"),
                f("Off 52w high %", "{:+.0f}% off its high")]
    elif tag == "Quality compounder":
        bits = [f("ROE %", "return on equity {:.0f}%"),
                f("Op margin %", "operating margin {:.0f}%"),
                f("Rev growth %", "revenue {:+.0f}%")]
    elif tag == "Momentum":
        bits = [f("6-month %", "{:+.0f}% over six months"),
                f("Vs 200d avg %", "{:+.0f}% above its 200-day average")]
    elif tag == "Dip in uptrend":
        bits = [f("RSI", "RSI {:.0f} (oversold)"),
                f("1-month %", "{:+.0f}% in the past month"),
                f("6-month %", "still {:+.0f}% over six months")]
    elif tag == "Sharp fall":
        bits = [f("5-day %", "{:+.0f}% in five days"),
                f("RSI", "RSI {:.0f}")]
    else:
        bits = []

    metrics = ", ".join(b for b in bits if b)
    lead = _WHY_LEAD.get(tag, "")
    text = f"{lead}: {metrics}." if (lead and metrics) else (metrics or lead)
    others = [t for t in (extra_tags or []) if t != tag]
    if others:
        text += f" Also screens as {', '.join(others).lower()}."
    return text


def build_ideas(held=None, top_n: int = 20) -> list[dict]:
    """Return the top-N merged, tagged idea candidates. Slow (screens the full
    universe). `held` = iterable of Yahoo symbols the user owns, so ideas can be
    flagged. Pass a plain set/tuple so callers can cache on it."""
    held = set(held or [])
    uni = screeners.get_universe()
    close = screeners.download_prices(list(uni["symbol"]))
    metrics = screeners.price_metrics(close)

    merged: dict = {}
    for tag, fn, kind in STRATEGIES:
        try:
            res = fn(metrics, uni)
        except Exception:
            continue
        if res is None or res.empty:
            continue
        for sym, row in res.iterrows():
            strength = _strength(row, kind)
            e = merged.setdefault(sym, {
                "name": _val(row, "name") or sym, "tags": [],
                "tag_strength": {}, "price": _val(row, "Price"), "rows": {}})
            if tag not in e["tags"]:
                e["tags"].append(tag)
            e["tag_strength"][tag] = strength
            e["rows"][tag] = row
            if e["price"] is None:
                e["price"] = _val(row, "Price")

    ideas = []
    for sym, e in merged.items():
        tags_sorted = sorted(e["tags"], key=lambda t: e["tag_strength"].get(t, 0),
                             reverse=True)
        best_tag = tags_sorted[0]
        # combined score: strongest signal + a bonus for matching several screens
        combined = max(e["tag_strength"].values()) + 6 * (len(e["tags"]) - 1)
        ideas.append({
            "symbol": sym, "name": e["name"], "tags": tags_sorted,
            "held": sym in held, "price": e["price"],
            "why": _why(e["rows"][best_tag], best_tag, extra_tags=tags_sorted),
            "score": round(combined, 0),
        })
    ideas.sort(key=lambda x: x["score"], reverse=True)
    ideas = ideas[:top_n]

    # consensus analyst target + potential upside, fetched for the shortlist
    # only (cheap). Not every screen carries fundamentals, so look them up here.
    try:
        fund = screeners.fetch_fundamentals([it["symbol"] for it in ideas])
    except Exception:
        fund = None
    for it in ideas:
        tgt = None
        if fund is not None and it["symbol"] in fund.index:
            v = fund.loc[it["symbol"], "Analyst target"]
            tgt = float(v) if v is not None and v == v else None
        price = it.get("price")
        it["target"] = tgt
        it["upside"] = ((tgt - price) / price * 100) if tgt and price else None
    return ideas
