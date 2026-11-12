"""Interchangeable LLM client for plan proposals.

Provider and model come from the plan's settings block, so the laptop app
and the GitHub report job always use the same choice:

    "settings": {"llm": {"provider": "deepseek", "model": "deepseek-chat"}}

Providers: "deepseek" (OpenAI-compatible API), "anthropic" (Claude), "off".
API keys are never stored in the plan: they come from the environment
(.env on the laptop, repository secrets in GitHub Actions) or st.secrets.
"""

from __future__ import annotations

import json
import os

PROVIDERS = {
    "deepseek": {"label": "DeepSeek", "key_env": "DEEPSEEK_API_KEY",
                 "default_model": "deepseek-chat"},
    "anthropic": {"label": "Claude (Anthropic)", "key_env": "ANTHROPIC_API_KEY",
                  "default_model": "claude-haiku-4-5"},
    "off": {"label": "Off (no AI proposals)", "key_env": None,
            "default_model": ""},
}
DEFAULT_PROVIDER = "deepseek"
TIMEOUT = 60


class LLMError(RuntimeError):
    """Raised with a plain-English message; never contains the API key."""


def settings_from_plan(plan: dict) -> dict:
    llm = ((plan or {}).get("settings") or {}).get("llm") or {}
    provider = llm.get("provider") or os.getenv("LLM_PROVIDER") or DEFAULT_PROVIDER
    if provider not in PROVIDERS:
        provider = DEFAULT_PROVIDER
    model = llm.get("model") or PROVIDERS[provider]["default_model"]
    return {"provider": provider, "model": model}


def _key(provider: str) -> str | None:
    env = PROVIDERS[provider]["key_env"]
    if not env:
        return None
    val = os.getenv(env)
    if not val:
        try:  # Streamlit Cloud secrets, if running there
            import streamlit as st
            val = st.secrets.get(env)
        except Exception:
            val = None
    return val


def key_available(provider: str) -> bool:
    return provider == "off" or bool(_key(provider))


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise LLMError("The model did not return JSON.")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        raise LLMError(f"The model returned malformed JSON ({e.msg}).") from e


def call_json(system: str, user: str, settings: dict,
              max_tokens: int = 1500) -> dict:
    """Send one prompt, return the parsed JSON object."""
    import requests

    provider, model = settings["provider"], settings["model"]
    if provider == "off":
        raise LLMError("AI proposals are switched off in Settings.")
    key = _key(provider)
    if not key:
        raise LLMError(f"No {PROVIDERS[provider]['key_env']} found. Add it to "
                       ".env on your laptop and to the GitHub repo secrets.")
    try:
        if provider == "deepseek":
            r = requests.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": f"Bearer {key}",
                         "Content-Type": "application/json"},
                json={"model": model, "max_tokens": max_tokens,
                      "temperature": 0.2,
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": user}]},
                timeout=TIMEOUT)
            if r.status_code >= 400:
                raise LLMError(f"DeepSeek returned HTTP {r.status_code}.")
            text = r.json()["choices"][0]["message"]["content"]
        else:  # anthropic
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                json={"model": model, "max_tokens": max_tokens,
                      "temperature": 0.2, "system": system,
                      "messages": [{"role": "user", "content": user}]},
                timeout=TIMEOUT)
            if r.status_code >= 400:
                raise LLMError(f"Anthropic returned HTTP {r.status_code}.")
            text = "".join(b.get("text", "") for b in r.json().get("content", []))
    except requests.RequestException as e:
        raise LLMError(f"Could not reach {PROVIDERS[provider]['label']} "
                       f"({type(e).__name__}).") from e
    return _extract_json(text)


def test_connection(settings: dict) -> tuple[bool, str]:
    """Tiny round trip for the Settings 'Test connection' button."""
    try:
        out = call_json('Reply with JSON only: {"ok": true}', "ping",
                        settings, max_tokens=20)
        return bool(out.get("ok")), "Connected."
    except LLMError as e:
        return False, str(e)
