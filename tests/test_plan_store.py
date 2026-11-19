import datetime as dt

import plan_store


def _prop(**kw):
    p = {"key": "RR.L:event:2026-11-12", "id": "abc", "symbol": "RR.L", "list": "watchlist",
         "field": "buy_below", "new_rule": 1340, "created": "2026-11-12T07:00:00+00:00",
         "expires": "2099-01-01T00:00:00+00:00"}
    p.update(kw)
    return p


def test_apply_approve_and_reject():
    plan = {"watchlist": [{"symbol": "RR.L", "buy_below": 1250}]}
    new, log = plan_store.apply_decision(plan, _prop(), "approve")
    assert new["watchlist"][0]["buy_below"] == 1340 and log["before"] == 1250
    assert plan["watchlist"][0]["buy_below"] == 1250            # original untouched
    new2, _ = plan_store.apply_decision(plan, _prop(), "reject")
    assert new2["watchlist"][0]["buy_below"] == 1250 and new2["decided"][0]["action"] == "reject"


def test_pending_skips_decided_and_expired():
    plan = {"decided": [{"key": "A"}]}
    docs = {"items": [_prop(key="A", symbol="X"), _prop(key="B", symbol="Y", expires="2000-01-01"),
                      _prop(key="C", symbol="Z")]}
    assert [p["key"] for p in plan_store.pending(plan, docs)] == ["C"]


def test_move_bought_and_remove():
    plan = {"holdings": {}, "watchlist": [{"symbol": "AIR.PA", "name": "Airbus", "stop": 168, "buy_below": 185}]}
    new, moved = plan_store.move_bought_to_holdings(plan, {"AIR.PA"})
    assert moved == ["Airbus"] and new["holdings"]["AIR.PA"]["stop"] == 168 and not new["watchlist"]
    assert plan_store.remove_entry(new, "AIR.PA", "holding")["holdings"] == {}


def test_pending_drops_proposals_for_sold_stocks():
    import plan_store
    doc = {"items": [
        {"key": "a", "symbol": "WMT", "field": "stop", "created": "2026-11-10",
         "expires": "2099-01-01"},
        {"key": "b", "symbol": "ENR.DE", "field": "buy_below",
         "created": "2026-11-10", "expires": "2099-01-01"},
        {"key": "c", "symbol": "GOOGL", "field": "stop", "created": "2026-11-10",
         "expires": "2099-01-01"}]}
    plan = {"watchlist": [{"symbol": "ENR.DE"}]}
    got = {p["symbol"] for p in plan_store.pending(plan, doc, owned={"GOOGL"})}
    assert got == {"ENR.DE", "GOOGL"}
    assert len(plan_store.pending(plan, doc)) == 3
