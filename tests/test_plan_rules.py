import plan_rules as pr


def test_fixed_number_and_trailing(history):
    plan = {"holdings": {"X": {"stop": {"type": "trailing", "pct": 10}, "add_below": 90}}}
    r = pr.resolve(plan, history)["holdings"]["X"]
    assert abs(r["stop"] - 102 * 0.9) < 0.01
    assert r["add_below"] == 90
    assert "Trailing 10%" in r["_basis"]["stop"]
    assert r["_rules"]["stop"]["type"] == "trailing"


def test_ma_and_from_high(history):
    plan = {"watchlist": [{"symbol": "X", "buy_below": {"type": "ma", "days": 50, "pct": -2},
                           "buy_below_2": {"type": "from_high", "pct": -10}}]}
    w = pr.resolve(plan, history)["watchlist"][0]
    assert w["buy_below"] < 102 and w["buy_below_2"] == round(102 * 0.9, 4)


def test_atr_stop(history):
    r = pr.resolve({"holdings": {"X": {"stop": {"type": "atr", "mult": 2}}}}, history)
    assert 90 < r["holdings"]["X"]["stop"] < 102


def test_missing_history_is_flagged_not_dropped_silently(no_history):
    r = pr.resolve({"holdings": {"X": {"stop": {"type": "trailing", "pct": 8}}}}, no_history)
    e = r["holdings"]["X"]
    assert "stop" not in e                      # never a rule dict left behind
    assert e["_unresolved"] == ["stop"]


def test_fallback_to_last_known_level(no_history):
    pr.set_fallback({"run_at": "2026-11-13T07:00:00", "levels": {"X": {"stop": 95.5}}})
    e = pr.resolve({"holdings": {"X": {"stop": {"type": "trailing", "pct": 8}}}}, no_history)["holdings"]["X"]
    assert e["stop"] == 95.5 and "_unresolved" not in e
    assert "Last known level" in e["_basis"]["stop"]


def test_bad_rule_never_raises(history):
    r = pr.resolve({"holdings": {"X": {"stop": {"type": "nonsense"}, "add_below": "abc"}}}, history)
    assert set(r["holdings"]["X"]["_unresolved"]) == {"stop", "add_below"}


def test_levels_snapshot_only_rule_levels(history):
    plan = {"holdings": {"X": {"stop": {"type": "trailing", "pct": 10}, "add_below": 90}}}
    snap = pr.levels_snapshot(pr.resolve(plan, history))
    assert list(snap["X"]) == ["stop"]
