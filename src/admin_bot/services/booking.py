"""Запись на консультацию. Все проверки — в коде, а не на стороне LLM."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_bot.business import Business
from admin_bot.db.models import Booking, User
from admin_bot.services import slots as sl
from admin_bot.utils import normalize_phone


class BookingError(Exception):
    """Ошибка с текстом, безопасным для показа клиенту."""


class SlotTaken(BookingError):
    def __init__(self) -> None:
        super().__init__("Это время только что заняли. Выберите, пожалуйста, другое.")


@dataclass(frozen=True)
class BookingRequest:
    user_id: int
    start: datetime  # aware
    name: str
    phone: str
    sphere: str
    task: str


class BookingService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], business: Business) -> None:
        self.sessions = sessions
        self.biz = business
        self.c = business.consultation
        self.tz = business.tz

    @staticmethod
    def now() -> datetime:
        return datetime.now(UTC)

    async def _busy(self, s: AsyncSession, day: date) -> list[datetime]:
        start = sl.to_utc_naive(datetime.combine(day, datetime.min.time(), tzinfo=self.tz))
        q = select(Booking.start_at).where(
            Booking.status == "active",
            Booking.start_at >= start,
            Booking.start_at < start + timedelta(days=1),
        )
        return list((await s.scalars(q)).all())

    async def free_slots(self, day: date) -> list[datetime]:
        async with self.sessions() as s:
            busy = await self._busy(s, day)
        return sl.free_slots(self.c, day, self.tz, self.now(), busy)

    async def available_days(self, limit: int = 10) -> list[date]:
        days = []
        for d in sl.bookable_days(self.c, self.tz, self.now()):
            if await self.free_slots(d):
                days.append(d)
                if len(days) >= limit:
                    break
        return days

    async def create(self, req: BookingRequest) -> Booking:
        name = " ".join(req.name.split())[:64]
        task = req.task.strip()[:1000]
        phone = normalize_phone(req.phone)
        if len(name) < 2:
            raise BookingError("Укажите, пожалуйста, имя.")
        if not phone:
            raise BookingError("Номер телефона выглядит некорректно. Пример: +7 705 123 45 67")
        if req.sphere not in self.biz.spheres:
            raise BookingError("Выберите сферу из списка.")
        if not sl.is_bookable(self.c, req.start, self.now(), self.tz):
            raise BookingError("На это время записаться нельзя. Выберите свободный слот.")

        async with self.sessions() as s:
            user = await s.get(User, req.user_id)
            if user is None or user.consent_at is None:
                raise BookingError("Нужно согласие на обработку персональных данных.")
            active = await s.scalar(
                select(func.count()).where(
                    Booking.user_id == req.user_id,
                    Booking.status == "active",
                    Booking.start_at >= sl.to_utc_naive(self.now()),
                )
            )
            if (active or 0) >= self.c.max_active_per_user:
                raise BookingError(
                    "У вас уже есть активные записи. Отмените одну, чтобы записаться снова."
                )
            booking = Booking(
                user_id=req.user_id,
                start_at=sl.to_utc_naive(req.start),
                name=name,
                phone=phone,
                sphere=req.sphere,
                task=task or "—",
            )
            s.add(booking)
            try:
                await s.commit()
            except IntegrityError as e:  # гонка: слот заняли параллельно
                await s.rollback()
                raise SlotTaken from e
            return booking

    async def user_bookings(self, user_id: int) -> list[Booking]:
        async with self.sessions() as s:
            q = (
                select(Booking)
                .where(
                    Booking.user_id == user_id,
                    Booking.status == "active",
                    Booking.start_at >= sl.to_utc_naive(self.now()),
                )
                .order_by(Booking.start_at)
            )
            return list((await s.scalars(q)).all())

    async def cancel(self, user_id: int, booking_id: int) -> Booking:
        """Отменяет запись. Чужую запись отменить нельзя — проверка по user_id."""
        async with self.sessions() as s:
            b = await s.get(Booking, booking_id)
            if b is None or b.user_id != user_id or b.status != "active":
                raise BookingError("Запись не найдена.")
            b.status = "cancelled"
            await s.commit()
            return b

    async def upcoming(self, days: int = 7) -> list[Booking]:
        now = sl.to_utc_naive(self.now())
        async with self.sessions() as s:
            q = (
                select(Booking)
                .where(
                    Booking.status == "active",
                    Booking.start_at >= now,
                    Booking.start_at < now + timedelta(days=days),
                )
                .order_by(Booking.start_at)
            )
            return list((await s.scalars(q)).all())

    def local(self, b: Booking) -> datetime:
        return sl.from_utc_naive(b.start_at, self.tz)

    def fmt(self, dt: datetime) -> str:
        days = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
        loc = dt.astimezone(self.tz)
        return f"{loc:%d.%m} ({days[loc.weekday()]}) в {loc:%H:%M}"
