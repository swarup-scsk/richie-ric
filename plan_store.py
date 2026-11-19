"""Read/write the plan, record decisions, and sync with GitHub.

- The laptop's trading_plan.json is the master copy.
- Approving or rejecting a proposal writes the plan, appends one line to
  decisions.jsonl (your trade journal of plan changes, git-ignored) and adds
  the proposal key to plan["decided"] so it is never proposed again.
- If a GitHub token is configured (.env: RICHIE_GITHUB_TOKEN, RICHIE_GITHUB_REPO), the plan
  is pushed to the repo secret TRADING_PLAN_JSON so the morning report job
  uses it, and the latest proposals are fetched from that job's artifact.

Token: fine-grained, repo richie-ric only, permissions Actions: Read and
Secrets: Read and write. It lives in .env on the laptop only.
"""

from __future__ import annotations

import base64
import copy
import datetime as dt
import io
import json
import os
import zipfile

import remote_store

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN_PATH = os.path.join(HERE, "trading_plan.json")
LOCAL_PROPOSALS = os.path.join(HERE, "proposals.json")
DECISIONS_LOG = os.path.join(HERE, "decisions.jsonl")
DEFAULT_REPO = "swarup-scsk/richie-ric"
SECRET_NAME = "TRADING_PLAN_JSON"
DECIDED_KEEP = 200
API = "https://api.github.com"


# ---------------------------------------------------------------- plan file

# Where the plan was last read from: "github", "laptop" or
# "laptop (GitHub unavailable: ...)". Shown in the app.
LAST_SOURCE = "laptop"


def owner_ok() -> bool:
    """The laptop (which has the plan file) is always the owner. The online
    app must be unlocked with RR_OWNER_PASSCODE first, so other people who
    use the app with their own Trading 212 key never see your plan."""
    if os.path.exists(PLAN_PATH):
        return True
    try:
        import streamlit as st
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        if get_script_run_ctx() is None:
            return True          # the GitHub job, scripts, tests
        return bool(st.session_state.get("rr_owner"))
    except Exception:  # noqa: BLE001
        return True


def plan_is_local() -> bool:
    """True when YOUR plan is available here (laptop file, or the GitHub
    copy on an unlocked online app)."""
    return os.path.exists(PLAN_PATH) or (remote_store.enabled() and owner_ok())


def _read_local() -> dict:
    with open(PLAN_PATH, encoding="utf-8") as f:
        return json.load(f)


def _write_local(plan: dict) -> None:
    tmp = PLAN_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, PLAN_PATH)


def load_raw() -> dict:
    """Your plan. The GitHub copy is the master when configured; the laptop
    file is kept as a backup copy and used if GitHub can't be reached."""
    global LAST_SOURCE
    if remote_store.enabled() and owner_ok():
        try:
            plan = remote_store.read_plan()
            if plan is None and os.path.exists(PLAN_PATH):
                # first run: move the laptop plan to GitHub
                plan = remote_store.write_plan(_read_local(), None)
            if plan is not None:
                if os.path.exists(PLAN_PATH):
                    _write_local(plan)
                LAST_SOURCE = "github"
                return plan
        except remote_store.StoreError as e:
            LAST_SOURCE = f"laptop (GitHub unavailable: {e})"
    else:
        LAST_SOURCE = "laptop"
    return _read_local() if os.path.exists(PLAN_PATH) else {}


def save_raw(plan: dict) -> dict:
    """Save to the GitHub master (refusing if it changed elsewhere since this
    copy was loaded) and to the laptop backup. Raises ConflictError."""
    if remote_store.enabled() and owner_ok():
        saved = remote_store.write_plan(plan, plan.get("_rev"))
        if os.path.exists(PLAN_PATH):
            _write_local(saved)
        return saved
    _write_local(plan)
    return plan


def _entry(plan: dict, prop: dict) -> dict:
    if prop["list"] == "holdings":
        return plan.setdefault("holdings", {}).setdefault(prop["symbol"], {})
    for w in plan.setdefault("watchlist", []):
        if w.get("symbol") == prop["symbol"]:
            return w
    raise KeyError(f"{prop['symbol']} is no longer on your watchlist")


def apply_decision(plan: dict, prop: dict, action: str,
                   edited_value=None, reason: str = "") -> tuple[dict, dict]:
    """Return (new plan, decision record). action: approve | edit | reject."""
    new = copy.deepcopy(plan)
    entry = _entry(new, prop)
    before = entry.get(prop["field"])
    if action in ("approve", "edit"):
        value = edited_value if action == "edit" else prop["new_rule"]
        entry[prop["field"]] = value
    now = dt.datetime.now(dt.timezone.utc)
    record = {
        "key": prop["key"], "id": prop["id"], "date": now.date().isoformat(),
        "action": action,
    }
    decided = new.setdefault("decided", [])
    decided.append(record)
    new["decided"] = decided[-DECIDED_KEEP:]
    log = {
        "at": now.isoformat(), "action": action, "reason": reason,
        "symbol": prop["symbol"], "name": prop.get("name"),
        "field": prop["field"], "before": before,
        "after": entry.get(prop["field"]),
        "proposed": prop.get("new_rule"), "price_at": prop.get("price_at"),
        "why": prop.get("why"), "model": prop.get("model"),
        "proposal_id": prop["id"],
    }
    return new, log


