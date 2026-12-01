"""Свободный текст: ответ нейросети (если подключена) или FAQ по ключевым словам."""

from __future__ import annotations

import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction, ChatType
from aiogram.types import Message

from admin_bot.bot import ui
from admin_bot.bot.handlers.booking import notify_booked, notify_cancelled
from admin_bot.bot.handlers.human import notify_handoff
from admin_bot.llm import tools
from admin_bot.llm.base import FALLBACK_TEXT
from admin_bot.services import knowledge as kb
from admin_bot.utils import split_text

log = logging.getLogger(__name__)
router = Router(name="chat")
router.message.filter(F.chat.type == ChatType.PRIVATE)


@router.message(F.text, ~F.text.startswith("/"))
async def free_text(msg: Message, deps: ui.Deps, bot: Bot) -> None:
    text = (msg.text or "").strip()
    user = msg.from_user
    if not text or user is None:
        return
    if len(text) > deps.cfg.max_message_length:
        await msg.answer(f"Сообщение слишком длинное — до {deps.cfg.max_message_length} символов.")
        return

    if deps.llm is None or await deps.users.tokens_today() >= deps.cfg.llm_daily_token_budget:
        await _offline_answer(msg, deps, text)
        return

    await bot.send_chat_action(msg.chat.id, ChatAction.TYPING)
    ctx = tools.ToolContext(
        user_id=user.id,
        booking=deps.booking,
        on_booked=lambda b: notify_booked(bot, deps, b),
        on_cancelled=lambda b: notify_cancelled(bot, deps, b),
        on_human=lambda reason: notify_handoff(bot, deps, user, f"{reason}\n\nПоследнее: {text}"),
    )
    history = await deps.users.history(user.id, deps.cfg.llm_history_messages)
    try:
        result = await deps.llm.run(
            kb.system_prompt(deps.biz),
            [*history, ("user", text)],
            tools.tool_specs(),
            lambda name, args: tools.execute(ctx, name, args),
        )
    except Exception:
        log.exception("LLM error")  # детали — только в лог, клиенту — вежливый ответ
        await msg.answer(FALLBACK_TEXT, reply_markup=ui.cta_kb())
        return

    await deps.users.add_tokens(result.tokens)
    await deps.users.add_messages(
        user.id, [("user", text), ("assistant", result.text)], keep=deps.cfg.llm_history_messages
    )
    # parse_mode=None: ответ модели не интерпретируется как HTML (нет инъекций и ошибок разметки)
    for part in split_text(result.text):
        await msg.answer(part, parse_mode=None)


async def _offline_answer(msg: Message, deps: ui.Deps, text: str) -> None:
    item = kb.match_faq(deps.biz, text)
    if item:
        await msg.answer(f"<b>{escape(item.q)}</b>\n{escape(item.a)}", reply_markup=ui.cta_kb())
        return
    await msg.answer(
        "Я пока отвечаю на частые вопросы и записываю на бесплатный разбор. "
        "Выберите пункт меню или передайте вопрос менеджеру 👇",
        reply_markup=ui.cta_kb(),
    )


@router.message()
async def other(msg: Message) -> None:
    await msg.answer("Я понимаю только текст 🙂 Выберите пункт меню.", reply_markup=ui.main_menu())
