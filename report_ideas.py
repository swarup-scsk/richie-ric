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


def _why(row, tag) -> str:
    def f(col, fmt):
        v = _val(row, col)
        return fmt.format(v) if v is not None else None

    if tag == "Bargain":
        bits = [f("Upside to target %", "analyst upside {:+.0f}%"),
                f("Off 52w high %", "{:+.0f}% off high")]
    elif tag == "Deep value":
        bits = [f("Fwd P/E", "fwd P/E {:.1f}"),
                f("FCF yield %", "FCF yield {:.1f}%")]
    elif tag == "Quality compounder":
        bits = [f("ROE %", "ROE {:.0f}%"), f("Op margin %", "margin {:.0f}%"),
                f("Rev growth %", "growth {:+.0f}%")]
    elif tag == "Momentum":
        bits = [f("6-month %", "{:+.0f}% over 6 months")]
    elif tag == "Dip in uptrend":
        bits = [f("RSI", "RSI {:.0f}"), f("6-month %", "{:+.0f}% over 6 months")]
    elif tag == "Sharp fall":
        bits = [f("5-day %", "{:+.0f}% in 5 days")]
    else:
        bits = []
    return ", ".join(b for b in bits if b)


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
                "tag_strength": {}, "price": _val(row, "Price"), "whys": {}})
            if tag not in e["tags"]:
                e["tags"].append(tag)
            e["tag_strength"][tag] = strength
            e["whys"][tag] = _why(row, tag)
            if e["price"] is None:
                e["price"] = _val(row, "Price")

    ideas = []
    for sym, e in merged.items():
        best_tag = max(e["tags"], key=lambda t: e["tag_strength"].get(t, 0))
        # combined score: strongest signal + a bonus for matching several screens
        combined = max(e["tag_strength"].values()) + 6 * (len(e["tags"]) - 1)
        ideas.append({
            "symbol": sym, "name": e["name"],
            "tags": sorted(e["tags"], key=lambda t: e["tag_strength"].get(t, 0),
                           reverse=True),
            "held": sym in held, "price": e["price"],
            "why": e["whys"].get(best_tag, ""),
            "score": round(combined, 0),
        })
    ideas.sort(key=lambda x: x["score"], reverse=True)
    return ideas[:top_n]
