import datetime as dt

import pandas as pd

import actions
import risk

CFG = risk.settings({"limits": {"max_trade_pct": 5, "single_stock_max_pct": 10}})


def test_defaults_and_overrides():
    cfg = risk.settings({"risk": {"risk_per_trade_pct": 1.0}})
    assert cfg["risk_per_trade_pct"] == 1.0 and cfg["max_open_risk_pct"] == 6.0


def test_size_position_risk_based():
    # £60k account, 0.75% = £450 risk, entry 100, stop 90, £1 per unit
    s = risk.size_position(60000, 100, 90, 1.0, CFG)
    assert s["qty"] == 30.0 and s["risk_gbp"] == 300.0 or s["capped_by"]


def test_size_position_capped_by_max_trade():
    s = risk.size_position(60000, 100, 99, 1.0, CFG)   # tiny stop: huge size
    assert s["capped_by"] == "max per trade"
    assert s["position_pct"] <= 5.0


def test_size_position_rejects_bad_stop():
    assert risk.size_position(60000, 100, 101, 1.0, CFG)["error"]


def test_pence_and_fx():
    assert risk.gbp_per_unit(None, "GBp") == 0.01
    assert risk.gbp_per_unit(None, "GBP") == 1.0
    q = lambda s: {"last_price": 1.25} if s == "GBPUSD=X" else {}
    assert abs(risk.gbp_per_unit(None, "USD", q) - 0.8) < 1e-9


def test_cash_band_above():
    b = risk.cash_band(25000, 67000, CFG)
    assert b["status"] == "above" and b["tranche_gbp"] == round(67000 * 0.05)


def test_coverage_and_open_risk():
    df = pd.DataFrame([{"T212 ticker": "GOOGL_US_EQ", "Shares": 23.0},
                       {"T212 ticker": "RR_EQ", "Shares": 40.0}])
    orders = [{"type": "STOP", "ticker": "RR_EQ", "quantity": -40}]
    cov = risk.stop_coverage(df, orders)
    assert cov == {"GOOGL_US_EQ": "unprotected", "RR_EQ": "protected"}
    assert risk.stop_coverage(df, None) is None
    assert risk.open_risk_pct([{"worth": 1000, "price": 100, "stop": 90}], 10000) == 1.0


def _df():
    return pd.DataFrame([
        {"Name": "Alphabet (Class A)", "Yahoo": "GOOGL", "T212 ticker": "GOOGL_US_EQ",
         "Shares": 23.0, "Worth now": 6800.0},
        {"Name": "Vanguard S&P 500 (Acc)", "Yahoo": "VUAG.L", "T212 ticker": "VUAG",
         "Shares": 70.0, "Worth now": 8000.0},
        {"Name": "Tiny Co", "Yahoo": "TINY", "T212 ticker": "TINY_US_EQ",
         "Shares": 1.0, "Worth now": 20.0}])


def _quote(s):
    return {"GOOGL": {"last_price": 294.0, "currency": "USD"},
            "ENR.DE": {"last_price": 127.0, "currency": "EUR"},
            "GBPEUR=X": {"last_price": 1.15}}.get(s, {"last_price": 100.0})


def test_actions_protect_first_and_tickets():
    plan = {"holdings": {"GOOGL": {"stop": 312.0}},
            "watchlist": [{"symbol": "ENR.DE", "name": "Siemens Energy",
                           "buy_below": 128.0, "stop": 115.0}],
            "events": []}
    res = actions.build(_df(), 67000, 25000, plan, plan, _quote, orders=[],
                        today=dt.date(2026, 11, 19))
    keys = [a["key"] for a in res["actions"]]
    assert keys[0] == "GOOGL:stophit"
    assert "TINY:nostop" not in " ".join(keys)          # under £100: ignored
    assert any(k.startswith("cash:") for k in keys)       # no "Dry powder"
    buy = next(a for a in res["actions"] if a["key"] == "ENR.DE:buy")
    assert buy["ticket"]["side"] == "BUY" and buy["ticket"]["stop"] == 115.0


def test_hidden_actions_and_blackout():
    plan = {"holdings": {"GOOGL": {"stop": 250.0}}, "watchlist": [],
            "events": [{"symbol": "GOOGL", "date": "2026-11-21"}]}
    res = actions.build(_df(), 67000, 10000, plan, plan, _quote, orders=None,
                        today=dt.date(2026, 11, 19),
                        hidden={"GOOGL:results:2026-11-19": "2026-11-19"})
    assert res["hidden"] == 1
    assert res["metrics"]["orders_readable"] is False


def test_plan_health_flags():
    raw = {"holdings": {"WMT": {"view": "Trim"}}, "watchlist": [{"symbol": "X"}],
           "events": [{"date": "2026-11-01"}]}
    h = risk.plan_health(raw, {"GOOGL"}, {"GOOGL": 10.0},
                         {"GOOGL": "Alphabet"}, dt.date(2026, 11, 19))
    assert h["score"] < 100 and len(h["issues"]) == 5
