import portfolio_facts as pf


def test_holding_status():
    assert pf.holding_status(95, {"stop": 100})[0] == "Stop hit: sell per plan"
    assert pf.holding_status(102, {"stop": 100})[1] == "warning"        # near stop
    assert pf.holding_status(150, {"stop": 100, "trim_above": 140})[0] == "Trim zone"
    assert pf.holding_status(None, {"stop": 100})[0] == "No price"


def test_unchecked_stop_warns():
    label, sev = pf.holding_status(120, {"_unresolved": ["stop"]})
    assert label.startswith("Stop not checked") and sev == "warning"


def test_watch_status():
    assert pf.watch_status(90, {"buy_below": 95})[0] == "Buy zone"
    assert pf.watch_status(80, {"buy_below": 95, "buy_below_2": 85})[0] == "Second buy zone"
    assert pf.watch_status(60, {"buy_below": 95, "stop": 70})[0] == "Below stop: plan void"
    assert pf.watch_status(97, {"buy_below": 95})[0] == "Near buy zone"
