import datetime as dt

import render_report_email as rre


def _model(**kw):
    m = {"generated_at": "Fri 13 Nov 2026, 05:47 GMT",
         "snapshot": {"account_value": 10000, "day_gbp": -50, "day_pct": -0.5,
                      "pnl_gbp": 800, "pnl_pct": 8.7, "cash_free": 900,
                      "cash_pct": 9},
         "holdings": [{"Name": "Rolls-Royce", "Symbol": "RR.L", "Weight %": 9,
                       "Gain/Loss %": 12.0, "Off 52w high %": -6.0}],
         "considerations": {"sell": [], "buy": []}, "findings": [],
         "ideas": [{"symbol": "RR.L", "name": "Rolls-Royce", "upside": 10,
                    "tags": []}], "proposals": [], "crossed": [], "events": []}
    m.update(kw)
    return m


def test_quiet_day_verdict():
    assert rre.verdict(_model())[0] == "Nothing needs you today"


def test_crossed_and_proposals_count():
    m = _model(crossed=[{"name": "Airbus", "symbol": "AIR.PA",
                         "label": "Stop hit: sell per plan", "price": 165.0,
                         "level": 168.0}])
    assert rre.verdict(m)[0] == "1 thing needs you"
    assert "Stop hit" in rre.render(m)


def test_no_scripts_and_escaped(monkeypatch):
    monkeypatch.setenv("APP_URL", "https://rr.example.app/")
    m = _model(findings=[{"severity": "high", "headline": "<script>x</script>",
                          "detail": ""}])
    out = rre.render(m)
    assert "<script>" not in out
    assert "https://rr.example.app/?symbol=RR.L" in out


def test_links_fall_back_to_yahoo(monkeypatch):
    monkeypatch.delenv("APP_URL", raising=False)
    assert "finance.yahoo.com/quote/RR.L" in rre.render(_model())


def test_upcoming_window():
    m = _model(events=[{"date": "2026-11-20", "event": "Walmart results",
                        "gap_risk": "High"},
                       {"date": "2027-01-30", "event": "Too far"}])
    out = rre.render(m, today=dt.date(2026, 11, 13))
    assert "Walmart results" in out and "Too far" not in out


def test_holdings_list_not_in_email():
    out = rre.render(_model())
    assert "Every holding" not in out and "Ideas to research" in out