def append_log(record: dict) -> None:
    """Decision journal: GitHub master + laptop backup."""
    if os.path.exists(PLAN_PATH):
        with open(DECISIONS_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    if remote_store.enabled() and owner_ok():
        try:
            remote_store.append_log(record)
        except remote_store.StoreError:
            pass  # the laptop copy still has it


def read_log(limit: int = 50) -> list[dict]:
    rows = []
    if remote_store.enabled() and owner_ok():
        try:
            rows = remote_store.read_log()
        except remote_store.StoreError:
            rows = []
    if not rows and os.path.exists(DECISIONS_LOG):
        with open(DECISIONS_LOG, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    return rows[-limit:][::-1]


# ---------------------------------------------------------------- GitHub

def github_config() -> tuple[str | None, str]:
    # Own variable name so a GITHUB_TOKEN set for other tools is never picked up
    return (os.getenv("RICHIE_GITHUB_TOKEN"),
            os.getenv("RICHIE_GITHUB_REPO", DEFAULT_REPO))


def github_ready() -> bool:
    return bool(github_config()[0])


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}


def sync_plan_secret(plan: dict) -> tuple[bool, str]:
    """Legacy path: encrypt the plan into the TRADING_PLAN_JSON secret.
    Not needed once the GitHub plan store (remote_store) is set up, because
    then the plan is saved straight to GitHub. Returns (ok, message)."""
    if remote_store.enabled():
        return True, "saved to GitHub"
    token, repo = github_config()
    if not token:
        return False, "No RICHIE_GITHUB_TOKEN in .env"
    try:
        import requests
        from nacl import encoding, public
    except ImportError:
        return False, "PyNaCl not installed (pip install pynacl)"
    try:
        r = requests.get(f"{API}/repos/{repo}/actions/secrets/public-key",
                         headers=_headers(token), timeout=20)
        if r.status_code != 200:
            return False, f"GitHub refused the key lookup (HTTP {r.status_code})"
        pk = r.json()
        box = public.SealedBox(public.PublicKey(pk["key"].encode(),
                                                encoding.Base64Encoder()))
        payload = json.dumps(plan, ensure_ascii=False).encode()
        enc = base64.b64encode(box.encrypt(payload)).decode()
        r = requests.put(f"{API}/repos/{repo}/actions/secrets/{SECRET_NAME}",
                         headers=_headers(token), timeout=20,
                         json={"encrypted_value": enc, "key_id": pk["key_id"]})
        if r.status_code in (201, 204):
            return True, "Synced to GitHub"
        return False, f"GitHub refused the update (HTTP {r.status_code})"
    except Exception as e:  # noqa: BLE001
        return False, f"Sync failed ({type(e).__name__})"


def fetch_latest_artifact_json(artifact: str, filename: str,
                               token: str | None = None,
                               repo: str | None = None) -> dict | None:
    """Read one JSON file from the newest artifact with this name.
    Works in the app (token from .env) and in Actions (GITHUB_TOKEN)."""
    if token is None:
        token, repo = github_config()
    repo = repo or DEFAULT_REPO
    if not token:
        return None
    try:
        import requests
        r = requests.get(f"{API}/repos/{repo}/actions/artifacts",
                         params={"name": artifact, "per_page": 5},
                         headers=_headers(token), timeout=20)
        if r.status_code != 200:
            return None
        arts = [a for a in r.json().get("artifacts", []) if not a.get("expired")]
        if not arts:
            return None
        arts.sort(key=lambda a: a.get("created_at", ""), reverse=True)
        z = requests.get(arts[0]["archive_download_url"],
                         headers=_headers(token), timeout=30)
        if z.status_code != 200:
            return None
        with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
            name = next((n for n in zf.namelist()
                         if n.rsplit("/", 1)[-1] == filename), None)
            return json.loads(zf.read(name)) if name else None
    except Exception:  # noqa: BLE001
        return None


def fetch_latest_proposals(token: str | None = None,
                           repo: str | None = None) -> dict | None:
    return fetch_latest_artifact_json("proposals", "proposals.json", token, repo)


def fetch_latest_run_summary() -> dict | None:
    return fetch_latest_artifact_json("proposals", "run_summary.json")


def apply_new_events(plan: dict, events: list) -> tuple[dict, int]:
    """Add results dates found by the daily run that the plan doesn't have.
    Also drops auto-added dates more than 30 days old."""
    new = copy.deepcopy(plan)
    have = {(e.get("symbol"), e.get("date")) for e in new.get("events") or []}
    added = 0
    for e in events or []:
        if (e.get("symbol"), e.get("date")) not in have:
            new.setdefault("events", []).append(e)
            have.add((e.get("symbol"), e.get("date")))
            added += 1
    cutoff = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    new["events"] = [e for e in new.get("events") or []
                     if not (e.get("source") == "auto" and (e.get("date") or "") < cutoff)]
    return new, added


def load_local_proposals() -> dict | None:
    if not os.path.exists(LOCAL_PROPOSALS):
        return None
    try:
        with open(LOCAL_PROPOSALS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def save_local_proposals(doc: dict) -> None:
    with open(LOCAL_PROPOSALS, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False, default=str)


def pending(plan: dict, *docs, owned: set | None = None) -> list[dict]:
    """Undecided, unexpired proposals from all sources, newest first,
    one per (symbol, field). With `owned`, proposals for stocks you neither
    own nor want to buy are left out (you sold them)."""
    wanted = {w.get("symbol") for w in (plan or {}).get("watchlist") or []}
    decided = {d.get("key") for d in (plan or {}).get("decided") or []}
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    seen, out = set(), []
    items = [p for doc in docs if doc for p in doc.get("items", [])]
    items.sort(key=lambda p: p.get("created", ""), reverse=True)
    for p in items:
        if p.get("key") in decided or (p.get("expires") or "") < now:
            continue
        if owned is not None and p.get("symbol") not in owned | wanted:
            continue
        k = (p["symbol"], p["field"])
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


# ---------------------------------------------------------------- reconcile

def _log_edit(action: str, symbol: str, name: str, field: str, before, after,
              reason: str):
    append_log({"at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "action": action, "reason": reason, "symbol": symbol,
                "name": name, "field": field, "before": before, "after": after})


def move_bought_to_holdings(plan: dict, owned: set[str]) -> tuple[dict, list[str]]:
    """Want-to-buy entries you now own become holdings, keeping their stop and
    note. Returns (new plan, names moved). Buy zones are dropped."""
    new = copy.deepcopy(plan)
    moved, keep = [], []
    holds = new.setdefault("holdings", {})
    for w in new.get("watchlist") or []:
        sym = w.get("symbol")
        if sym and sym in owned and sym not in holds:
            entry = {k: v for k, v in w.items()
                     if k not in ("symbol", "buy_below", "buy_below_2")}
            entry.setdefault("view", "Hold")
            entry["note"] = (f"Bought; moved from want-to-buy on "
                             f"{dt.date.today():%d %b}. " + (w.get("note") or "")).strip()
            holds[sym] = entry
            moved.append(w.get("name") or sym)
        else:
            keep.append(w)
    new["watchlist"] = keep
    return new, moved


def remove_entry(plan: dict, symbol: str, kind: str) -> dict:
    """kind: 'holding' | 'want'."""
    new = copy.deepcopy(plan)
    if kind == "holding":
        new.get("holdings", {}).pop(symbol, None)
    else:
        new["watchlist"] = [w for w in new.get("watchlist") or []
                            if w.get("symbol") != symbol]
    return new


def save_and_sync(plan: dict) -> str:
    try:
        save_raw(plan)
    except remote_store.ConflictError as e:
        return f"⚠️ not saved: {e}"
    except remote_store.StoreError as e:
        return f"⚠️ not saved to GitHub: {e}"
    if remote_store.enabled():
        return "saved to GitHub"
    if github_ready():
        ok, msg = sync_plan_secret(plan)
        return msg
    return "saved on this laptop only"


# ---------------------------------------------------------------- v1.2 actions

ACTIONS_VAR = "RR_ACTIONS"
ACTIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "actions.json")


def load_action_state() -> dict:
    """{"hidden": {key: until_date}, "log": [...]} from GitHub, else laptop."""
    doc = None
    if remote_store.enabled() and owner_ok():
        try:
            doc = remote_store.read_doc(ACTIONS_VAR)
        except remote_store.StoreError:
            doc = None
    if doc is None and os.path.exists(ACTIONS_FILE):
        with open(ACTIONS_FILE, encoding="utf-8") as f:
            doc = json.load(f)
    return doc or {"hidden": {}, "log": []}


def record_action(key: str, status: str, until: str, reason: str = "",
                  name: str = "") -> None:
    """Mark an action done or snoozed until a date; keeps a short log that the
    Journal reads (snoozes of protect items carry a reason)."""
    doc = load_action_state()
    today = dt.date.today().isoformat()
    doc["hidden"] = {k: v for k, v in (doc.get("hidden") or {}).items()
                     if v >= today}
    doc["hidden"][key] = until
    doc.setdefault("log", []).append({
        "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "key": key, "name": name, "status": status, "until": until,
        "reason": reason})
    doc["log"] = doc["log"][-200:]
    if os.path.exists(PLAN_PATH) or not remote_store.enabled():
        with open(ACTIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2)
    if remote_store.enabled() and owner_ok():
        try:
            remote_store.write_doc(ACTIONS_VAR, doc)
        except remote_store.StoreError:
            pass
