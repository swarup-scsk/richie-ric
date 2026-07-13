"""AI summary of screener results.

If ANTHROPIC_API_KEY is set in .env, uses Claude (cheapest model) for a
genuine narrative. Otherwise falls back to a template-based summary built
from the same data. Returns (text, used_ai).
"""

import os

import pandas as pd

_SYSTEM = (
    "You are a careful financial educator writing for a novice investor. "
    "Summarise the screener results in 4-6 short sentences of plain British "
    "English. Mention 2-3 standout names and why they stand out (numbers "
    "included). Point out one risk or caveat. Never tell the reader to buy "
    "or sell; end by reminding them this is information, not advice."
)


def _claude_summary(table_text: str, screen_label: str) -> str | None:
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=key)
        msg = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=500,
            system=_SYSTEM,
            messages=[{
                "role": "user",
                "content": f"Screen: {screen_label}\n\nResults table:\n{table_text}",
            }],
        )
        return msg.content[0].text.strip()
    except Exception:
        return None


def _deepseek_summary(table_text: str, screen_label: str) -> str | None:
    """DeepSeek (OpenAI-compatible API). Set DEEPSEEK_API_KEY in .env;
    optionally DEEPSEEK_MODEL (defaults to deepseek-chat)."""
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        return None
    try:
        import requests
        resp = requests.post(
            "https://api.deepseek.com/chat/completions",
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": "application/json"},
            json={
                "model": os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
                "max_tokens": 500,
                "messages": [
                    {"role": "system", "content": _SYSTEM},
                    {"role": "user",
                     "content": f"Screen: {screen_label}\n\n"
                                f"Results table:\n{table_text}"},
                ],
            },
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


def _fmt(v, suffix=""):
    return f"{v:+.1f}{suffix}" if pd.notna(v) else "n/a"


def _template_bargains(df: pd.DataFrame) -> str:
    top = df.head(3)
    lines = [
        f"{len(df)} large companies passed the checks: each is at least 15% "
        "below its 52-week high yet still profitable and not expensively priced."
    ]
    for sym, r in top.iterrows():
        lines.append(
            f"**{r.get('name', sym)}** ({sym}, {r.get('Sector') or 'n/a'}) is "
            f"{_fmt(r['Off 52w high %'], '%')} from its high; analysts' average "
            f"target implies {_fmt(r.get('Upside to target %'), '%')} upside "
            f"and it trades on a P/E of "
            f"{r['Trailing P/E']:.0f}." if pd.notna(r.get("Trailing P/E"))
            else f"**{r.get('name', sym)}** ({sym}) is "
                 f"{_fmt(r['Off 52w high %'], '%')} from its high."
        )
    lines.append(
        "Caveat: cheap can get cheaper - a low price often reflects a real "
        "problem the market has spotted. Read the news on each name before "
        "forming a view. This is information, not advice."
    )
    return "\n\n".join(lines)


def _template_falls(df: pd.DataFrame) -> str:
    top = df.head(3)
    lines = [
        f"The {len(df)} sharpest fallers among ~650 US, UK and EU large caps "
        "over the past five trading days:"
    ]
    for sym, r in top.iterrows():
        extra = " and is now technically oversold" if r.get("Oversold?") else ""
        lines.append(
            f"**{r.get('name', sym)}** ({sym}) dropped {_fmt(r['5-day %'], '%')} "
            f"this week{extra}."
        )
    lines.append(
        "A sharp fall is a headline, not a verdict - some drops are "
        "overreactions, many are deserved. Check what news caused each move "
        "before drawing conclusions. This is information, not advice."
    )
    return "\n\n".join(lines)


def _template_momentum(df: pd.DataFrame) -> str:
    top = df.head(3)
    lines = [
        f"The {len(df)} strongest large caps by 6-month performance, all "
        "still in healthy long-term uptrends:"
    ]
    for sym, r in top.iterrows():
        lines.append(
            f"**{r.get('name', sym)}** ({sym}) is up "
            f"{_fmt(r['6-month %'], '%')} over six months and trades "
            f"{_fmt(r['Vs 200d avg %'], '%')} above its 200-day average."
        )
    lines.append(
        "Momentum is the best-documented pattern in markets - winners tend "
        "to keep winning for a few months. Its weakness: it reverses hard "
        "and fast when markets turn. This is information, not advice."
    )
    return "\n\n".join(lines)


def _template_dip(df: pd.DataFrame) -> str:
    top = df.head(3)
    lines = [
        f"{len(df)} stocks are in long-term uptrends but have just had a "
        "short, sharp pullback (RSI under 35):"
    ]
    for sym, r in top.iterrows():
        lines.append(
            f"**{r.get('name', sym)}** ({sym}) has an RSI of "
            f"{r['RSI']:.0f} after a {_fmt(r['1-month %'], '%')} month, yet "
            f"is still up {_fmt(r['6-month %'], '%')} over six months."
        )
    lines.append(
        "Buying dips works far better inside intact uptrends than in broken "
        "stocks - but a dip can always deepen, and sometimes the pullback "
        "is the start of the turn. Check the news first. This is "
        "information, not advice."
    )
    return "\n\n".join(lines)


def _template_compounders(df: pd.DataFrame) -> str:
    top = df.head(3)
    lines = [
        f"{len(df)} businesses passed the quality checks: high return on "
        "equity, real operating margins, growing revenue, manageable debt."
    ]
    for sym, r in top.iterrows():
        lines.append(
            f"**{r.get('name', sym)}** ({sym}, {r.get('Sector') or 'n/a'}) "
            f"earns {_fmt(r.get('ROE %'), '%')} on equity with "
            f"{_fmt(r.get('Op margin %'), '%')} operating margins and "
            f"revenue growing {_fmt(r.get('Rev growth %'), '%')}."
        )
    lines.append(
        "Quality usually costs money - none of these are necessarily "
        "cheap, and paying too much for excellence is its own mistake. "
        "This is information, not advice."
    )
    return "\n\n".join(lines)


def _template_value(df: pd.DataFrame) -> str:
    top = df.head(3)
    lines = [
        f"{len(df)} profitable companies are priced cheaply relative to "
        "earnings and free cash flow:"
    ]
    for sym, r in top.iterrows():
        lines.append(
            f"**{r.get('name', sym)}** ({sym}, {r.get('Sector') or 'n/a'}) "
            f"trades on a forward P/E of "
            f"{r['Fwd P/E']:.1f} with a free-cash-flow yield of "
            f"{_fmt(r.get('FCF yield %'), '%')}, "
            f"{_fmt(r.get('Off 52w high %'), '%')} from its 52-week high."
            if pd.notna(r.get("Fwd P/E")) else
            f"**{r.get('name', sym)}** ({sym}) screens as cheap on cash flow."
        )
    lines.append(
        "Cheapness needs a reason - sometimes the market is wrong, often "
        "it isn't. Read why each one is unloved before forming a view. "
        "This is information, not advice."
    )
    return "\n\n".join(lines)


_LABELS = {
    "bargains": "Quality stocks trading well below their highs",
    "falls": "Stocks with the sharpest falls in the past 5 days",
    "momentum": "Stocks with the strongest 6-month momentum, trend intact",
    "dip": "Uptrend stocks with a short-term oversold pullback",
    "compounders": "Long-term quality compounders (high ROE, margins, growth)",
    "value": "Deep value - profitable businesses priced cheaply",
}

_TEMPLATES = {
    "bargains": _template_bargains,
    "falls": _template_falls,
    "momentum": _template_momentum,
    "dip": _template_dip,
    "compounders": _template_compounders,
    "value": _template_value,
}


def summarise(df: pd.DataFrame, kind: str, scope: str = "") -> tuple[str, bool]:
    """kind: one of _LABELS keys; scope: e.g. 'Large caps' / 'Mid caps'.
    Returns (markdown_text, used_real_ai)."""
    if df is None or df.empty:
        return "Nothing passed the screen today.", False

    cols = [c for c in df.columns if c not in ("region",)]
    table_text = df.head(10)[cols].to_string()
    label = _LABELS.get(kind, kind)
    if scope:
        label = f"{label} - {scope}"

    ai = _claude_summary(table_text, label) or _deepseek_summary(table_text, label)
    if ai:
        return ai, True
    return _TEMPLATES.get(kind, _template_falls)(df), False
