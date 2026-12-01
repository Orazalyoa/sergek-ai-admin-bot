"""Белый список функций, которые может вызывать LLM.

Безопасность: user_id берётся из Telegram (ToolContext), а НЕ из ответа модели,
поэтому через prompt injection нельзя увидеть или отменить чужие записи.
Аргументы строго валидируются pydantic-моделями.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from admin_bot.db.models import Booking
from admin_bot.services.booking import BookingError, BookingRequest, BookingService

log = logging.getLogger(__name__)


class GetFreeSlots(BaseModel):
    """Свободное время для звонка. Без date — список ближайших дней со свободными слотами."""

    date: str | None = Field(default=None, description="Дата YYYY-MM-DD")


class BookConsultation(BaseModel):
    """Записать клиента на бесплатный созвон. Только после подтверждения клиентом всех данных."""

    slot: str = Field(description="Время из get_free_slots, формат YYYY-MM-DD HH:MM")
    name: str = Field(max_length=64)
    phone: str = Field(max_length=32)
    sphere: str = Field(description="Одна из сфер из списка")
    task: str = Field(max_length=1000, description="Кратко: какую задачу хочет автоматизировать")


class MyBookings(BaseModel):
    """Активные записи текущего клиента."""


class CancelBooking(BaseModel):
    """Отменить запись текущего клиента по номеру."""

    booking_id: int = Field(ge=1)


class CallHuman(BaseModel):
    """Передать диалог живому менеджеру (сложный вопрос, жалоба, просьба клиента)."""

    reason: str = Field(max_length=500)


TOOLS: dict[str, type[BaseModel]] = {
    "get_free_slots": GetFreeSlots,
    "book_consultation": BookConsultation,
    "my_bookings": MyBookings,
    "cancel_booking": CancelBooking,
    "call_human": CallHuman,
}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


def tool_specs() -> list[ToolSpec]:
    specs = []
    for name, model in TOOLS.items():
        schema = model.model_json_schema()
        schema.pop("title", None)
        schema.pop("description", None)
        specs.append(ToolSpec(name, (model.__doc__ or "").strip(), schema))
    return specs


@dataclass
class ToolContext:
    user_id: int
    booking: BookingService
    on_booked: Callable[[Booking], Awaitable[None]]
    on_cancelled: Callable[[Booking], Awaitable[None]]
    on_human: Callable[[str], Awaitable[None]]


async def execute(ctx: ToolContext, name: str, raw_args: Any) -> str:
    """Выполняет инструмент и всегда возвращает JSON-строку (ошибки — тоже JSON, без трейсбеков)."""
    model = TOOLS.get(name)
    if model is None:
        return _j(error=f"unknown tool {name}")
    try:
        args = model.model_validate(raw_args if isinstance(raw_args, dict) else {})
        return await _run(ctx, args)
    except ValidationError as e:
        return _j(
            error="invalid arguments", details=e.errors(include_url=False, include_input=False)
        )
    except BookingError as e:
        return _j(error=str(e))
    except Exception:
        log.exception("tool %s failed", name)
        return _j(error="internal error, offer the client to contact a manager")


async def _run(ctx: ToolContext, args: BaseModel) -> str:
    bs = ctx.booking
    match args:
        case GetFreeSlots(date=None):
            days = await bs.available_days()
            return _j(timezone=bs.biz.timezone, days=[d.isoformat() for d in days])
        case GetFreeSlots(date=str(d)):
            try:
                day = date.fromisoformat(d)
            except ValueError:
                return _j(error="date must be YYYY-MM-DD")
            slots = await bs.free_slots(day)
            return _j(date=d, free=[f"{s:%Y-%m-%d %H:%M}" for s in slots])
        case BookConsultation():
            try:
                start = datetime.strptime(args.slot, "%Y-%m-%d %H:%M").replace(tzinfo=bs.tz)
            except ValueError:
                return _j(error="slot must be 'YYYY-MM-DD HH:MM'")
            if not await _has_consent(ctx):
                return _j(
                    error="consent_required",
                    hint="Ask the client to press the '📅 Записаться на разбор' button "
                    "to accept the personal data policy and book.",
                )
            b = await bs.create(
                BookingRequest(ctx.user_id, start, args.name, args.phone, args.sphere, args.task)
            )
            await ctx.on_booked(b)
            return _j(ok=True, booking_id=b.id, when=bs.fmt(bs.local(b)))
        case MyBookings():
            items = await bs.user_bookings(ctx.user_id)
            return _j(bookings=[{"id": b.id, "when": bs.fmt(bs.local(b))} for b in items])
        case CancelBooking():
            b = await bs.cancel(ctx.user_id, args.booking_id)
            await ctx.on_cancelled(b)
            return _j(ok=True)
        case CallHuman():
            await ctx.on_human(args.reason)
            return _j(ok=True, note="Manager notified, they will reply in this chat.")
    return _j(error="unsupported")


async def _has_consent(ctx: ToolContext) -> bool:
    from admin_bot.services.users import UserService

    return await UserService(ctx.booking.sessions).has_consent(ctx.user_id)


def _j(**kw: Any) -> str:
    return json.dumps(kw, ensure_ascii=False, default=str)
