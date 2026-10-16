"""Richie Ric - Bargain Hunt (standalone, shareable, read-only).

A password-gated, single-page version of the six-lens screener, meant to be
deployed as its OWN Streamlit app and shared with friends.

Design choices:
- No Trading 212 key, no account data. Only PUBLIC market data is used, so
  there is nothing sensitive on this page.
- No "Run" button. Data is fetched at most once a day (cached) and shown
  read-only. The first viewer each day triggers the fetch; everyone after
  sees the cached result instantly until it expires.
- Reuses screeners.py and ai_summary.py from the main app. Does NOT import
  or touch app.py or the Trading 212 client.

Deploy: on Streamlit Community Cloud, add a second app from the same repo
with main file `bargain_hunt.py`. Give friends the URL and the access word
below. (AI summaries are optional: set DEEPSEEK_API_KEY in that app's
secrets, otherwise it falls back to plain-English summaries built from the
numbers.)
"""

import datetime as dt

import pandas as pd
import streamlit as st

import ai_summary
import screeners

# --------------------------------------------------------------------------
# Simple shared access word, held in code (change this before sharing).
# Low-stakes by design: this page shows only public market data, never any
# account or personal information, so an in-code word is acceptable for a
# private repo. If you ever make the repo public, move this into st.secrets.
# --------------------------------------------------------------------------
PASSWORD = "richie2026"

st.set_page_config(page_title="Bargain Hunt", page_icon="🔍", layout="wide")

