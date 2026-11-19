import holdings
import yahoo_data as yd


def test_mapping_prefers_current_short_name():
    assert yd.map_ticker("FVAC_US_EQ", "USD", "MP") == "MP"
    assert yd.map_ticker("FB_US_EQ", "USD", "META") == "META"
    assert yd.map_ticker("BRK.B_US_EQ", "USD") == "BRK-B"
    assert yd.map_ticker("RRl_EQ", "GBX") == "RR.L"
    assert yd.map_ticker("AIRp_EQ", "EUR") == "AIR.PA"


def test_units_and_price_check():
    assert holdings._units("GBX", "GBp") == 1.0 and holdings._units("GBP", "GBp") == 100.0
    assert holdings._units("EUR", "USD") is None
    assert holdings.price_check(1369.6, "GBX", {"last_price": 1372, "currency": "GBp"}) == "ok"
    assert holdings.price_check(37.84, "USD", {"last_price": 12.1, "currency": "USD"}) == "mismatch"


def test_build_positions_falls_back_to_working_symbol():
    quotes = {"FVAC": {"last_price": 12.0, "currency": "USD", "previous_close": 12.0},
              "MP": {"last_price": 37.9, "currency": "USD", "previous_close": 37.0}}
    pos = [{"instrument": {"ticker": "FVAC_US_EQ", "name": "MP Materials", "currency": "USD"},
            "quantity": 1, "currentPrice": 37.84, "walletImpact": {"currentValue": 30.0}}]
    # Trading 212's current shortName fixes the stale ticker
    df = holdings.build_positions(pos, {"FVAC_US_EQ": {"short_name": "MP"}},
                                  lambda s: quotes.get(s, {}))
    assert df.loc[0, "Yahoo"] == "MP" and df.loc[0, "Price check"] == "ok"
    # without it, the stale symbol fails the price check and is not trusted
    df = holdings.build_positions(pos, {}, lambda s: quotes.get(s, {}))
    assert df.loc[0, "Price check"] == "mismatch" and df.loc[0, "Today"] is None


def test_alternative_symbol_tried_when_short_name_is_wrong():
    quotes = {"MP": {"last_price": 37.9, "currency": "USD", "previous_close": 37.0}}
    pos = [{"instrument": {"ticker": "MP_US_EQ", "name": "MP Materials", "currency": "USD"},
            "quantity": 1, "currentPrice": 37.84, "walletImpact": {"currentValue": 30.0}}]
    df = holdings.build_positions(pos, {"MP_US_EQ": {"short_name": "MPX"}},
                                  lambda s: quotes.get(s, {}))
    assert df.loc[0, "Yahoo"] == "MP" and df.loc[0, "Price check"] == "ok"


def test_live_quote_uses_trading212_price():
    import pandas as pd
    df = pd.DataFrame([{"Yahoo": "RR.L", "Price now": 1369.6, "CCY": "GBX", "Price check": "ok"}])
    live = holdings.make_live_quote(df, lambda s: {"last_price": 1300, "currency": "GBp", "previous_close": 1340})
    q = live("RR.L")
    assert q["last_price"] == 1369.6 and q["source"] == "Trading 212" and q["previous_close"] == 1340


def test_plan_ignores_slivers_under_100_pounds():
    import pandas as pd
    import holdings
    df = pd.DataFrame([{"Yahoo": "GOOGL", "Worth now": 6800.0},
                       {"Yahoo": "WMT", "Worth now": 3.2},
                       {"Yahoo": "unmapped", "Worth now": 500.0}])
    assert holdings.planned_symbols(df) == {"GOOGL"}
    plan = {"holdings": {"GOOGL": {"stop": 300}, "WMT": {"stop": 122}},
            "watchlist": [{"symbol": "ENR.DE"}]}
    out = holdings.plan_for_positions(plan, df)
    assert set(out["holdings"]) == {"GOOGL"}
    assert out["watchlist"] == plan["watchlist"]
    assert holdings.plan_for_positions(plan, pd.DataFrame()) is plan
