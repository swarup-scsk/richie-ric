import datetime as dt

import pandas as pd

import pipeline
import plan_store


def test_reconcile():
    raw = {"holdings": {"AZN.L": {"stop": 1}, "WMT": {}},
           "watchlist": [{"symbol": "AIR.PA", "stop": 168, "buy_below": 185}]}
    plan, flags = pipeline.reconcile(raw, {"WMT", "AIR.PA"})
    assert "AZN.L" not in plan["holdings"] and flags["not_owned"] == ["AZN.L"]
    assert plan["holdings"]["AIR.PA"]["stop"] == 168 and "buy_below" not in plan["holdings"]["AIR.PA"]
    assert raw["holdings"]["AZN.L"]                      # file copy untouched


def test_results_dates():
    today = dt.date.today()
    lookup = {"GOOGL": today + dt.timedelta(days=3), "MDB": today + dt.timedelta(days=90)}.get
    ev = pipeline.find_results_dates({"holdings": {"GOOGL": {}}}, {"GOOGL": "Alphabet", "MDB": "MongoDB"},
                                     {"GOOGL": 15, "MDB": 3}, lookup=lookup)
    assert [e["symbol"] for e in ev] == ["GOOGL"] and ev[0]["source"] == "auto"


def test_crossed_levels():
    plan = {"holdings": {"AIR.PA": {"stop": 168}}, "watchlist": [{"symbol": "ENR.DE", "buy_below": 128}]}
    q = {"AIR.PA": 160, "ENR.DE": 127}
    out = pipeline.crossed_levels(plan, lambda s: {"last_price": q[s]}, {})
    assert {a["label"] for a in out} == {"Stop hit: sell per plan", "Buy zone"}


def test_lookthrough():
    df = pd.DataFrame([{"Name": "Vanguard S&P 500 (Acc)", "Yahoo": "VUAG.L", "Worth now": 2000.0},
                       {"Name": "Alphabet", "Yahoo": "GOOGL", "Worth now": 1500.0}])
    out = pipeline.fund_lookthrough(df, 10000, top_holdings=lambda s: {"GOOG": 0.02, "GOOGL": 0.02})
    assert out["GOOGL"]["direct"] == 15.0 and out["GOOGL"]["funds"] == 0.8


def test_apply_new_events_dedupes_and_prunes():
    old = (dt.date.today() - dt.timedelta(days=40)).isoformat()
    plan = {"events": [{"symbol": "X", "date": old, "source": "auto"}]}
    new, n = plan_store.apply_new_events(plan, [{"symbol": "Y", "date": "2099-01-01"}] * 2)
    assert n == 1 and len(new["events"]) == 1
