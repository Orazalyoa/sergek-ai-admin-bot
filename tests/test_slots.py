from datetime import date, datetime, timedelta

from admin_bot.business import Business
from admin_bot.services import slots as sl
from tests.conftest import NOW


def test_day_slots_respect_hours_and_workdays(biz: Business) -> None:
    c, tz = biz.consultation, biz.tz
    mon = date(2026, 12, 7)
    s = sl.day_slots(c, mon, tz)
    assert s[0].hour == 10 and s[0].minute == 0
    assert s[-1] + timedelta(minutes=c.duration_minutes) <= datetime.combine(mon, c.end, tz)
    assert sl.day_slots(c, date(2026, 12, 13), tz) == []  # воскресенье — выходной


def test_min_notice_and_past_slots_excluded(biz: Business) -> None:
    c, tz = biz.consultation, biz.tz
    free = sl.free_slots(c, date(2026, 12, 7), tz, NOW, [])
    # сейчас 10:00 Алматы, min_notice=2ч → первый слот 12:00
    assert free[0].hour == 12
    assert all(s >= NOW + timedelta(hours=c.min_notice_hours) for s in free)


def test_busy_slot_excluded(biz: Business) -> None:
    c, tz = biz.consultation, biz.tz
    day = date(2026, 12, 8)
    first = sl.day_slots(c, day, tz)[0]
    free = sl.free_slots(c, day, tz, NOW, [sl.to_utc_naive(first)])
    assert first not in free


def test_off_grid_and_far_future_not_bookable(biz: Business) -> None:
    c, tz = biz.consultation, biz.tz
    assert not sl.is_bookable(c, datetime(2026, 12, 8, 10, 7, tzinfo=tz), NOW, tz)
    assert not sl.is_bookable(c, datetime(2026, 12, 8, 3, 0, tzinfo=tz), NOW, tz)
    assert not sl.is_bookable(c, datetime(2027, 2, 1, 10, 0, tzinfo=tz), NOW, tz)
    assert sl.is_bookable(c, datetime(2026, 12, 8, 10, 0, tzinfo=tz), NOW, tz)


def test_bookable_days_skip_weekends(biz: Business) -> None:
    days = sl.bookable_days(biz.consultation, biz.tz, NOW)
    assert days and all(d.weekday() in biz.consultation.workdays for d in days)
