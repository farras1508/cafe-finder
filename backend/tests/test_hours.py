from datetime import datetime

from app.hours import is_open_now

MON_10AM = datetime(2026, 12, 21, 10, 0)   # a Monday
SUN_1AM = datetime(2026, 12, 27, 1, 0)     # a Sunday, just after midnight


def test_simple_weekday_hours():
    assert is_open_now("Mo-Fr 08:00-22:00", MON_10AM) is True
    assert is_open_now("Sa,Su 08:00-22:00", MON_10AM) is False


def test_later_rule_overrides():
    assert is_open_now("Mo-Su 08:00-22:00; Mo off", MON_10AM) is False


def test_past_midnight_counts_for_next_day():
    assert is_open_now("Sa 18:00-02:00", SUN_1AM) is True


def test_unknown_or_complex_is_none():
    assert is_open_now(None, MON_10AM) is None
    assert is_open_now("Mo-Fr 08:00-17:00; PH off", MON_10AM) is None


def test_24_7():
    assert is_open_now("24/7", SUN_1AM) is True