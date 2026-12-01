"""Админ-панель. Доступ только для ADMIN_IDS (фильтр на весь роутер)."""

from __future__ import annotations

import asyncio
import logging
import re
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin_bot.bot import ui

log = logging.getLogger(__name__)
USER_TAG = re.compile(r"#u(\d+)")


class Admin(StatesGroup):
    broadcast = State()
    broadcast_confirm = State()


def build_router(admin_ids: frozenset[int]) -> Router:
    router = Router(name="admin")
    router.message.filter(F.from_user.id.in_(admin_ids))
    router.callback_query.filter(F.from_user.id.in_(admin_ids))
    _register(router)
    return router


def _panel() -> InlineKeyboardMarkup:
    return ui.ikb(
        [
            [ui.act("📋 Записи на 7 дней", "adm_upcoming")],
            [ui.act("📊 Статистика", "adm_stats"), ui.act("📣 Рассылка", "adm_broadcast")],
        ]
    )


def _register(router: Router) -> None:
    @router.message(Command("admin"))
    async def panel(msg: Message, state: FSMContext) -> None:
        await state.clear()
        await msg.answer("<b>Панель администратора</b>", reply_markup=_panel())

    @router.callback_query(ui.Act.filter(F.name == "adm_upcoming"))
    async def upcoming(cb: CallbackQuery, deps: ui.Deps) -> None:
        await cb.answer()
        items = await deps.booking.upcoming()
        if not items:
            text = "Записей на 7 дней нет."
        else:
            text = "<b>Записи на 7 дней:</b>\n\n" + "\n\n".join(
                f"🕒 {deps.booking.fmt(deps.booking.local(b))} · №{b.id}\n"
                f"👤 {escape(b.name)} — {escape(b.phone)}\n🏢 {escape(b.sphere)}\n"
                f"📝 {escape(b.task[:200])}"
                for b in items
            )
        if isinstance(cb.message, Message):
            for part in _chunks(text):
                await cb.message.answer(part)

    @router.callback_query(ui.Act.filter(F.name == "adm_stats"))
    async def stats(cb: CallbackQuery, deps: ui.Deps) -> None:
        await cb.answer()
        st = await deps.users.stats()
        tokens = await deps.users.tokens_today()
        mode = deps.cfg.llm_provider if deps.llm else "без нейросети"
        if isinstance(cb.message, Message):
            await cb.message.answer(
                f"<b>Статистика</b>\n\n👥 Пользователей: {st['users']}\n"
                f"✅ Дали согласие: {st['consented']}\n📅 Предстоящих записей: {st['upcoming']}\n"
                f"📈 Всего записей: {st['bookings_total']}\n\n🤖 Режим: {escape(mode)}\n"
                f"🔢 Токенов сегодня: {tokens} / {deps.cfg.llm_daily_token_budget}"
            )

    @router.callback_query(ui.Act.filter(F.name == "adm_broadcast"))
    async def broadcast_start(cb: CallbackQuery, state: FSMContext) -> None:
        await cb.answer()
        await state.set_state(Admin.broadcast)
        if isinstance(cb.message, Message):
            await cb.message.answer(
                "Пришлите сообщение для рассылки (текст/фото/видео). /cancel — отмена."
            )

    @router.message(Admin.broadcast, ~F.text.startswith("/"))
    async def broadcast_preview(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
        n = len(await deps.users.broadcast_targets())
        await state.update_data(mid=msg.message_id, chat=msg.chat.id)
        await state.set_state(Admin.broadcast_confirm)
        await msg.answer(
            f"Отправить это сообщение {n} пользователям?",
            reply_markup=ui.ikb(
                [[ui.act("📣 Отправить", "adm_send"), ui.act("Отмена", "cancel_flow")]]
            ),
        )

    @router.callback_query(Admin.broadcast_confirm, ui.Act.filter(F.name == "adm_send"))
    async def broadcast_send(cb: CallbackQuery, state: FSMContext, deps: ui.Deps, bot: Bot) -> None:
        data = await state.get_data()
        await state.clear()
        await cb.answer("Рассылка запущена")
        targets = await deps.users.broadcast_targets()
        # фоновая задача, чтобы не блокировать админа; скорость < лимитов Telegram
        task = asyncio.create_task(
            _broadcast(bot, deps, targets, data["chat"], data["mid"], cb.from_user.id)
        )
        _background.add(task)
        task.add_done_callback(_background.discard)

    # Ответ менеджера клиенту: реплай на уведомление бота с меткой #u<id>
    @router.message(
        F.reply_to_message.from_user.is_bot,
        F.reply_to_message.text.regexp(USER_TAG, mode="search")
        | F.reply_to_message.caption.regexp(USER_TAG, mode="search"),
    )
    async def reply_to_client(msg: Message, bot: Bot) -> None:
        src = msg.reply_to_message
        if src is None or src.from_user is None or src.from_user.id != bot.id:
            return
        found = USER_TAG.findall(src.text or src.caption or "")
        if not found:
            return
        user_id = int(found[-1])
        try:
            await bot.send_message(user_id, "💬 <b>Ответ менеджера:</b>")
            await bot.copy_message(user_id, msg.chat.id, msg.message_id)
            await msg.reply("✅ Отправлено клиенту")
        except TelegramForbiddenError:
            await msg.reply("⚠️ Клиент заблокировал бота.")


_background: set[asyncio.Task[None]] = set()


async def _broadcast(
    bot: Bot, deps: ui.Deps, targets: list[int], chat: int, mid: int, admin: int
) -> None:
    ok = fail = 0
    for uid in targets:
        for _ in range(2):
            try:
                await bot.copy_message(uid, chat, mid)
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except TelegramForbiddenError:
                await deps.users.set_blocked(uid)
                fail += 1
                break
            except Exception:
                log.warning("broadcast: ошибка отправки")
                fail += 1
                break
        await asyncio.sleep(0.05)  # ~20 сообщений/сек — ниже лимита Telegram
    try:
        await bot.send_message(admin, f"📣 Рассылка завершена: ✅ {ok}, ⚠️ {fail}")
    except Exception:
        log.warning("broadcast: не удалось отправить отчёт")


def _chunks(text: str, limit: int = 4000) -> list[str]:
    # режем по двойному переводу строки, чтобы не разорвать HTML-теги
    parts, cur = [], ""
    for block in text.split("\n\n"):
        if cur and len(cur) + len(block) + 2 > limit:
            parts.append(cur)
            cur = ""
        cur = f"{cur}\n\n{block}" if cur else block
    if cur:
        parts.append(cur)
    return parts
