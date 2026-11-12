"""Richie Ric - Trading 212 portfolio dashboard with Yahoo Finance research.

Designed for a novice investor: plain-English summaries first, jargon
explained in tooltips, and gentle guidance. Read-only by construction:
the T212 client has no write endpoints and the API key is read-only.
All trading decisions are made manually in the Trading 212 app.

Run:  python -m streamlit run app.py
"""

import datetime as dt
import random
import time

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

import ai_summary
import screeners
import t212_client as t212
import plan_page
import proposals_page
import today_page
import yahoo_data as yd

st.set_page_config(page_title="Richie Ric | My Portfolio", page_icon="📊", layout="wide")

GREEN = "#0f9d58"
RED = "#d93025"
ACCENT = "#00C389"

# Banking-grade look: Inter typeface, calm type scale, white cards on a
# soft grey canvas, one mint accent, tabular numerals for figures.
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

/* typography - applied to text elements only (keeps icon fonts intact) */
html, body {font-family: 'Inter', -apple-system, 'Segoe UI', sans-serif;}
p, li, label, input, textarea, td, th,
h1, h2, h3, h4, h5, h6,
[data-testid="stMetricValue"], [data-testid="stMetricLabel"],
[data-testid="stMarkdownContainer"] {
  font-family: 'Inter', -apple-system, 'Segoe UI', sans-serif !important;
}

