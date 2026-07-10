# Richie Ric

Your Trading 212 portfolio, explained in plain English - portfolio view,
diversification check, stock research, and four evidence-based screeners
with AI summaries. **Read-only by construction:** no code in this app can
buy, sell, or move money.

## For users

Nothing to install. Open the app link, create a **read-only** API key in
[Trading 212 settings](https://app.trading212.com/settings/api)
([guide](https://helpcentre.trading212.com/hc/en-us/articles/14584770928157-Trading-212-API-key)),
paste it on the connect screen, done. Your key lives in your browser
session only - never saved, logged, or shared.

## Running locally (development)

```
pip install -r requirements.txt
copy .env.example .env        # add your read-only key (optional - the
                              # connect screen works without it)
python -m streamlit run app.py
```

## Deploying (Streamlit Community Cloud)

1. Push this folder to a **private** GitHub repo.
2. share.streamlit.io → New app → pick the repo, main file `app.py`.
3. App settings → Secrets: add `DEEPSEEK_API_KEY` (and optionally
   `DEEPSEEK_MODEL`, `ANTHROPIC_API_KEY`) to enable AI summaries.
4. App settings → Sharing: keep it private and invite viewers by email.

## Architecture (one paragraph)

Streamlit app (`app.py`, six pages) · `t212_client.py` read-only Trading 212
REST client, credentials passed per call so caches are isolated per user ·
`yahoo_data.py` Yahoo Finance data + T212→Yahoo ticker mapping ·
`screeners.py` S&P 500 + FTSE 100 + EURO STOXX 50 universes, price metrics,
four screens · `ai_summary.py` AI narratives (Anthropic or DeepSeek) with a
template fallback. Data: Trading 212 API (account, read-only), Yahoo Finance
(market data, ~15 min lag), Wikipedia (index membership).

## Disclaimers

Information, not financial advice. Unofficial tool, not affiliated with
Trading 212. Yahoo Finance data is unofficial and may be delayed.
