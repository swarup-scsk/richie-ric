import pytest

import remote_store as rs


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("RR_PLAN_KEY", rs.new_key())
    monkeypatch.setenv("RICHIE_GITHUB_TOKEN", "test")
    vars_ = {}
    monkeypatch.setattr(rs, "_get_var", lambda n: vars_.get(n))
    monkeypatch.setattr(rs, "_put_var", lambda n, v: vars_.__setitem__(n, v))
    return vars_


def test_roundtrip_is_encrypted(store):
    rs.write_plan({"holdings": {"GOOGL": {}}}, None)
    assert "GOOGL" not in store["RR_PLAN"]                  # ciphertext only
    assert rs.read_plan()["holdings"] == {"GOOGL": {}}


def test_conflict_detected(store):
    p1 = rs.write_plan({"a": 1}, None)                      # rev 1
    rs.write_plan(dict(p1, a=2), p1["_rev"])                # someone else: rev 2
    with pytest.raises(rs.ConflictError):
        rs.write_plan(dict(p1, a=3), p1["_rev"])            # stale copy


def test_log_append_and_trim(store):
    for i in range(30):
        rs.append_log({"i": i}, keep=10)
    assert [r["i"] for r in rs.read_log()] == list(range(20, 30))


def test_wrong_key_fails_clearly(store, monkeypatch):
    rs.write_plan({"a": 1}, None)
    monkeypatch.setenv("RR_PLAN_KEY", rs.new_key())
    with pytest.raises(rs.StoreError):
        rs.read_plan()