st.markdown(
    """
    <style>
      @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
      html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
      h1 { font-size: 1.8rem; font-weight: 700; }
      h3 { font-size: 1.15rem; font-weight: 600; }
      .stDataFrame { font-feature-settings: 'tnum' 1; }
      #MainMenu, footer { visibility: hidden; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------- password gate ----------
def _authed() -> bool:
    if st.session_state.get("authed"):
        return True
    st.title("🔍 Bargain Hunt")
    st.caption("A read-only stock research screener. Enter the access word to continue.")
    pw = st.text_input("Access word", type="password",
                       label_visibility="collapsed",
                       placeholder="Access word")
    if pw:
        if pw == PASSWORD:
            st.session_state["authed"] = True
            st.rerun()
        st.error("That access word isn't right.")
    return False


if not _authed():
    st.stop()


# ---------- data (fetched at most once a day) ----------
@st.cache_data(ttl=86400, persist="disk", show_spinner=False)
def _universe():
    return screeners.get_universe()


@st.cache_data(ttl=86400, persist="disk", show_spinner=False)
def _prices(symbols: tuple):
    return screeners.download_prices(list(symbols))


@st.cache_data(ttl=86400, persist="disk", show_spinner=False)
def _market_data():
    uni = _universe()
    close = _prices(tuple(uni["symbol"]))
    return uni, screeners.price_metrics(close), dt.datetime.now()


def _run_split(screen_fn) -> dict:
    uni, metrics, _ = _market_data()
    out = {}
    for label, tier in (("Large caps", "Large"), ("Mid caps", "Mid")):
        subset = uni[uni["cap"] == tier]
        out[label] = screen_fn(metrics, subset)
    return out


_SCREEN_FNS = {
    "bargains": screeners.screen_bargains,
    "falls": screeners.screen_recent_falls,
    "momentum": screeners.screen_momentum,
    "dip": screeners.screen_dip_uptrend,
    "compounders": screeners.screen_compounders,
    "value": screeners.screen_deep_value,
}


@st.cache_data(ttl=86400, persist="disk", show_spinner=False)
def run_screen(kind: str) -> dict:
    return _run_split(_SCREEN_FNS[kind])


def _yahoo_link(symbol: str) -> str:
    return f"https://finance.yahoo.com/quote/{symbol}"


# ---------- screen definitions (mirrors the main app) ----------
SCREENS = {
    "🛒 Quality on sale": dict(
        kind="bargains",
        blurb=("Large companies at least **15% below their 52-week high** "
               "that are still **profitable**, not expensively priced, and "
               "where analysts still see meaningful upside. The idea: "
               "separate 'quality on sale' from 'falling for a good reason'."),
        cols=["name", "Research", "region", "Sector", "Price",
              "Off 52w high %", "Upside to target %", "Trailing P/E",
              "RSI", "Score"],
        fmt={"Price": "{:,.2f}", "Off 52w high %": "{:+.1f}%",
             "Upside to target %": "{:+.1f}%", "Trailing P/E": "{:.1f}",
             "RSI": "{:.0f}", "Score": "{:.0f}"},
        footnote=("**Score** (0-100) = 50% analyst upside + 25% depth of "
                  "discount + 25% cheapness (P/E). Transparent, not magic. "
                  "High score = worth reading about, not 'buy'."),
    ),
    "📉 Sharpest recent falls": dict(
        kind="falls",
        blurb=("The **sharpest fallers over the past 5 trading days**. Big "
               "fast drops usually have a news story behind them - the point "
               "of this list is to find out *what* happened, then judge "
               "whether the market overreacted."),
        cols=["name", "Research", "region", "Price", "5-day %",
              "Off 52w high %", "RSI", "Oversold?", "Vs 200d avg %"],
        fmt={"Price": "{:,.2f}", "5-day %": "{:+.1f}%",
             "Off 52w high %": "{:+.1f}%", "RSI": "{:.0f}",
             "Vs 200d avg %": "{:+.1f}%"},
        footnote=("'Vs 200d avg' below zero means the fall broke the longer "
                  "trend, not just a bad week. RSI under 30 = fell unusually "
                  "hard and fast."),
    ),
    "🚀 Momentum leaders": dict(
        kind="momentum",
        blurb=("The **strongest performers over the past 6 months** whose "
               "long-term trend is intact (above their 200-day average). "
               "Decades of research show recent winners tend to keep winning "
               "for a few months - the opposite lens to dip-buying."),
        cols=["name", "Research", "region", "Price", "6-month %",
              "1-month %", "Vs 200d avg %", "RSI"],
        fmt={"Price": "{:,.2f}", "6-month %": "{:+.1f}%",
             "1-month %": "{:+.1f}%", "Vs 200d avg %": "{:+.1f}%",
             "RSI": "{:.0f}"},
        footnote=("6-month % excludes the most recent two weeks (standard "
                  "practice - very fresh moves tend to reverse). Momentum's "
                  "known weakness: it falls hardest when the whole market "
                  "turns."),
    ),
    "🎯 Dip in an uptrend": dict(
        kind="dip",
        blurb=("Stocks in a **healthy long-term uptrend** (above their "
               "200-day average and up over 6 months) that have just "
               "**pulled back hard** (RSI under 35). The disciplined version "
               "of buying the dip: the trend filter keeps out falling knives."),
        cols=["name", "Research", "region", "Price", "RSI", "1-month %",
              "6-month %", "Off 52w high %"],
        fmt={"Price": "{:,.2f}", "RSI": "{:.0f}", "1-month %": "{:+.1f}%",
             "6-month %": "{:+.1f}%", "Off 52w high %": "{:+.1f}%"},
        footnote=("RSI under 35 = an unusually fast fall. A dip can always "
                  "deepen - check what news caused it before forming a view."),
    ),
    "🏰 Quality compounders": dict(
        kind="compounders",
        blurb=("The **long-term lens**: businesses with the traits "
               "compounders tend to share - **high return on equity**, "
               "**fat operating margins**, **growing revenue**, and "
               "**manageable debt**. Quality usually isn't cheap; this finds "
               "the engines, you judge the price."),
        cols=["name", "Research", "region", "Sector", "Price", "ROE %",
              "Op margin %", "Rev growth %", "Debt/Equity", "6-month %",
              "Score"],
        fmt={"Price": "{:,.2f}", "ROE %": "{:.0f}%",
             "Op margin %": "{:.0f}%", "Rev growth %": "{:+.0f}%",
             "Debt/Equity": "{:.0f}", "6-month %": "{:+.1f}%",
             "Score": "{:.0f}"},
        footnote=("**Score** (0-100) = 40% return on equity + 30% operating "
                  "margin + 30% revenue growth, each capped. Entry bar: "
                  "ROE > 15%, margins > 12%, growth > 5%, debt/equity < 150."),
    ),
    "💎 Deep value": dict(
        kind="value",
        blurb=("The **Graham lens**: profitable companies priced **cheaply "
               "relative to earnings and free cash flow**, with debt checks "
               "so 'cheap' doesn't mean 'dying'. Buying pound coins for 70p, "
               "if you can work out why they're on sale."),
        cols=["name", "Research", "region", "Sector", "Price", "Fwd P/E",
              "FCF yield %", "Off 52w high %", "Debt/Equity", "Score"],
        fmt={"Price": "{:,.2f}", "Fwd P/E": "{:.1f}",
             "FCF yield %": "{:.1f}%", "Off 52w high %": "{:+.1f}%",
             "Debt/Equity": "{:.0f}", "Score": "{:.0f}"},
        footnote=("**Score** (0-100) = 40% earnings cheapness (forward P/E) "
                  "+ 40% free-cash-flow yield + 20% discount from the "
                  "52-week high. Entry bar: profitable, forward P/E < 14, "
                  "positive FCF, debt/equity < 200. The classic trap: cheap "
                  "for a reason - always find the reason."),
    ),
}


# ---------- page ----------
st.title("🔍 Bargain Hunt")
st.markdown(
    "Six lenses on **~1,300 companies** across the US, UK and Europe "
    "(S&P 500 & MidCap 400, FTSE 100 & 250, EURO STOXX 50), with large caps "
    "and mid caps shown separately. **A word of honesty first:** no screen "
    "predicts winners - multibaggers are only obvious in hindsight, and "
    "recent fallers often keep falling. These screens find *candidates for "
    "your research*, nothing more."
)

choice = st.radio("Choose a lens", list(SCREENS), horizontal=True,
                  label_visibility="collapsed")
cfg = SCREENS[choice]
st.markdown(cfg["blurb"])

try:
    with st.spinner("Loading the latest daily screen..."):
        result = run_screen(cfg["kind"])
        data_ts = _market_data()[2]
except Exception as e:
    st.error(
        "Couldn't load the screen right now. This is usually a temporary "
        "problem reaching the market-data provider - try again in a minute."
    )
    st.caption(f"Technical detail: {type(e).__name__}: {e}")
    st.stop()

for scope, df_scope in result.items():
    st.markdown(f"### {scope}")
    if df_scope is None or df_scope.empty:
        st.info(f"Nothing passed this screen today among {scope.lower()}.")
        continue

    summary, used_ai = ai_summary.summarise(df_scope, cfg["kind"], scope)
    st.markdown(summary)
    st.caption("Written by AI." if used_ai
               else "Auto-generated from the numbers.")

    show = df_scope.rename_axis("Symbol").reset_index()
    show["Research"] = show["Symbol"].map(_yahoo_link)
    cols = [c for c in cfg["cols"] if c in show.columns]
    st.dataframe(
        show[cols].style.format(cfg["fmt"], na_rep="-"),
        use_container_width=True, hide_index=True,
        column_config={
            "name": "Company",
            "region": "Region",
            "Research": st.column_config.LinkColumn(
                "Research", display_text="🔬", width="small"),
        },
    )

st.caption(cfg["footnote"])

st.info(
    "**Remember:** a screen is a shortlist for reading, never a signal to "
    "buy. Click 🔬 to read about a name on Yahoo Finance and check its news. "
    "Any decision is yours to make in your own broker."
)

st.divider()
as_of = data_ts.strftime("%d %b %Y, %H:%M") if isinstance(data_ts, dt.datetime) else "n/a"
st.caption(
    f"**Data as of {as_of}.** Refreshed at most once a day. Company lists "
    "from Wikipedia's index pages (S&P 500 & MidCap 400, FTSE 100 & 250, "
    "EURO STOXX 50); prices and fundamentals from Yahoo Finance (can lag "
    "~15 minutes). Information only, not advice."
)
