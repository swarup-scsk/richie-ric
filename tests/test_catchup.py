import datetime as dt

from build_report import full_run_missed

UTC = dt.timezone.utc


def _at(h, m, day=13):  # Fri 13 Nov 2026
    return dt.datetime(2026, 11, day, h, m, tzinfo=UTC)


def _ran(h, m, day=13):
    return {"run_at": _at(h, m, day).isoformat()}


def test_before_first_slot_nothing_due():
    assert not full_run_missed(None, _at(5, 30))


def test_morning_dropped_is_caught_up():
    assert full_run_missed(_ran(19, 34, day=12), _at(6, 17))


def test_morning_ran_late_counts():
    assert not full_run_missed(_ran(7, 10), _at(8, 17))


def test_one_report_a_day_no_afternoon_slot():
    assert not full_run_missed(_ran(5, 50), _at(13, 17))


def test_no_summary_at_all():
    assert full_run_missed(None, _at(9, 17))


def test_london_offset_timestamp_is_compared_in_utc():
    # 06:50 BST = 05:50 UTC, after the 05:45 slot
    s = {"run_at": "2026-06-12T06:50:00+01:00"}
    assert not full_run_missed(s, dt.datetime(2026, 6, 12, 8, 17, tzinfo=UTC))


def test_weekend_never_catches_up():
    assert not full_run_missed(None, _at(9, 17, day=14))
