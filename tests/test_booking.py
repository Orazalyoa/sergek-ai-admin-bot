import asyncio
from datetime import datetime

import pytest

from admin_bot.services.booking import BookingError, BookingRequest, BookingService, SlotTaken
from admin_bot.services.users import UserService


def req(b: BookingService, user_id: int, hour: int = 10, day: int = 8) -> BookingRequest:
    return BookingRequest(
        user_id=user_id,
        start=datetime(2026, 12, day, hour, 0, tzinfo=b.tz),
        name="Иван",
        phone="8 705 123 45 67",
        sphere=b.biz.spheres[0],
        task="Автоматизировать запись клиентов",
    )


async def test_requires_consent(booking: BookingService, users: UserService) -> None:
    await users.touch(1, "A", None)
    with pytest.raises(BookingError, match="согласие"):
        await booking.create(req(booking, 1))


async def test_create_and_phone_normalized(booking: BookingService, users: UserService) -> None:
    await users.give_consent(1)
    b = await booking.create(req(booking, 1))
    assert b.phone == "+77051234567"
    assert [x.id for x in await booking.user_bookings(1)] == [b.id]


async def test_double_booking_prevented(booking: BookingService, users: UserService) -> None:
    await users.give_consent(1)
    await users.give_consent(2)
    await booking.create(req(booking, 1))
    with pytest.raises(BookingError):
        await booking.create(req(booking, 2))


async def test_concurrent_booking_one_wins(booking: BookingService, users: UserService) -> None:
    await users.give_consent(1)
    await users.give_consent(2)
    results = await asyncio.gather(
        booking.create(req(booking, 1)), booking.create(req(booking, 2)), return_exceptions=True
    )
    assert sum(not isinstance(r, Exception) for r in results) == 1
    assert any(isinstance(r, SlotTaken | BookingError) for r in results)


async def test_cannot_cancel_foreign_booking(booking: BookingService, users: UserService) -> None:
    await users.give_consent(1)
    b = await booking.create(req(booking, 1))
    with pytest.raises(BookingError):
        await booking.cancel(2, b.id)
    await booking.cancel(1, b.id)
    # после отмены слот снова свободен
    await users.give_consent(2)
    await booking.create(req(booking, 2))


async def test_max_active_per_user(booking: BookingService, users: UserService) -> None:
    await users.give_consent(1)
    await booking.create(req(booking, 1, hour=10))
    await booking.create(req(booking, 1, hour=11))
    with pytest.raises(BookingError, match="активные"):
        await booking.create(req(booking, 1, hour=12))


async def test_invalid_input_rejected(booking: BookingService, users: UserService) -> None:
    await users.give_consent(1)
    bad = req(booking, 1)
    for patch in ({"phone": "123"}, {"name": " "}, {"sphere": "Хакеры"}):
        with pytest.raises(BookingError):
            await booking.create(BookingRequest(**{**bad.__dict__, **patch}))
    with pytest.raises(BookingError):
        await booking.create(req(booking, 1, day=13))  # воскресенье


async def test_delete_me_removes_everything(booking: BookingService, users: UserService) -> None:
    await users.give_consent(1)
    await booking.create(req(booking, 1))
    await users.add_messages(1, [("user", "hi"), ("assistant", "hello")], keep=10)
    await users.delete_all(1)
    assert await booking.user_bookings(1) == []
    assert await users.history(1, 10) == []
    assert not await users.has_consent(1)


async def test_history_is_trimmed(users: UserService) -> None:
    await users.touch(1, "A", None)
    for i in range(10):
        await users.add_messages(1, [("user", f"q{i}"), ("assistant", f"a{i}")], keep=4)
    h = await users.history(1, 50)
    assert [c for _, c in h] == ["q8", "a8", "q9", "a9"]
