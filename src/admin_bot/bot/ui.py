"""Клавиатуры, callback-данные и общие зависимости."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime

from aiogram import Bot
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from admin_bot.business import Business
from admin_bot.config import Settings
from admin_bot.llm.base import LLMProvider
from admin_bot.services.booking import BookingService
from admin_bot.services.users import UserService

log = logging.getLogger(__name__)


@dataclass
class Deps:
    cfg: Settings
    biz: Business
    booking: BookingService
    users: UserService
    llm: LLMProvider | None


# --- кнопки главного меню (reply-клавиатура) ---
BTN_BOOK = "📅 Записаться на разбор"
BTN_SERVICES = "💼 Услуги и цены"
BTN_PROCESS = "⚙️ Как работаем"
BTN_FAQ = "❓ Вопросы"
BTN_MY = "🗓 Мои записи"
BTN_HUMAN = "👤 Связаться с менеджером"
BTN_CONTACTS = "📞 Контакты"
MENU_BUTTONS = {BTN_BOOK, BTN_SERVICES, BTN_PROCESS, BTN_FAQ, BTN_MY, BTN_HUMAN, BTN_CONTACTS}


def main_menu() -> ReplyKeyboardMarkup:
    rows = [[BTN_BOOK], [BTN_SERVICES, BTN_PROCESS], [BTN_FAQ, BTN_MY], [BTN_HUMAN, BTN_CONTACTS]]
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t) for t in r] for r in rows],
        resize_keyboard=True,
        input_field_placeholder="Задайте вопрос или выберите пункт меню",
    )


def phone_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Отправить мой номер", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


class Act(CallbackData, prefix="a"):
    """Простые действия: book, human, cancel_flow, consent, confirm, change_time, adm_*."""

    name: str


class SphereCb(CallbackData, prefix="sp"):
    i: int


class DayCb(CallbackData, prefix="d"):
    d: str  # YYYYMMDD


class SlotCb(CallbackData, prefix="s"):
    ts: int  # unix timestamp


class CancelCb(CallbackData, prefix="c"):
    id: int


def ikb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t, callback_data=d) for t, d in r] for r in rows
        ]
    )


def act(text: str, name: str) -> tuple[str, str]:
    return text, Act(name=name).pack()


def cta_kb() -> InlineKeyboardMarkup:
    return ikb([[act(BTN_BOOK, "book")], [act(BTN_HUMAN, "human")]])


def spheres_kb(spheres: list[str]) -> InlineKeyboardMarkup:
    rows = [[(s, SphereCb(i=i).pack())] for i, s in enumerate(spheres)]
    return ikb([*rows, [act("✖️ Отмена", "cancel_flow")]])


def days_kb(days: list[date]) -> InlineKeyboardMarkup:
    names = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
    btns = [(f"{d:%d.%m} {names[d.weekday()]}", DayCb(d=f"{d:%Y%m%d}").pack()) for d in days]
    rows = [btns[i : i + 3] for i in range(0, len(btns), 3)]
    return ikb([*rows, [act("✖️ Отмена", "cancel_flow")]])


def slots_kb(slots: list[datetime]) -> InlineKeyboardMarkup:
    btns = [(f"{s:%H:%M}", SlotCb(ts=int(s.timestamp())).pack()) for s in slots]
    rows = [btns[i : i + 4] for i in range(0, len(btns), 4)]
    return ikb([*rows, [act("⬅️ Другой день", "change_time"), act("✖️ Отмена", "cancel_flow")]])


async def notify_admins(bot: Bot, admin_ids: frozenset[int], text: str) -> None:
    for aid in admin_ids:
        try:
            await bot.send_message(aid, text)
        except Exception:
            log.warning("не удалось уведомить администратора")
        await asyncio.sleep(0.05)
