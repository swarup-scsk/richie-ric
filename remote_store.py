"""One encrypted copy of your plan and decision log, stored on GitHub.

Stored as two GitHub Actions repository VARIABLES (not secrets: variables can
be read back, so the app and the job see the same thing):

    RR_PLAN  - your trading plan
    RR_LOG   - the last DECISION_LOG_KEEP plan decisions (your journal)

Each value is zlib-compressed JSON, encrypted with a key only you hold
(RR_PLAN_KEY, a random 32-byte key, base64), so the repo settings page shows
ciphertext only. The laptop app, the online app and the GitHub job all read
and write this one copy. Variables do not trigger a redeploy of the app.

Needs: RICHIE_GITHUB_TOKEN with "Variables: Read and write" on the repo,
RICHIE_GITHUB_REPO, RR_PLAN_KEY. Without them everything falls back to the
local trading_plan.json exactly as before.
"""

from __future__ import annotations

import base64
import json
import os
import time
import zlib

API = "https://api.github.com"
DEFAULT_REPO = "swarup-scsk/richie-ric"
PLAN_VAR = "RR_PLAN"
LOG_VAR = "RR_LOG"
MAX_VALUE = 47_000          # GitHub's limit is 48 KB per variable
CACHE_SECONDS = 15


class ConflictError(RuntimeError):
    """The plan changed somewhere else since you loaded it."""


class StoreError(RuntimeError):
    """Plain-English failure; never contains a secret."""


def _cfg():
    token = os.getenv("RICHIE_GITHUB_TOKEN") or os.getenv("RR_GITHUB_TOKEN")
    repo = os.getenv("RICHIE_GITHUB_REPO") or os.getenv("GITHUB_REPOSITORY") or DEFAULT_REPO
    key = os.getenv("RR_PLAN_KEY")
    return token, repo, key


def enabled() -> bool:
    token, _, key = _cfg()
    return bool(token and key)


def can_decrypt() -> bool:
    return bool(_cfg()[2])


# ---------------------------------------------------------------- crypto

def _box():
    from nacl import secret
    key = _cfg()[2]
    if not key:
        raise StoreError("RR_PLAN_KEY is not set.")
    try:
        raw = base64.b64decode(key)
    except Exception as e:  # noqa: BLE001
        raise StoreError("RR_PLAN_KEY is not valid base64.") from e
    if len(raw) != 32:
        raise StoreError("RR_PLAN_KEY must be 32 bytes (base64).")
    return secret.SecretBox(raw)


def encrypt(doc) -> str:
    data = zlib.compress(json.dumps(doc, ensure_ascii=False, default=str).encode(), 9)
    return base64.b64encode(_box().encrypt(data)).decode()


def decrypt(value: str):
    try:
        data = _box().decrypt(base64.b64decode(value))
    except StoreError:
        raise
    except Exception as e:  # noqa: BLE001
        raise StoreError("Could not decrypt the stored plan: is RR_PLAN_KEY the "
                         "same everywhere?") from e
    return json.loads(zlib.decompress(data))


def new_key() -> str:
    import nacl.utils
    return base64.b64encode(nacl.utils.random(32)).decode()


# ---------------------------------------------------------------- variables

_cache: dict = {}


def _req(method, path, **kw):
    import requests
    token, repo, _ = _cfg()
    if not token:
        raise StoreError("RICHIE_GITHUB_TOKEN is not set.")
    r = requests.request(method, f"{API}/repos/{repo}{path}", timeout=20,
                         headers={"Authorization": f"Bearer {token}",
                                  "Accept": "application/vnd.github+json",
                                  "X-GitHub-Api-Version": "2022-11-28"}, **kw)
    return r


def _get_var(name: str) -> str | None:
    hit = _cache.get(name)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    r = _req("GET", f"/actions/variables/{name}")
    if r.status_code == 404:
        _cache[name] = (time.time(), None)
        return None
    if r.status_code != 200:
        raise StoreError(f"GitHub refused to read {name} (HTTP {r.status_code}). "
                         "Does the token have Variables: Read and write?")
    val = r.json().get("value")
    _cache[name] = (time.time(), val)
    return val


def _put_var(name: str, value: str) -> None:
    if len(value) > MAX_VALUE:
        raise StoreError(f"{name} is too large for a GitHub variable.")
    r = _req("PATCH", f"/actions/variables/{name}", json={"name": name, "value": value})
    if r.status_code == 404:
        r = _req("POST", "/actions/variables", json={"name": name, "value": value})
    if r.status_code not in (200, 201, 204):
        raise StoreError(f"GitHub refused to save {name} (HTTP {r.status_code}). "
                         "Does the token have Variables: Read and write?")
    _cache[name] = (time.time(), value)


def invalidate():
    _cache.clear()


# ---------------------------------------------------------------- plan + log

def read_plan() -> dict | None:
    """The stored plan, or None if nothing is stored yet."""
    val = _get_var(PLAN_VAR)
    return decrypt(val) if val else None


def write_plan(plan: dict, expect_rev: int | None) -> dict:
    """Save with an optimistic check: refuses if someone saved a newer
    revision since `expect_rev` was loaded. Returns the saved plan."""
    _cache.pop(PLAN_VAR, None)  # always compare against the live copy
    current = read_plan()
    cur_rev = int((current or {}).get("_rev") or 0)
    if expect_rev is not None and current is not None and cur_rev != int(expect_rev):
        raise ConflictError(
            f"Your plan was changed elsewhere (version {cur_rev}, you had "
            f"{expect_rev}). Reload and try again.")
    plan = dict(plan)
    plan["_rev"] = cur_rev + 1
    _put_var(PLAN_VAR, encrypt(plan))
    return plan


def read_doc(name: str):
    """Any small encrypted document stored as a repo variable."""
    val = _get_var(name)
    return decrypt(val) if val else None


def write_doc(name: str, doc) -> None:
    _cache.pop(name, None)
    enc = encrypt(doc)
    if len(enc) > MAX_VALUE:
        raise StoreError(f"{name} is too large to store")
    _put_var(name, enc)


def read_log() -> list:
    val = _get_var(LOG_VAR)
    return decrypt(val) if val else []


def append_log(record: dict, keep: int = 150) -> None:
    _cache.pop(LOG_VAR, None)
    log = read_log()
    log.append(record)
    while True:
        enc = encrypt(log[-keep:])
        if len(enc) <= MAX_VALUE or keep <= 20:
            break
        keep -= 20
    _put_var(LOG_VAR, enc)
