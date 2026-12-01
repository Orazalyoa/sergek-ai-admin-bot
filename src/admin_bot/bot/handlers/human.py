"""Передача диалога менеджеру: он отвечает реплаем на уведомление, ответ уходит клиенту."""

from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, User

from admin_bot.bot import ui

router = Router(name="human")


class Human(StatesGroup):
    waiting = State()


def handoff_card(user: User, text: str) -> str:
    uname = f" @{escape(user.username)}" if user.username else ""
    return (
        f"🙋 <b>Клиент просит менеджера</b>\n{escape(user.full_name)}{uname}\n\n"
        f"{escape(text[:3000])}\n\n#u{user.id}\n<i>Ответьте реплаем на это сообщение — "
        "ответ получит клиент.</i>"
    )


async def notify_handoff(bot: Bot, deps: ui.Deps, user: User, text: str) -> None:
    await ui.notify_admins(bot, deps.cfg.admin_ids, handoff_card(user, text))


async def _ask(msg: Message, state: FSMContext) -> None:
    await state.set_state(Human.waiting)
    await msg.answer(
        "Напишите ваш вопрос одним сообщением — передам менеджеру, он ответит здесь же.",
        reply_markup=ui.ikb([[ui.act("✖️ Отмена", "cancel_flow")]]),
    )


@router.message(F.text == ui.BTN_HUMAN)
async def human_msg(msg: Message, state: FSMContext) -> None:
    await _ask(msg, state)


@router.callback_query(ui.Act.filter(F.name == "human"))
async def human_cb(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    if isinstance(cb.message, Message):
        await _ask(cb.message, state)


@router.message(Human.waiting, F.text, ~F.text.in_(ui.MENU_BUTTONS))
async def forward(msg: Message, state: FSMContext, deps: ui.Deps, bot: Bot) -> None:
    if not msg.from_user or not msg.text:
        return
    if len(msg.text) > deps.cfg.max_message_length:
        await msg.answer(f"Слишком длинно — до {deps.cfg.max_message_length} символов.")
        return
    await state.clear()
    await notify_handoff(bot, deps, msg.from_user, msg.text)
    await msg.answer("✅ Передал менеджеру. Ответ придёт в этот чат.", reply_markup=ui.main_menu())
