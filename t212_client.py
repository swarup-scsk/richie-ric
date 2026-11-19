"""Read-only Trading 212 API client.

Only GET endpoints exist here. There is intentionally no code path for
placing, modifying, or cancelling anything.

Credentials are passed per call (multi-user ready): the app stores them in
the user's session only. .env values, if present, act as a local-development
fallback so the owner's copy auto-connects.
"""

import base64
import os
import time

# Use the Windows certificate store for TLS so corporate-network
# certificates (SSL inspection) are trusted. No-op if unavailable.
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

import requests
from dotenv import load_dotenv

load_dotenv()

# Local-dev fallback credentials (owner's machine). Never required.
ENV_KEY = os.getenv("TRADING212_API_KEY", "")
ENV_SECRET = os.getenv("TRADING212_API_SECRET", "")
ENV_ENVIRONMENT = os.getenv("ENVIRONMENT", "live").strip().lower()

MAX_PAGES = 10  # safety cap for paginated history endpoints


def _headers(api_key: str, api_secret: str) -> dict:
    if api_secret:
        token = base64.b64encode(f"{api_key}:{api_secret}".encode()).decode()
        auth = f"Basic {token}"
    else:
        auth = api_key
    return {"Authorization": auth, "Content-Type": "application/json"}


def _base_url(environment: str) -> str:
    return f"https://{environment}.trading212.com/api/v0"


def _get(path: str, api_key: str, api_secret: str, environment: str,
         params: dict | None = None, retries: int = 3):
    """GET with basic 429 back-off. Raises on other errors.
    NOTE: never include credentials in raised error messages."""
    url = path if path.startswith("http") else _base_url(environment) + path
    for attempt in range(retries):
        resp = requests.get(url, headers=_headers(api_key, api_secret),
                            params=params, timeout=30)
        if resp.status_code == 429:
            time.sleep(2 * (attempt + 1))
            continue
        resp.raise_for_status()
        if not resp.content:
            return None
        return resp.json()
    raise RuntimeError(f"Rate-limited by Trading 212 on {path}; try again shortly.")


def _get_paginated(path: str, api_key: str, api_secret: str, environment: str,
                   limit: int = 50, max_pages: int = MAX_PAGES) -> list:
    """Follow cursor pagination. History endpoints allow 6 req/min, so we
    wait 10s between pages."""
    items: list = []
    params: dict | None = {"limit": limit}
    url = path
    for _ in range(max_pages):
        data = _get(url, api_key, api_secret, environment, params=params)
        if not data:
            break
        items.extend(data.get("items", []))
        next_path = data.get("nextPagePath")
        if not next_path:
            break
        # nextPagePath comes back in three shapes depending on endpoint:
        # a full URL, an absolute path (/api/v0/...), or - transactions -
        # just a bare query string (limit=50&cursor=...).
        if next_path.startswith("http"):
            url = next_path
        elif next_path.startswith("/"):
            url = "https://" + environment + ".trading212.com" + next_path
        else:
            base = _base_url(environment) + path.split("?")[0]
            url = base + "?" + next_path.lstrip("?&")
        params = None
        time.sleep(10)
    return items


def verify_connection(api_key: str, api_secret: str, environment: str) -> dict:
    """Light call to prove the credentials work. Returns the summary dict.
    Raises requests.HTTPError (401/403 = bad key or wrong environment)."""
    return _get("/equity/account/summary", api_key, api_secret, environment) or {}


def get_account_summary(api_key: str, api_secret: str = "",
                        environment: str = "live") -> dict:
    return _get("/equity/account/summary", api_key, api_secret, environment) or {}


def get_account_cash(api_key: str, api_secret: str = "",
                     environment: str = "live") -> dict:
    summary = get_account_summary(api_key, api_secret, environment)
    return summary.get("cash") or summary or {}


def get_positions(api_key: str, api_secret: str = "",
                  environment: str = "live") -> list:
    return _get("/equity/positions", api_key, api_secret, environment) or []


def get_pending_orders(api_key: str, api_secret: str = "",
                       environment: str = "live") -> list | None:
    """Open orders (limit, stop...). None if the key may not read orders."""
    try:
        return _get("/equity/orders", api_key, api_secret, environment) or []
    except Exception:  # noqa: BLE001 - 401/403 scope, network: unknown, not empty
        return None


def get_dividends(api_key: str, api_secret: str = "",
                  environment: str = "live") -> list:
    return _get_paginated("/equity/history/dividends",
                          api_key, api_secret, environment)


def get_order_history(api_key: str, api_secret: str = "",
                      environment: str = "live") -> list:
    return _get_paginated("/equity/history/orders",
                          api_key, api_secret, environment)


def get_transactions(api_key: str, api_secret: str = "",
                     environment: str = "live") -> list:
    return _get_paginated("/equity/history/transactions",
                          api_key, api_secret, environment)


def get_instruments(api_key: str, api_secret: str = "",
                    environment: str = "live") -> list:
    """Full instrument list. Large response; cache aggressively upstream."""
    return _get("/equity/metadata/instruments",
                api_key, api_secret, environment) or []
