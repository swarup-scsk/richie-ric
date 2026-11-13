import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def history():
    """Price history rising from 80 to 102 over a year."""
    idx = pd.date_range("2025-11-13", periods=250, freq="B")
    c = pd.Series(np.linspace(80, 102, 250), index=idx)
    df = pd.DataFrame({"Close": c, "High": c * 1.01, "Low": c * 0.99})
    return lambda sym: df


@pytest.fixture
def no_history():
    return lambda sym: None


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("RICHIE_GITHUB_TOKEN", "RR_PLAN_KEY", "RR_GITHUB_TOKEN",
              "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    import plan_rules
    plan_rules.set_fallback(None)
