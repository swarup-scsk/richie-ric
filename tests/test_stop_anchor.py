import pandas as pd

import plan_rules


def _hist(_sym):
    idx = pd.to_datetime(["2026-05-13", "2026-08-01", "2026-10-01", "2026-11-18"])
    return pd.DataFrame({"Close": [396.0, 330.0, 280.0, 293.0]}, index=idx)


PLAN = {"holdings": {"GOOGL": {"stop": {"type": "trailing", "pct": 12}}}}


def teardown_function(_):
    plan_rules.set_opened({})


def test_peak_before_purchase_ignored():
    plan_rules.set_opened({"GOOGL": "2026-09-20"})
    out = plan_rules.resolve(PLAN, history=_hist)["holdings"]["GOOGL"]
    # highest close since buying is 293, not the 396 May peak
    assert round(out["stop"], 2) == round(293 * 0.88, 2)
    assert "since 2026-09-20" in out["_basis"]["stop"]


def test_unknown_purchase_date_keeps_old_behaviour():
    out = plan_rules.resolve(PLAN, history=_hist)["holdings"]["GOOGL"]
    assert round(out["stop"], 2) == round(396 * 0.88, 2)


def test_explicit_later_since_is_kept():
    plan_rules.set_opened({"GOOGL": "2026-01-01"})
    plan = {"holdings": {"GOOGL": {"stop": {"type": "trailing", "pct": 12,
                                            "since": "2026-10-01"}}}}
    out = plan_rules.resolve(plan, history=_hist)["holdings"]["GOOGL"]
    assert round(out["stop"], 2) == round(293 * 0.88, 2)