/* calm, compact type scale */
h1 {font-size: 1.8rem !important; font-weight: 700 !important; letter-spacing: -0.02em !important;}
h2 {font-size: 1.3rem !important; font-weight: 700 !important; letter-spacing: -0.015em !important;}
h3 {font-size: 1.08rem !important; font-weight: 600 !important;}
h4 {font-size: 0.98rem !important; font-weight: 600 !important;}
p, li {font-size: 0.92rem; line-height: 1.6;}
[data-testid="stCaptionContainer"] p {font-size: 0.78rem; color: #6B7280;}

/* layout - generous top padding so nothing hides under the host toolbar */
.block-container {padding-top: 3.4rem; padding-bottom: 3rem; max-width: 1150px;}

/* KPI metrics as cards, with aligned (tabular) figures */
div[data-testid="stMetric"] {
  background: #FFFFFF;
  border: 1px solid #EAECEF;
  border-radius: 14px;
  padding: 14px 18px;
  box-shadow: 0 1px 3px rgba(20,23,28,.05);
}
div[data-testid="stMetric"] [data-testid="stMetricValue"] {
  font-size: 1.5rem !important;
  font-weight: 700;
  font-feature-settings: 'tnum' 1;
  letter-spacing: -0.01em;
}
div[data-testid="stMetric"] [data-testid="stMetricLabel"] {
  color: #6B7280;
  font-size: 0.8rem;
}

/* horizontal radios (nav + lens pickers) as compact pills, one row */
div[role="radiogroup"] {gap: .3rem; row-gap: .4rem; flex-wrap: wrap;}
div[role="radiogroup"] > label {
  background: #FFFFFF;
  border: 1px solid #EAECEF;
  border-radius: 999px;
  padding: 5px 13px;
  box-shadow: 0 1px 2px rgba(20,23,28,.04);
  transition: all .15s ease;
}
div[role="radiogroup"] > label p {font-size: 0.85rem !important; font-weight: 500;}
div[role="radiogroup"] > label:hover {border-color: #00C389;}
div[role="radiogroup"] > label:has(input:checked) {
  background: #E6FAF3;
  border-color: #00C389;
}
div[role="radiogroup"] > label:has(input:checked) p {font-weight: 600;}
div[role="radiogroup"] > label > div:first-child {display: none;}

/* buttons */
.stButton > button, .stLinkButton > a {
  border-radius: 999px;
  font-weight: 600;
  font-size: 0.9rem;
}

/* tables: soft cards + tabular numerals so columns of figures align */
div[data-testid="stDataFrame"] {
  border: 1px solid #EAECEF;
  border-radius: 14px;
  background: #FFFFFF;
  box-shadow: 0 1px 3px rgba(20,23,28,.04);
  font-feature-settings: 'tnum' 1;
}

/* expanders */
details[data-testid="stExpander"] {
  border: 1px solid #EAECEF;
  border-radius: 14px;
  background: #FFFFFF;
}

/* alerts softened */
div[data-testid="stAlert"] {border-radius: 14px;}
div[data-testid="stAlert"] p {font-size: 0.88rem;}

/* sidebar */
section[data-testid="stSidebar"] {background: #FFFFFF; border-right: 1px solid #EAECEF;}
section[data-testid="stSidebar"] p, section[data-testid="stSidebar"] li {font-size: 0.85rem;}
</style>
""", unsafe_allow_html=True)

# chart palette: mint-led, muted companions
px.defaults.color_discrete_sequence = [
    "#00C389", "#5B8DEF", "#F6C750", "#EF6D6D",
    "#8A6FE8", "#3EC1D3", "#F09A5C", "#9AA5B1",
]

PAGE_WELCOME = "🏠 Welcome"
PAGE_TODAY = "🎯 Today"
PAGE_PROPOSALS = "📥 Proposals"
PAGE_PLAN = "📋 My Plan"
PAGE_PORTFOLIO = "📈 My Portfolio"
PAGE_DIVERSIFY = "🧩 Diversification"
PAGE_RESEARCH = "🔬 Research a Stock"
PAGE_HUNT = "🔍 Bargain Hunt"
PAGE_INCOME = "💰 Income & History"
PAGES = [PAGE_WELCOME, PAGE_TODAY, PAGE_PLAN, PAGE_PORTFOLIO, PAGE_DIVERSIFY, PAGE_RESEARCH,
         PAGE_HUNT, PAGE_INCOME]

# v1.1 (behind a toggle): Research + Bargain Hunt merge into one Explore tab.
PAGE_EXPLORE = "🔭 Explore"
# v1.1 IA: 3 tabs. Diversification + Income fold under Portfolio; Research +
# Bargain Hunt fold under Explore; Welcome folds into the connect gate.
PAGES_V11 = [PAGE_TODAY, PAGE_PLAN, PAGE_PORTFOLIO, PAGE_EXPLORE]

# A short pause before the numbers: this app is for patient, informed
# decisions, not impulse trading. Shown once per browser session.
GROUNDING_QUOTES = [
    {
        "words": "The most important quality for an investor is temperament, not intellect.",
        "author": "Warren Buffett",
        "reflection": "Take your time. A calm decision is usually a better decision.",
    },
    {
        "words": "Know what you own, and know why you own it.",
        "author": "Peter Lynch",
        "reflection": "Use the app to understand the facts before you act elsewhere.",
    },
    {
        "words": "The four most dangerous words in investing are: ‘This time it’s different.’",
        "author": "John Templeton",
        "reflection": "Be curious about a story, but keep a healthy respect for risk.",
    },
    {
        "words": "The individual investor should act consistently as an investor and not as a speculator.",
        "author": "Benjamin Graham",
        "reflection": "Focus on what you own, its value, and the long term—not the noise of today.",
    },
]

# Curated list shown as "Most held on Trading 212" (no public API for this;
# edit freely - name: Yahoo symbol).
MOST_HELD = [
    ("NVIDIA", "NVDA"), ("Tesla", "TSLA"), ("Apple", "AAPL"),
    ("Microsoft", "MSFT"), ("Amazon", "AMZN"), ("Meta Platforms", "META"),
    ("Alphabet (Google)", "GOOGL"), ("AMD", "AMD"), ("Palantir", "PLTR"),
    ("Coca-Cola", "KO"), ("Berkshire Hathaway", "BRK-B"),
    ("Eli Lilly", "LLY"), ("Netflix", "NFLX"), ("Visa", "V"),
    ("JPMorgan Chase", "JPM"), ("McDonald's", "MCD"), ("Intel", "INTC"),
    ("Realty Income", "O"),
    ("Rolls-Royce", "RR.L"), ("Lloyds Banking Group", "LLOY.L"),
    ("BP", "BP.L"), ("Shell", "SHEL.L"), ("AstraZeneca", "AZN.L"),
    ("Vodafone", "VOD.L"), ("Legal & General", "LGEN.L"),
]


def research_link(symbol: str) -> str:
    return f"?symbol={symbol}"


# Deep-link handling: ?symbol=XXX opens Research with that stock loaded.
if "symbol" in st.query_params:
    st.session_state["research_symbol"] = st.query_params["symbol"]
    st.session_state["page"] = PAGE_RESEARCH
    st.query_params.clear()

if "page" not in st.session_state:
    st.session_state["page"] = PAGE_WELCOME

# v1.1 is the default layout. URL ?v=1.0 opts back into the classic layout
# once; after that the sidebar toggle rules.
if "v11" not in st.session_state:
    st.session_state["v11"] = st.query_params.get("v") != "1.0"

if "grounding_quote" not in st.session_state:
    st.session_state["grounding_quote"] = random.choice(GROUNDING_QUOTES)


@st.dialog("A quick investing reminder")
def show_grounding_quote():
    quote = st.session_state["grounding_quote"]
    st.markdown(f"> {quote['words']}")
    st.caption(f"— {quote['author']}")
    st.info(quote["reflection"])
    if st.button("Continue calmly", type="primary"):
        st.session_state["grounding_quote_seen"] = True
        st.rerun()


if not st.session_state.get("grounding_quote_seen", False):
    st.session_state["grounding_quote_seen"] = True   # fire once per session
    show_grounding_quote()


# ---------- cached data access ----------
# T212 functions take credentials as arguments so st.cache_data keys every
# entry per user - two people using this app can never see each other's data.

# Account data: memory-only (privacy), short-ish TTLs.
# Public market data: long TTLs + persist="disk" so it survives restarts.
# The sidebar refresh button clears everything on demand.

@st.cache_data(ttl=55, show_spinner=False)
def positions(key, secret, env):
    return t212.get_positions(key, secret, env)


@st.cache_data(ttl=55, show_spinner=False)
def cash(key, secret, env):
    return t212.get_account_cash(key, secret, env)


@st.cache_data(ttl=3600, show_spinner=False)
def dividends(key, secret, env):
    return t212.get_dividends(key, secret, env)


@st.cache_data(ttl=3600, show_spinner=False)
def order_history(key, secret, env):
    return t212.get_order_history(key, secret, env)


@st.cache_data(ttl=3600, show_spinner=False)
def transactions(key, secret, env):
    return t212.get_transactions(key, secret, env)


@st.cache_data(ttl=86400, show_spinner=False)
def instrument_lookup(key, secret, env) -> dict:
    try:
        return {
            i["ticker"]: {
                "name": i.get("name") or i.get("shortName") or i["ticker"],
                "currency": i.get("currencyCode"),
            }
            for i in t212.get_instruments(key, secret, env)
        }
    except Exception:
        return {}


@st.cache_data(ttl=60, show_spinner=False)
def quote(symbol: str):
    return yd.get_quote(symbol)


@st.cache_data(ttl=86400, persist="disk", show_spinner=False)
def profile(symbol: str):
    return yd.get_profile(symbol)


@st.cache_data(ttl=3600, persist="disk", show_spinner=False)
def history(symbol: str, period: str):
    return yd.get_history(symbol, period)


@st.cache_data(ttl=1800, show_spinner=False)
def news(symbol: str):
    return yd.get_news(symbol)


@st.cache_data(ttl=604800, persist="disk", show_spinner=False)
def universe(version: int = 3):
    # version arg busts older cached universes that lack the cap column
    return screeners.get_universe()


@st.cache_data(ttl=3600, persist="disk", show_spinner=False)
def universe_prices(symbols: tuple):
    return screeners.download_prices(list(symbols))


@st.cache_data(ttl=3600, show_spinner=False)
def market_data():
    """Universe + price metrics + fetch timestamp (cached for 1 hour)."""
    uni = universe()
    close = universe_prices(tuple(uni["symbol"]))
    return uni, screeners.price_metrics(close), dt.datetime.now()


def _run_split(screen_fn) -> dict:
    """Run a screen separately for large caps and mid caps."""
    uni, metrics, _ = market_data()
    out = {}
    for label, tier in (("Large caps", "Large"), ("Mid caps", "Mid")):
        subset = uni[uni["cap"] == tier]
        out[label] = screen_fn(metrics, subset)
    return out


@st.cache_data(ttl=3600, show_spinner=False)
def run_bargain_screen():
    return _run_split(screeners.screen_bargains)


@st.cache_data(ttl=3600, show_spinner=False)
def run_compounders_screen():
    return _run_split(screeners.screen_compounders)


@st.cache_data(ttl=3600, show_spinner=False)
def run_value_screen():
    return _run_split(screeners.screen_deep_value)


def run_falls_screen():
    return _run_split(screeners.screen_recent_falls)


def run_momentum_screen():
    return _run_split(screeners.screen_momentum)


def run_dip_screen():
    return _run_split(screeners.screen_dip_uptrend)


# ---------- connection gate ----------
# Credentials live in this browser session only. .env acts as a
# local-development fallback so the owner's copy auto-connects.

T212_SETTINGS_URL = "https://app.trading212.com/settings/api"
T212_KEY_GUIDE_URL = ("https://helpcentre.trading212.com/hc/en-us/articles/"
                      "14584770928157-Trading-212-API-key")

show_gate = st.session_state.get("show_gate", False)

if "t212_key" not in st.session_state and t212.ENV_KEY and not show_gate:
    st.session_state["t212_key"] = t212.ENV_KEY
    st.session_state["t212_secret"] = t212.ENV_SECRET
    st.session_state["t212_env"] = t212.ENV_ENVIRONMENT

if "t212_key" not in st.session_state or show_gate:
    st.markdown(
        "# Richie Ric\n"
        "#### Your Trading 212 portfolio, explained in plain English.\n\n"
        "Connect with a **read-only** key: this app can look, never trade. "
        "Your key stays in this browser session only - never saved, logged "
        "or shared."
    )
    st.markdown(
        f"**Need a key?** [Open Trading 212 API settings ↗]({T212_SETTINGS_URL}) "
        f"and create one with read permissions only "
        f"([60-second guide ↗]({T212_KEY_GUIDE_URL}))."
    )
    with st.form("connect"):
        in_key = st.text_input("API key", type="password")
        in_secret = st.text_input("API secret (if you were given one)",
                                  type="password")
        in_env = st.radio("Account", ["Real account", "Practice account"],
                          horizontal=True)
        submitted = st.form_submit_button("Connect →", type="primary")
    if submitted:
        env = "live" if in_env == "Real account" else "demo"
        if not in_key.strip():
            st.error("Please paste your API key.")
        else:
            try:
                with st.spinner("Checking the connection..."):
                    t212.verify_connection(in_key.strip(),
                                           in_secret.strip(), env)
                st.session_state["t212_key"] = in_key.strip()
                st.session_state["t212_secret"] = in_secret.strip()
                st.session_state["t212_env"] = env
                st.session_state["show_gate"] = False
                st.rerun()
            except Exception:
                st.error(
                    "That didn't work. Usual causes: the key belongs to the "
                    "other account type (Real vs Practice), a read "
                    "permission wasn't ticked, or a typo. Keys only work "
                    "for Invest and Stocks ISA accounts."
                )
    if "t212_key" in st.session_state:
        def _cancel_gate():
            st.session_state["show_gate"] = False
        st.button("← Back (keep my current connection)", on_click=_cancel_gate)
    st.caption(
        "Information, not financial advice. No code in this app can buy, "
        "sell or move money."
    )
    st.stop()

KEY = st.session_state["t212_key"]
SECRET = st.session_state.get("t212_secret", "")
ENV = st.session_state.get("t212_env", "live")


# ---------- sidebar ----------

st.sidebar.title("Richie Ric")
if ENV == "live":
    st.sidebar.warning("Connected to your REAL account (view-only, nothing "
                       "here can buy or sell).")
else:
    st.sidebar.info("Connected to your PRACTICE account.")

if st.sidebar.button("🔄 Get the latest data"):
    st.cache_data.clear()
    st.rerun()

# Auto-refresh: a tiny fragment re-runs the whole app every 60s while the
# toggle is on. Caches (55-60s) keep Trading 212 and Yahoo calls in limits.
auto = st.sidebar.toggle("⏱️ Auto-refresh every 60s", key="auto_refresh")
st.session_state["_last_full_run"] = time.time()
if auto and hasattr(st, "fragment"):
    @st.fragment(run_every=60)
    def _auto_tick():
        if time.time() - st.session_state.get("_last_full_run", 0) >= 55:
            st.rerun()
    _auto_tick()
    st.sidebar.caption(f"Last refresh {dt.datetime.now():%H:%M:%S}")
elif auto:
    st.sidebar.caption("Auto-refresh needs Streamlit 1.37 or newer: run "
                       "pip install -U streamlit.")

st.sidebar.toggle("✨ v1.1 layout", key="v11",
                  help="The current layout. Toggle off for the classic v1.0 "
                       "layout.")

if st.sidebar.button("🔑 Configure key"):
    st.session_state["show_gate"] = True
    st.rerun()

with st.sidebar.expander("📖 What do the words mean?"):
    st.markdown(
        """
- **Position / holding**: a stock or fund you own.
- **Avg buy price**: the average price you paid per share.
- **Gain/Loss (unrealised)**: how much you'd make or lose if you sold
  today. "Unrealised" = only on paper until you sell.
- **P/E ratio**: price compared to yearly profit. Higher can mean
  investors expect growth, or that it's expensive.
- **RSI**: a 0-100 gauge of recent momentum. Below 30 = "oversold"
  (fell hard and fast), above 70 = "overbought".
- **52-week high/low**: the price extremes of the past year.
- **Dividend**: a cash payment some companies make to shareholders.
- **ETF / fund**: one product holding many companies at once.
- **Diversification**: not putting all your eggs in one basket.
- **Analyst target**: where professional analysts think the price is
  heading in ~a year. Opinion, not fact.
"""
    )

st.sidebar.caption(
    "This dashboard can only look, never trade. Buying and selling always "
    "happens in your Trading 212 app."
)
show_diag = st.sidebar.checkbox("🔧 Diagnostics (advanced)", value=False)


# ---------- load core data ----------

def _friendly_stop(e: Exception):
    """Turn common failures into plain-English guidance, then halt."""
    status = getattr(getattr(e, "response", None), "status_code", None)
    if status in (401, 403):
        st.error(
            "Trading 212 no longer accepts this key - it may have been "
            "revoked, expired, or belongs to the other account type "
            "(Real vs Practice)."
        )
        def _reconfigure():
            st.session_state["show_gate"] = True
        st.button("🔑 Configure key", type="primary", on_click=_reconfigure)
    elif isinstance(e, (requests.exceptions.ConnectionError,
                        requests.exceptions.Timeout)):
        st.error(
            "Can't reach Trading 212. Check your internet connection - "
            "on a slow connection this can also be a timeout, in which "
            "case trying again usually works."
        )
        st.button("Try again", type="primary")  # any click reruns the app
    else:
        st.error(
            "Something unexpected went wrong talking to Trading 212. This "
            "usually fixes itself within a minute. Technical detail: "
            f"{type(e).__name__}: {e}"
        )
        st.button("Try again", type="primary")
    st.stop()


with st.spinner("Fetching your portfolio from Trading 212..."):
    try:
        pos_raw = positions(KEY, SECRET, ENV)
        cash_raw = cash(KEY, SECRET, ENV)
    except Exception as e:
        _friendly_stop(e)

lookup = instrument_lookup(KEY, SECRET, ENV)


def enrich_positions(pos: list) -> pd.DataFrame:
    """Handles both the current live API schema (nested instrument +
    walletImpact) and the older flat schema."""
    rows = []
    for p in pos:
        inst = p.get("instrument") or {}
        t = inst.get("ticker") or p.get("ticker", "")
        meta = lookup.get(t, {})
        name = inst.get("name") or meta.get("name", t)
        ccy = inst.get("currency") or meta.get("currency")
        ysym = yd.map_ticker(t, ccy)
        q = quote(ysym) if ysym else {}
        last = q.get("last_price")
        prev = q.get("previous_close")
        day_pct = ((last - prev) / prev * 100) if last and prev else None
        qty = p.get("quantity") or 0
        cur = p.get("currentPrice") or last or 0
        avg = p.get("averagePricePaid") or p.get("averagePrice") or 0
        wi = p.get("walletImpact") or {}
        value = wi.get("currentValue")
        if value is None:
            value = qty * cur
        cost = wi.get("totalCost")
        pnl = wi.get("unrealizedProfitLoss", p.get("ppl"))
        pnl_pct = (pnl / cost * 100) if pnl is not None and cost else None
        rows.append({
            "Name": name,
            "Yahoo": ysym or "unmapped",
            "T212 ticker": t,
            "Shares": qty,
            "Avg buy price": avg,
            "Price now": cur,
            "Today": day_pct,
            "Worth now": value,
            "You paid": cost,
            "Gain/Loss": pnl,
            "Gain/Loss %": pnl_pct,
            "CCY": ccy or q.get("currency"),
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("Worth now", ascending=False).reset_index(drop=True)
    return df


@st.cache_data(ttl=300, show_spinner="Updating prices...")
def load_positions_df(key, secret, env):
    """Enriched holdings, cached per session (5 min) so moving between pages
    does not re-fetch prices every time. 'Get the latest data' clears it, and
    auto-refresh / the 5-min TTL keep it current."""
    return enrich_positions(positions(key, secret, env))


df_pos = load_positions_df(KEY, SECRET, ENV)

if show_diag:
    st.markdown("### 🔧 Diagnostics (raw API responses)")
    st.markdown("**First raw position object:**")
    st.json(pos_raw[0] if pos_raw else {})
    st.markdown("**Raw account summary / cash object:**")
    st.json(cash_raw or {})
    st.markdown(f"**Instrument lookup entries:** {len(lookup)}")


# ---------- shared numbers ----------

free = cash_raw.get("availableToTrade", cash_raw.get("free"))
reserved = cash_raw.get("reservedForOrders") or 0
pies_cash = cash_raw.get("inPies") or 0

if not df_pos.empty and df_pos["You paid"].notna().any():
    invested = df_pos["You paid"].sum()
    ppl = df_pos["Gain/Loss"].sum()
    port_value = df_pos["Worth now"].sum()
else:
    invested = cash_raw.get("invested")
    ppl = cash_raw.get("ppl")
    port_value = df_pos["Worth now"].sum() if not df_pos.empty else 0

total = cash_raw.get("total")
if total is None and free is not None:
    total = free + reserved + pies_cash + (port_value or 0)

ppl_pct = (ppl / invested * 100) if ppl is not None and invested else None


# ---------- navigation ----------

v11 = bool(st.session_state.get("v11"))
nav_pages = PAGES_V11 if v11 else PAGES
# keep deep-linked Research/Hunt reachable under Explore in v1.1
if v11 and st.session_state.get("page") in (PAGE_RESEARCH, PAGE_HUNT):
    st.session_state["page"] = PAGE_EXPLORE
if v11 and st.session_state.get("page") in (PAGE_DIVERSIFY, PAGE_INCOME):
    st.session_state["page"] = PAGE_PORTFOLIO
# Proposals now live inside My Plan
if st.session_state.get("page") == PAGE_PROPOSALS:
    st.session_state["page"] = PAGE_PLAN
if st.session_state.get("page") not in nav_pages:
    st.session_state["page"] = PAGE_TODAY if v11 else PAGE_WELCOME
_n_props = proposals_page.pending_count()
page = st.radio("Navigation", nav_pages, horizontal=True,
                label_visibility="collapsed", key="page",
                format_func=lambda p: (f"{p} ({_n_props})"
                                       if p == PAGE_PLAN and _n_props else p))
st.divider()

# v1.1 sub-tabs route to the existing page blocks (no duplicate logic)
if v11 and page == PAGE_PORTFOLIO:
    _psub = st.radio("Portfolio", ["Holdings", "Diversification",
                                   "Income & history"],
                     horizontal=True, key="pf_sub")
    page = (PAGE_DIVERSIFY if _psub == "Diversification"
            else PAGE_INCOME if _psub == "Income & history" else PAGE_PORTFOLIO)
elif v11 and page == PAGE_EXPLORE:
    _sub = st.radio("Explore", ["🔬 Research a stock", "🔍 Bargain Hunt"],
                    horizontal=True, key="explore_sub")
    page = PAGE_RESEARCH if _sub.startswith("🔬") else PAGE_HUNT


# ---------- Page: Welcome ----------

if page == PAGE_WELCOME:
    st.markdown(
        "# Welcome to Richie Ric\n"
        "#### Your Trading 212 portfolio, explained in plain English."
    )

    st.markdown("### Security")
    s1, s2 = st.columns(2)
    with s1:
        st.markdown(
            "**Looks, never touches.** Connects with a read-only key - "
            "nothing here can trade or move money.\n\n"
            "**Never stored.** Your key isn't saved, logged or shared. "
            "Revoke it in Trading 212 any time."
        )
    with s2:
        st.markdown(
            "**Private from AI.** Summaries use public market data only - "
            "never your holdings.\n\n"
            "**Encrypted in transit.** HTTPS everywhere, and no database "
            "behind it."
        )

    st.markdown("### What's inside")
    st.markdown(
        "**🎯 Today** - alerts against your plan: stops, buy zones, "
        "concentration and upcoming results.\n\n"
        "**📈 My Portfolio** - what you own, what you paid, how it's doing.\n\n"
        "**🧩 Diversification** - your money by holding, industry, and "
        "stocks vs funds.\n\n"
        "**🔬 Research a Stock** - price history, fundamentals, analyst "
        "views and news for any ticker.\n\n"
        "**🔍 Bargain Hunt** - six evidence-based screens across ~1,300 "
        "US, UK and EU companies (large and mid caps), each with an AI "
        "summary.\n\n"
        "**💰 Income & History** - dividends, past orders, cash in and out."
    )

    st.markdown("### Get started")
    st.markdown(
        f"1. Create a **read-only** API key in "
        f"[Trading 212 settings ↗]({T212_SETTINGS_URL}) "
        f"([guide ↗]({T212_KEY_GUIDE_URL})).\n"
        "2. **Configure your key** - paste it on the connect screen "
        "(open it any time via *🔑 Configure key* in the sidebar).\n"
        "3. Start with My Portfolio - the sidebar glossary explains any "
        "unfamiliar term."
    )

    st.caption(
        "Information, not financial advice. Prices can lag ~15 minutes. "
        "All decisions happen in your Trading 212 app."
    )

    def _go_portfolio():
        st.session_state["page"] = PAGE_PORTFOLIO

    st.button("See my portfolio →", type="primary", on_click=_go_portfolio)


# ---------- Page: Today ----------

elif page == PAGE_PLAN:
    plan_page.render(df_pos, total, quote)

elif page == PAGE_TODAY:
    if v11:
        import today_v11
        today_v11.render(df_pos, total, free, quote, research_link, profile)
    else:
        today_page.render(df_pos, total, free, quote, research_link, profile)


# ---------- Page: My Portfolio ----------

elif page == PAGE_PORTFOLIO:
    if invested is not None and ppl is not None and ppl_pct is not None:
        direction = "up" if ppl >= 0 else "down"
        st.markdown(
            f"### You've put **£{invested:,.0f}** into investments. "
            f"They're now worth **£{(port_value or 0):,.0f}** - "
            f"you're {direction} **£{abs(ppl):,.2f}** ({ppl_pct:+.1f}%)."
        )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "Everything you have here", f"£{total:,.2f}" if total is not None else "n/a",
        help="Your investments at today's value, plus cash sitting in the account.",
    )
    c2.metric(
        "Invested", f"£{invested:,.2f}" if invested is not None else "n/a",
        help="What you actually paid for the investments you currently hold.",
    )
    c3.metric(
        "Cash not yet invested", f"£{free:,.2f}" if free is not None else "n/a",
        help="Money in your account that isn't invested in anything yet.",
    )
    c4.metric(
        "Gain/Loss so far", f"£{ppl:,.2f}" if ppl is not None else "n/a",
        delta=f"{ppl_pct:+.2f}%" if ppl_pct is not None else None,
        help="How much you'd gain or lose if you sold everything today. "
             "It's only 'real' when you sell.",
    )

    if df_pos.empty:
        st.info("You don't own any investments yet. Once you buy something in "
                "Trading 212, it will show up here.")
    else:
        movers = df_pos.dropna(subset=["Today"])
        if len(movers) >= 2:
            best = movers.loc[movers["Today"].idxmax()]
            worst = movers.loc[movers["Today"].idxmin()]
            m1, m2 = st.columns(2)
            m1.success(f"**Best today:** [{best['Name']}]"
                       f"({research_link(best['Yahoo'])}) {best['Today']:+.2f}%")
            m2.error(f"**Weakest today:** [{worst['Name']}]"
                     f"({research_link(worst['Yahoo'])}) {worst['Today']:+.2f}%")

        st.markdown("#### Everything you own, biggest first")
        st.caption("Click 🔬 on any row to research that investment.")

        table = df_pos.copy()
        table["Research"] = table["Yahoo"].map(
            lambda s: research_link(s) if s != "unmapped" else None)

        # Analyst target (in each instrument's own currency, matching
        # 'Price now' and 'Avg buy price') -> two upside views.
        with st.spinner("Adding analyst upside..."):
            targets = table["Yahoo"].map(
                lambda s: profile(s).get("targetMeanPrice")
                if s != "unmapped" else None)
        table["Upside %"] = [((t - p) / p * 100) if t and p else None
                             for t, p in zip(targets, table["Price now"])]
        table["Upside vs buy %"] = [((t - b) / b * 100) if t and b else None
                                    for t, b in zip(targets, table["Avg buy price"])]

        display_cols = ["Name", "Research", "Shares", "Avg buy price",
                        "Price now", "Today", "Worth now", "You paid",
                        "Gain/Loss", "Gain/Loss %", "Upside %",
                        "Upside vs buy %"]
        table = table[display_cols]

        def colour_pnl(v):
            if pd.isna(v):
                return ""
            return f"color: {GREEN}" if v >= 0 else f"color: {RED}"

        st.dataframe(
            table.style.format({
                "Shares": "{:,.4f}", "Avg buy price": "{:,.2f}",
                "Price now": "{:,.2f}", "Today": "{:+.2f}%",
                "Worth now": "£{:,.2f}", "You paid": "£{:,.2f}",
                "Gain/Loss": "£{:+,.2f}", "Gain/Loss %": "{:+.1f}%",
                "Upside %": "{:+.1f}%", "Upside vs buy %": "{:+.1f}%",
            }, na_rep="-")
            .map(colour_pnl, subset=["Today", "Gain/Loss", "Gain/Loss %",
                                     "Upside %", "Upside vs buy %"]),
            use_container_width=True, hide_index=True,
            column_config={
                "Research": st.column_config.LinkColumn(
                    "Research", display_text="🔬", width="small",
                    help="Open this investment in the Research page"),
            },
        )
        st.caption(
            "'Worth now', 'You paid' and 'Gain/Loss' are in pounds. 'Price "
            "now' is in each investment's own currency (e.g. dollars for US "
            "stocks). 'Today' uses Yahoo prices, which can lag a little."
        )

        with st.expander("Advanced: tickers and identifiers"):
            st.dataframe(df_pos[["Name", "T212 ticker", "Yahoo", "CCY"]],
                         use_container_width=True, hide_index=True)


# ---------- Page: Diversification ----------

elif page == PAGE_DIVERSIFY:
    if df_pos.empty:
        st.info("Nothing to analyse yet - buy your first investment in "
                "Trading 212 and come back.")
    else:
        st.markdown(
            "### Are your eggs in too few baskets?\n"
            "Spreading money across companies, industries and countries "
            "means one bad story hurts you less."
        )
        FUND_HINTS = ("ishares", "vanguard", "invesco", "wisdomtree",
                      "global x", "franklin", "xtrackers", "spdr", "amundi",
                      "lyxor", "etf", "(acc)", "(dist)", "msci", "ftse",
                      "s&p 500", "all-world", "index")

        def looks_like_fund(name: str, pr: dict) -> bool:
            if (pr.get("quoteType") or "").upper() in ("ETF", "MUTUALFUND"):
                return True
            n = (name or "").lower()
            return any(h in n for h in FUND_HINTS)

        with st.spinner("Checking what's inside your investments..."):
            alloc = df_pos.copy()
            sectors, countries, kinds = [], [], []
            for _, r in alloc.iterrows():
                pr = profile(r["Yahoo"]) if r["Yahoo"] != "unmapped" else {}
                is_fund = looks_like_fund(r["Name"], pr)
                kinds.append("Funds (ETFs)" if is_fund else "Individual stocks")
                sectors.append("Funds (ETFs)" if is_fund
                               else (pr.get("sector") or "Unknown"))
                countries.append(pr.get("country") or
                                 ("Various (fund)" if is_fund else "Unknown"))
            alloc["Sector"] = sectors
            alloc["Country"] = countries
            alloc["Type"] = kinds

        weights = alloc["Worth now"] / alloc["Worth now"].sum() * 100
        top_w = weights.max()
        top_name = alloc.loc[weights.idxmax(), "Name"]
        if top_w > 30:
            st.warning(
                f"**{top_name}** makes up **{top_w:.0f}%** of your portfolio. "
                "That's a lot riding on one investment. Not advice - just "
                "worth being aware of."
            )
        elif top_w > 15:
            st.info(f"Your biggest holding, **{top_name}**, is {top_w:.0f}% "
                    f"of your portfolio.")

        st.markdown("#### What your money is in")
        bar = alloc[["Name", "Worth now"]].sort_values("Worth now")
        fig = px.bar(bar, x="Worth now", y="Name", orientation="h",
                     labels={"Worth now": "Value (£)", "Name": ""})
        fig.update_layout(height=max(300, 28 * len(bar) + 80),
                          margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, use_container_width=True)

        col1, col2 = st.columns(2)
        with col1:
            fig = px.pie(alloc, values="Worth now", names="Type",
                         title="Stocks vs funds", hole=0.45)
            st.plotly_chart(fig, use_container_width=True)
            st.caption("Funds already contain many companies, so they "
                       "diversify you automatically.")
        with col2:
            fig = px.pie(alloc, values="Worth now", names="Sector",
                         title="By industry", hole=0.45)
            st.plotly_chart(fig, use_container_width=True)
            st.caption("If one industry dominates, your portfolio rises and "
                       "falls with that industry's fortunes.")


# ---------- Page: Research a Stock ----------

elif page == PAGE_RESEARCH:
    st.markdown(
        "### Look up any stock or fund\n"
        "Check one of your own holdings, or something you're thinking of buying."
    )

    name_to_sym = {}
    if not df_pos.empty:
        for _, r in df_pos.iterrows():
            if r["Yahoo"] != "unmapped":
                name_to_sym[r["Name"]] = r["Yahoo"]

    preset = st.session_state.pop("research_symbol", "")

    col_a, col_b = st.columns(2)
    with col_a:
        pick_name = st.selectbox("One of your holdings",
                                 ["(choose)"] + sorted(name_to_sym))
    with col_b:
        manual = st.text_input(
            "...or type a symbol", value=preset,
            placeholder="e.g. AAPL for Apple, VOD.L for Vodafone",
            help="US stocks are just the ticker (AAPL). London-listed ones "
                 "end in .L (VOD.L).",
        )

    symbol = manual.strip().upper() or (
        name_to_sym.get(pick_name, "") if pick_name != "(choose)" else "")

    if not symbol:
        st.info("Pick a holding or type a symbol to see its story.")
    else:
        with st.spinner(f"Gathering the numbers for {symbol}..."):
            pr = profile(symbol)
            q = quote(symbol)
        head_l, head_r = st.columns([3, 1])
        head_l.subheader(pr.get("longName") or symbol)
        head_r.link_button("View on Yahoo Finance ↗",
                           f"https://finance.yahoo.com/quote/{symbol}")

        c1, c2, c3, c4, c5 = st.columns(5)
        last, prev = q.get("last_price"), q.get("previous_close")
        c1.metric(
            "Price now",
            f"{last:,.2f} {q.get('currency') or ''}" if last else "n/a",
            delta=f"{(last - prev) / prev * 100:+.2f}% today" if last and prev else None,
        )
        c2.metric(
            "P/E ratio",
            f"{pr['trailingPE']:.1f}" if pr.get("trailingPE") else "n/a",
            help="Price compared to yearly profit. Rough guide: under ~15 is "
                 "cheap-ish, over ~30 means high expectations. Compare "
                 "within the same industry.",
        )
        dy = pr.get("dividendYield")
        c3.metric(
            "Dividend yield",
            f"{dy:.2f}%" if dy else "none",
            help="Yearly cash payout as % of the price. 'None' means this "
                 "company reinvests instead of paying out.",
        )
        c4.metric(
            "52-week range",
            f"{pr['fiftyTwoWeekLow']:,.0f}-{pr['fiftyTwoWeekHigh']:,.0f}"
            if pr.get("fiftyTwoWeekLow") and pr.get("fiftyTwoWeekHigh") else "n/a",
            help="The lowest and highest price over the past year - a feel "
                 "for how much it swings.",
        )
        tgt = pr.get("targetMeanPrice")
        c5.metric(
            "Analysts' average target",
            f"{tgt:,.2f}" if tgt else "n/a",
            delta=f"{(tgt - last) / last * 100:+.1f}% vs now" if tgt and last else None,
            help="Where professional analysts think the price is heading in "
                 "about a year. They're often wrong - treat as opinion, "
                 "not fact.",
        )

        if pr.get("recommendationKey"):
            st.caption(
                f"Analyst consensus: **{pr['recommendationKey'].replace('_', ' ').title()}** "
                f"({pr.get('numberOfAnalystOpinions', '?')} analysts) | "
                f"{pr.get('sector') or ''} {('/ ' + pr['industry']) if pr.get('industry') else ''}"
            )

        period_labels = {"1 month": "1mo", "3 months": "3mo",
                         "6 months": "6mo", "1 year": "1y", "5 years": "5y"}
        period_choice = st.radio("Show price over the last...",
                                 list(period_labels), index=3, horizontal=True)
        hist = history(symbol, period_labels[period_choice])
        if hist is not None:
            first, latest = hist["Close"].iloc[0], hist["Close"].iloc[-1]
            change = (latest - first) / first * 100
            st.caption(f"Over this period the price moved **{change:+.1f}%**.")
            fig = px.line(hist.reset_index(), x="Date", y="Close")
            fig.update_layout(margin=dict(l=10, r=10, t=10, b=10), height=380)
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.warning("No price history found for this symbol - check the "
                       "spelling (US: AAPL, London: VOD.L).")

        with st.expander("What does this company/fund actually do?"):
            st.write(pr.get("longBusinessSummary") or "No description available.")

        st.markdown("#### Recent news")
        items = news(symbol)
        if not items:
            st.caption("No recent news found.")
        for n in items:
            title, link = n["title"], n.get("link")
            pub = n.get("publisher") or ""
            st.markdown(f"- [{title}]({link}) - {pub}" if link else f"- {title} - {pub}")

        st.info(
            "**Remember:** this page is information, not a recommendation. "
            "Prices can lag ~15 minutes. If you decide to act, you do it "
            "yourself in the Trading 212 app."
        )

    # ---- comparison tables (always shown at the bottom) ----

    st.divider()

    def metrics_table(pairs: list) -> pd.DataFrame:
        """pairs: list of (display_name, yahoo_symbol) or
        (display_name, yahoo_symbol, avg_buy_price). When an average buy
        price is supplied, an 'Upside vs buy %' column is added: the analyst
        target measured against what you actually paid, not today's price."""
        rows = []
        for item in pairs:
            disp, sym = item[0], item[1]
            buy = item[2] if len(item) > 2 else None
            q = quote(sym)
            pr = profile(sym)
            last, prev = q.get("last_price"), q.get("previous_close")
            tgt = pr.get("targetMeanPrice")
            lo, hi = pr.get("fiftyTwoWeekLow"), pr.get("fiftyTwoWeekHigh")
            row = {
                # URL carries the display name after &n= so the link column
                # can show the company name as the clickable text
                "Company": f"{research_link(sym)}&n={disp}",
                "Price now": last,
                "Today %": ((last - prev) / prev * 100) if last and prev else None,
                "P/E": pr.get("trailingPE"),
                "Div yield %": pr.get("dividendYield"),
                "52w range": f"{lo:,.0f} - {hi:,.0f}" if lo and hi else "-",
                "Analyst target": tgt,
                "Upside %": ((tgt - last) / last * 100) if tgt and last else None,
            }
            if buy:
                row["Upside vs buy %"] = ((tgt - buy) / buy * 100) if tgt and buy else None
            rows.append(row)
        return pd.DataFrame(rows)

    def render_metrics_table(df: pd.DataFrame):
        def colour(v):
            if pd.isna(v):
                return ""
            return f"color: {GREEN}" if v >= 0 else f"color: {RED}"

        fmt = {
            "Price now": "{:,.2f}", "Today %": "{:+.2f}%",
            "P/E": "{:.1f}", "Div yield %": "{:.2f}%",
            "Analyst target": "{:,.2f}", "Upside %": "{:+.1f}%",
            "Upside vs buy %": "{:+.1f}%",
        }
        fmt = {k: v for k, v in fmt.items() if k in df.columns}
        colour_cols = [c for c in ["Today %", "Upside %", "Upside vs buy %"]
                       if c in df.columns]
        st.dataframe(
            df.style.format(fmt, na_rep="-").map(colour, subset=colour_cols),
            use_container_width=True, hide_index=True,
            column_config={
                "Company": st.column_config.LinkColumn(
                    "Company", display_text=r"[?&]n=(.+)$",
                    help="Click a name to research it at the top of this page"),
            },
        )

    st.markdown("### Your top 50 holdings at a glance")
    top50 = [(r["Name"], r["Yahoo"], r["Avg buy price"])
             for _, r in df_pos.head(50).iterrows()
             if r["Yahoo"] != "unmapped"] if not df_pos.empty else []
    if top50:
        with st.spinner("Gathering numbers for your top holdings..."):
            render_metrics_table(metrics_table(top50))
    else:
        st.info("No holdings to show yet.")

    st.markdown("### Popular on Trading 212")
    st.caption(
        "A curated list of stocks most commonly held by the Trading 212 "
        "community (Trading 212 doesn't publish this via its API, so this "
        "list is maintained by hand)."
    )
    with st.spinner("Gathering numbers for popular stocks..."):
        render_metrics_table(metrics_table(MOST_HELD))

    st.caption(
        "All figures from Yahoo Finance (may lag ~15 minutes). 'Upside' "
        "compares the average analyst target with the current price - "
        "opinion, not fact."
    )


# ---------- Page: Bargain Hunt ----------

elif page == PAGE_HUNT:
    st.markdown(
        "### Hunting for ideas\n"
        "Six lenses on **~1,300 companies** across the US, UK and Europe "
        "(S&P 500 & MidCap 400, FTSE 100 & 250, EURO STOXX 50), with large "
        "caps and mid caps shown separately. **A word of honesty first:** "
        "no screen predicts winners - multibaggers are only obvious in "
        "hindsight, and recent fallers often keep falling. These screens "
        "find *candidates for your research*, nothing more."
    )

    SCREENS = {
        "🛒 Quality on sale": dict(
            key="bargain_result", kind="bargains",
            button="Run the bargain screen", runner=run_bargain_screen,
            blurb=("Large companies at least **15% below their 52-week "
                   "high** that are still **profitable**, not expensively "
                   "priced, and where analysts still see meaningful upside. "
                   "The idea: separate 'quality on sale' from 'falling for "
                   "a good reason'."),
            cols=["name", "Research", "region", "Sector", "Price",
                  "Off 52w high %", "Upside to target %", "Trailing P/E",
                  "RSI", "Score"],
            fmt={"Price": "{:,.2f}", "Off 52w high %": "{:+.1f}%",
                 "Upside to target %": "{:+.1f}%", "Trailing P/E": "{:.1f}",
                 "RSI": "{:.0f}", "Score": "{:.0f}"},
            footnote=("**Score** (0-100) = 50% analyst upside + 25% depth "
                      "of discount + 25% cheapness (P/E). Transparent, not "
                      "magic. High score = worth reading about, not 'buy'."),
        ),
        "📉 Sharpest recent falls": dict(
            key="falls_result", kind="falls",
            button="Find the fallers", runner=run_falls_screen,
            blurb=("The **sharpest fallers over the past 5 trading days**. "
                   "Big fast drops usually have a news story behind them - "
                   "the point of this list is to find out *what* happened, "
                   "then judge whether the market overreacted."),
            cols=["name", "Research", "region", "Price", "5-day %",
                  "Off 52w high %", "RSI", "Oversold?", "Vs 200d avg %"],
            fmt={"Price": "{:,.2f}", "5-day %": "{:+.1f}%",
                 "Off 52w high %": "{:+.1f}%", "RSI": "{:.0f}",
                 "Vs 200d avg %": "{:+.1f}%"},
            footnote=("'Vs 200d avg' below zero means the fall broke the "
                      "longer trend, not just a bad week. RSI under 30 = "
                      "fell unusually hard and fast."),
        ),
        "🚀 Momentum leaders": dict(
            key="momentum_result", kind="momentum",
            button="Find momentum leaders", runner=run_momentum_screen,
            blurb=("The **strongest performers over the past 6 months** "
                   "whose long-term trend is intact (above their 200-day "
                   "average). Decades of research show recent winners tend "
                   "to keep winning for a few months - the opposite lens "
                   "to dip-buying."),
            cols=["name", "Research", "region", "Price", "6-month %",
                  "1-month %", "Vs 200d avg %", "RSI"],
            fmt={"Price": "{:,.2f}", "6-month %": "{:+.1f}%",
                 "1-month %": "{:+.1f}%", "Vs 200d avg %": "{:+.1f}%",
                 "RSI": "{:.0f}"},
            footnote=("6-month % excludes the most recent two weeks "
                      "(standard practice - very fresh moves tend to "
                      "reverse). Momentum's known weakness: it falls "
                      "hardest when the whole market turns."),
        ),
        "🎯 Dip in an uptrend": dict(
            key="dip_result", kind="dip",
            button="Find dips in uptrends", runner=run_dip_screen,
            blurb=("Stocks in a **healthy long-term uptrend** (above their "
                   "200-day average and up over 6 months) that have just "
                   "**pulled back hard** (RSI under 35). The disciplined "
                   "version of buying the dip: the trend filter keeps out "
                   "falling knives."),
            cols=["name", "Research", "region", "Price", "RSI", "1-month %",
                  "6-month %", "Off 52w high %"],
            fmt={"Price": "{:,.2f}", "RSI": "{:.0f}", "1-month %": "{:+.1f}%",
                 "6-month %": "{:+.1f}%", "Off 52w high %": "{:+.1f}%"},
            footnote=("RSI under 35 = an unusually fast fall. A dip can "
                      "always deepen - check what news caused it before "
                      "forming a view."),
        ),
        "🏰 Quality compounders": dict(
            key="compounders_result", kind="compounders",
            button="Find quality compounders", runner=run_compounders_screen,
            blurb=("The **long-term lens**: businesses with the traits "
                   "compounders tend to share - **high return on equity** "
                   "(reinvests well), **fat operating margins** (pricing "
                   "power), **growing revenue**, and **manageable debt**. "
                   "Quality usually isn't cheap; this finds the engines, "
                   "you judge the price."),
            cols=["name", "Research", "region", "Sector", "Price", "ROE %",
                  "Op margin %", "Rev growth %", "Debt/Equity", "6-month %",
                  "Score"],
            fmt={"Price": "{:,.2f}", "ROE %": "{:.0f}%",
                 "Op margin %": "{:.0f}%", "Rev growth %": "{:+.0f}%",
                 "Debt/Equity": "{:.0f}", "6-month %": "{:+.1f}%",
                 "Score": "{:.0f}"},
            footnote=("**Score** (0-100) = 40% return on equity + 30% "
                      "operating margin + 30% revenue growth, each capped. "
                      "Entry bar: ROE > 15%, margins > 12%, growth > 5%, "
                      "debt/equity < 150. Check the valuation on the "
                      "Research page before falling in love."),
        ),
        "💎 Deep value": dict(
            key="value_result", kind="value",
            button="Find deep value", runner=run_value_screen,
            blurb=("The **Graham lens**: profitable companies priced "
                   "**cheaply relative to earnings and free cash flow**, "
                   "with debt checks so 'cheap' doesn't mean 'dying'. The "
                   "opposite philosophy to paying up for quality - buying "
                   "pound coins for 70p, if you can work out why they're "
                   "on sale."),
            cols=["name", "Research", "region", "Sector", "Price",
                  "Fwd P/E", "FCF yield %", "Off 52w high %", "Debt/Equity",
                  "Score"],
            fmt={"Price": "{:,.2f}", "Fwd P/E": "{:.1f}",
                 "FCF yield %": "{:.1f}%", "Off 52w high %": "{:+.1f}%",
                 "Debt/Equity": "{:.0f}", "Score": "{:.0f}"},
            footnote=("**Score** (0-100) = 40% earnings cheapness (forward "
                      "P/E) + 40% free-cash-flow yield + 20% discount from "
                      "the 52-week high. Entry bar: profitable, forward "
                      "P/E < 14, positive FCF, debt/equity < 200. The "
                      "classic trap: cheap for a reason - always find the "
                      "reason."),
        ),
    }

    choice = st.radio("Choose a lens", list(SCREENS), horizontal=True,
                      label_visibility="collapsed")
    cfg = SCREENS[choice]
    st.markdown(cfg["blurb"])

    if st.button(cfg["button"], type="primary", key=cfg["key"] + "_btn"):
        with st.spinner("Screening ~1,300 companies (first run can take a "
                        "few minutes)..."):
            try:
                st.session_state[cfg["key"]] = cfg["runner"]()
                st.session_state["data_ts"] = market_data()[2]
            except Exception as e:
                st.error(f"Screen failed: {e}")

    result = st.session_state.get(cfg["key"])
    if not isinstance(result, dict):
        result = None
    if result is not None:
        for scope, df_scope in result.items():
            st.markdown(f"### {scope}")
            if df_scope is None or df_scope.empty:
                st.info(f"Nothing passed this screen today among "
                        f"{scope.lower()}.")
                continue
            summary, used_ai = ai_summary.summarise(df_scope, cfg["kind"],
                                                    scope)
            st.markdown(summary)
            st.caption("Written by AI." if used_ai else
                       "Auto-generated from the numbers. Add an "
                       "ANTHROPIC_API_KEY or DEEPSEEK_API_KEY to .env "
                       "for a smarter AI summary.")

            show = df_scope.rename_axis("Symbol").reset_index()
            show["Research"] = show["Symbol"].map(research_link)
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
        "**Remember:** a screen is a shortlist for reading, never a signal "
        "to buy. Click 🔬 to research a name, check its news, and any "
        "decision happens in your Trading 212 app."
    )

    st.divider()
    ts = st.session_state.get("data_ts")
    st.caption(
        "**Data sources:** company lists from Wikipedia's index pages "
        "(S&P 500 & MidCap 400, FTSE 100 & 250, EURO STOXX 50 - refreshed "
        "weekly) · prices and fundamentals from Yahoo Finance (can lag "
        "~15 minutes). "
        + (f"Prices last fetched **{ts:%a %d %b %Y, %H:%M}**, cached for "
           "1 hour - use the sidebar's refresh button to force an update."
           if ts else "Run a screen to fetch the latest prices.")
    )


# ---------- Page: Income & History ----------

elif page == PAGE_INCOME:
    st.markdown("### Money your investments have paid you")
    with st.spinner("Loading your dividend history (Trading 212 makes us "
                    "fetch this slowly - up to a minute for long histories)..."):
        try:
            divs = dividends(KEY, SECRET, ENV)
        except Exception as e:
            divs = []
            st.warning("Couldn't load your dividends just now - try the "
                       "sidebar refresh in a minute (Trading 212 "
                       "rate-limits history requests).")
            st.caption(f"Technical detail: {type(e).__name__}: {e}")

    if divs:
        ddf = pd.DataFrame(divs)
        total_div = ddf["amount"].sum() if "amount" in ddf.columns else None
        if total_div is not None:
            st.markdown(
                f"Your investments have paid you **£{total_div:,.2f}** in "
                "dividends - cash that's yours regardless of share prices."
            )
        if "paidOn" in ddf.columns:
            ddf["paidOn"] = pd.to_datetime(ddf["paidOn"], errors="coerce", utc=True)
            ddf["month"] = ddf["paidOn"].dt.to_period("M").astype(str)
            monthly = ddf.groupby("month", as_index=False)["amount"].sum()
            fig = px.bar(monthly, x="month", y="amount",
                         labels={"month": "", "amount": "Dividends (£)"})
            fig.update_layout(margin=dict(l=10, r=10, t=10, b=10), height=300)
            st.plotly_chart(fig, use_container_width=True)
        show = [c for c in ["paidOn", "ticker", "quantity", "amount", "type"]
                if c in ddf.columns]
        with st.expander("Every dividend payment"):
            st.dataframe(ddf[show].sort_values("paidOn", ascending=False),
                         use_container_width=True, hide_index=True)
    else:
        st.info("No dividends yet. Some investments pay them, some don't - "
                "the Research page shows each one's 'dividend yield'.")

    st.markdown("### Your past orders")
    with st.spinner("Loading your order history..."):
        try:
            orders = order_history(KEY, SECRET, ENV)
        except Exception as e:
            orders = []
            st.warning("Couldn't load your order history just now - try "
                       "the sidebar refresh in a minute.")
            st.caption(f"Technical detail: {type(e).__name__}: {e}")
    if orders:
        odf = pd.DataFrame(orders)
        show = [c for c in ["dateExecuted", "dateCreated", "ticker", "type",
                            "status", "filledQuantity", "fillPrice",
                            "filledValue", "taxes"] if c in odf.columns]
        st.dataframe(odf[show], use_container_width=True, hide_index=True)
    else:
        st.info("No past orders found.")

    st.markdown("### Cash in and out")
    with st.spinner("Loading your deposits and withdrawals..."):
        try:
            txns = transactions(KEY, SECRET, ENV)
        except Exception as e:
            txns = []
            st.warning("Couldn't load your cash movements just now - try "
                       "the sidebar refresh in a minute.")
            st.caption(f"Technical detail: {type(e).__name__}: {e}")
    if txns:
        tdf = pd.DataFrame(txns)
        show = [c for c in ["dateTime", "type", "amount", "reference"]
                if c in tdf.columns]
        st.dataframe(tdf[show], use_container_width=True, hide_index=True)
    else:
        st.info("No cash movements found.")
