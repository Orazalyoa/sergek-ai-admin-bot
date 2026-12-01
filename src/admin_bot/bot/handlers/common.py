from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from admin_bot.bot import ui
from admin_bot.services import knowledge as kb

router = Router(name="common")

PRIVACY = (
    "<b>Обработка персональных данных</b>\n\n"
    "Для записи мы сохраняем имя, телефон, сферу бизнеса и описание задачи. "
    "Данные используются только для связи с вами по вашей заявке, не передаются третьим лицам "
    "и хранятся на сервере компании. "
    "Текст переписки может обрабатываться нейросетью для ответа.\n\n"
    "Удалить все свои данные можно в любой момент командой /delete_me."
)


@router.message(CommandStart())
async def start(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    name = escape(msg.from_user.first_name) if msg.from_user else ""
    await msg.answer(
        f"Здравствуйте, {name}! 👋\n\n"
        f"Я — AI-администратор <b>{escape(deps.biz.name)}</b>. "
        "Мы внедряем ИИ, который продаёт и отвечает клиентам 24/7: AI-агенты, чат-боты, "
        "интеграции и отчёты.\n\n"
        "Задайте вопрос или запишитесь на <b>бесплатный разбор</b> вашей задачи 👇",
        reply_markup=ui.main_menu(),
    )


@router.message(Command("help"))
async def help_(msg: Message) -> None:
    await msg.answer(
        "/start — главное меню\n/book — записаться на разбор\n/my — мои записи\n"
        "/privacy — обработка данных\n/delete_me — удалить мои данные\n/cancel — отменить действие",
        reply_markup=ui.main_menu(),
    )


@router.message(Command("privacy"))
async def privacy(msg: Message) -> None:
    await msg.answer(PRIVACY)


@router.message(Command("cancel"))
async def cancel(msg: Message, state: FSMContext) -> None:
    await state.clear()
    await msg.answer("Действие отменено.", reply_markup=ui.main_menu())


@router.callback_query(ui.Act.filter(F.name == "cancel_flow"))
async def cancel_cb(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if isinstance(cb.message, Message):
        await cb.message.edit_text("Действие отменено.")
    await cb.answer()


@router.message(Command("delete_me"))
async def delete_me(msg: Message) -> None:
    await msg.answer(
        "Удалить все ваши данные (записи, историю переписки)? Это действие необратимо.",
        reply_markup=ui.ikb(
            [[ui.act("🗑 Да, удалить", "delete_yes"), ui.act("Нет", "cancel_flow")]]
        ),
    )


@router.callback_query(ui.Act.filter(F.name == "delete_yes"))
async def delete_yes(cb: CallbackQuery, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    await deps.users.delete_all(cb.from_user.id)
    if isinstance(cb.message, Message):
        await cb.message.edit_text("✅ Все ваши данные удалены.")
    await cb.answer()


@router.message(F.text == ui.BTN_SERVICES)
async def services(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    await msg.answer(kb.services_text(deps.biz), reply_markup=ui.cta_kb())


@router.message(F.text == ui.BTN_PROCESS)
async def process(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    await msg.answer(kb.process_text(deps.biz), reply_markup=ui.cta_kb())


@router.message(F.text == ui.BTN_FAQ)
async def faq(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    await msg.answer(kb.faq_text(deps.biz))


@router.message(F.text == ui.BTN_CONTACTS)
async def contacts(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    await msg.answer(kb.contacts_text(deps.biz), disable_web_page_preview=True)
