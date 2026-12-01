"""Чистая логика расписания: генерация и проверка слотов. Без БД — легко тестировать."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from admin_bot.business import Consultation


def to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("ожидается datetime с часовым поясом")
    return dt.astimezone(UTC).replace(tzinfo=None)


def from_utc_naive(dt: datetime, tz: ZoneInfo) -> datetime:
    return dt.replace(tzinfo=UTC).astimezone(tz)


def day_slots(c: Consultation, day: date, tz: ZoneInfo) -> list[datetime]:
    """Все слоты рабочего дня (aware, в часовом поясе бизнеса)."""
    if day.weekday() not in c.workdays:
        return []
    step = timedelta(minutes=c.duration_minutes)
    cur = datetime.combine(day, c.start, tzinfo=tz)
    end = datetime.combine(day, c.end, tzinfo=tz)
    out = []
    while cur + step <= end:
        out.append(cur)
        cur += step
    return out


def is_bookable(c: Consultation, slot: datetime, now: datetime, tz: ZoneInfo) -> bool:
    """Слот — ровно на сетке рабочего дня, не раньше min_notice и не дальше days_ahead."""
    local = slot.astimezone(tz)
    if local not in day_slots(c, local.date(), tz):
        return False
    if slot < now + timedelta(hours=c.min_notice_hours):
        return False
    return local.date() <= now.astimezone(tz).date() + timedelta(days=c.days_ahead)


def free_slots(
    c: Consultation,
    day: date,
    tz: ZoneInfo,
    now: datetime,
    busy_utc: Iterable[datetime],
) -> list[datetime]:
    busy = set(busy_utc)
    return [
        s
        for s in day_slots(c, day, tz)
        if is_bookable(c, s, now, tz) and to_utc_naive(s) not in busy
    ]


def bookable_days(c: Consultation, tz: ZoneInfo, now: datetime) -> list[date]:
    today = now.astimezone(tz).date()
    return [
        d
        for d in (today + timedelta(days=i) for i in range(c.days_ahead + 1))
        if d.weekday() in c.workdays
    ]
