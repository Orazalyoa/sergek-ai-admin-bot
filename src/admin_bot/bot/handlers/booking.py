"""Пошаговая запись на бесплатный разбор (работает без нейросети)."""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from admin_bot.bot import ui
from admin_bot.bot.handlers.common import PRIVACY
from admin_bot.db.models import Booking
from admin_bot.services.booking import BookingError, BookingRequest, SlotTaken
from admin_bot.utils import normalize_phone

router = Router(name="booking")


class Form(StatesGroup):
    sphere = State()
    task = State()
    name = State()
    phone = State()
    day = State()
    slot = State()
    confirm = State()


# ---------- уведомления администраторам ----------
def booking_card(deps: ui.Deps, b: Booking, title: str) -> str:
    return (
        f"{title}\n\n"
        f"🕒 {deps.booking.fmt(deps.booking.local(b))}\n"
        f"👤 {escape(b.name)} — {escape(b.phone)}\n"
        f"🏢 {escape(b.sphere)}\n"
        f"📝 {escape(b.task)}\n"
        f"#u{b.user_id} · запись №{b.id}"
    )


async def notify_booked(bot: Bot, deps: ui.Deps, b: Booking) -> None:
    await ui.notify_admins(bot, deps.cfg.admin_ids, booking_card(deps, b, "🆕 <b>Новая запись</b>"))


async def notify_cancelled(bot: Bot, deps: ui.Deps, b: Booking) -> None:
    await ui.notify_admins(
        bot, deps.cfg.admin_ids, booking_card(deps, b, "❌ <b>Запись отменена</b>")
    )


# ---------- вход ----------
async def _begin(msg: Message, user_id: int, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    if not await deps.users.has_consent(user_id):
        await msg.answer(
            PRIVACY,
            reply_markup=ui.ikb(
                [[ui.act("✅ Согласен", "consent"), ui.act("✖️ Отмена", "cancel_flow")]]
            ),
        )
        return
    await _ask_sphere(msg, state, deps)


async def _ask_sphere(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    await state.set_state(Form.sphere)
    await msg.answer(
        f"<b>{escape(deps.biz.consultation.title)}</b> — "
        f"{deps.biz.consultation.duration_minutes} минут, бесплатно.\n\n1/5. Какая у вас сфера?",
        reply_markup=ui.spheres_kb(deps.biz.spheres),
    )


@router.message(F.text == ui.BTN_BOOK)
@router.message(Command("book"))
async def book_msg(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    if msg.from_user:
        await _begin(msg, msg.from_user.id, state, deps)


@router.callback_query(ui.Act.filter(F.name == "book"))
async def book_cb(cb: CallbackQuery, state: FSMContext, deps: ui.Deps) -> None:
    await cb.answer()
    if isinstance(cb.message, Message):
        await _begin(cb.message, cb.from_user.id, state, deps)


@router.callback_query(ui.Act.filter(F.name == "consent"))
async def consent(cb: CallbackQuery, state: FSMContext, deps: ui.Deps) -> None:
    await deps.users.give_consent(cb.from_user.id)
    await cb.answer("Спасибо!")
    if isinstance(cb.message, Message):
        await cb.message.edit_reply_markup(reply_markup=None)
        await _ask_sphere(cb.message, state, deps)


# ---------- шаги анкеты ----------
@router.callback_query(Form.sphere, ui.SphereCb.filter())
async def sphere(
    cb: CallbackQuery, callback_data: ui.SphereCb, state: FSMContext, deps: ui.Deps
) -> None:
    if not 0 <= callback_data.i < len(deps.biz.spheres):
        await cb.answer("Выберите из списка", show_alert=True)
        return
    await state.update_data(sphere=deps.biz.spheres[callback_data.i])
    await state.set_state(Form.task)
    await cb.answer()
    if isinstance(cb.message, Message):
        await cb.message.edit_text(
            "2/5. Кратко опишите задачу: что хотите автоматизировать или где теряете время/деньги?"
        )


@router.message(Form.task, F.text, ~F.text.in_(ui.MENU_BUTTONS))
async def task(msg: Message, state: FSMContext) -> None:
    text = (msg.text or "").strip()
    if not 5 <= len(text) <= 1000:
        await msg.answer("Опишите задачу в 5–1000 символов.")
        return
    await state.update_data(task=text)
    await state.set_state(Form.name)
    await msg.answer("3/5. Как к вам обращаться?")


@router.message(Form.name, F.text, ~F.text.in_(ui.MENU_BUTTONS))
async def name(msg: Message, state: FSMContext) -> None:
    text = " ".join((msg.text or "").split())
    if not 2 <= len(text) <= 64:
        await msg.answer("Имя — от 2 до 64 символов.")
        return
    await state.update_data(name=text)
    await state.set_state(Form.phone)
    await msg.answer(
        "4/5. Ваш номер телефона — нажмите кнопку ниже или введите вручную.",
        reply_markup=ui.phone_kb(),
    )


@router.message(Form.phone, F.contact | (F.text & ~F.text.in_(ui.MENU_BUTTONS)))
async def phone(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    if msg.contact:
        if msg.from_user and msg.contact.user_id not in (None, msg.from_user.id):
            await msg.answer("Отправьте, пожалуйста, свой номер.")
            return
        raw = msg.contact.phone_number
    else:
        raw = msg.text or ""
    number = normalize_phone(raw)
    if not number:
        await msg.answer("Номер выглядит некорректно. Пример: +7 705 123 45 67")
        return
    await state.update_data(phone=number)
    await msg.answer("Номер сохранён ✅", reply_markup=ui.main_menu())
    await _ask_day(msg, state, deps)


async def _ask_day(msg: Message, state: FSMContext, deps: ui.Deps, edit: bool = False) -> None:
    days = await deps.booking.available_days()
    if not days:
        await state.clear()
        await msg.answer(
            "Свободного времени пока нет 😔 Напишите менеджеру.", reply_markup=ui.cta_kb()
        )
        return
    await state.set_state(Form.day)
    text = f"5/5. Выберите день (время — {escape(deps.biz.timezone)}):"
    if edit:
        await msg.edit_text(text, reply_markup=ui.days_kb(days))
    else:
        await msg.answer(text, reply_markup=ui.days_kb(days))


@router.callback_query(Form.day, ui.DayCb.filter())
async def day(cb: CallbackQuery, callback_data: ui.DayCb, state: FSMContext, deps: ui.Deps) -> None:
    await cb.answer()
    if not isinstance(cb.message, Message):
        return
    try:
        d = datetime.strptime(callback_data.d, "%Y%m%d").date()
    except ValueError:
        return
    slots = await deps.booking.free_slots(d)
    if not slots:
        await _ask_day(cb.message, state, deps, edit=True)
        return
    await state.set_state(Form.slot)
    await cb.message.edit_text(f"Свободное время на {d:%d.%m}:", reply_markup=ui.slots_kb(slots))


@router.callback_query(ui.Act.filter(F.name == "change_time"))
async def change_time(cb: CallbackQuery, state: FSMContext, deps: ui.Deps) -> None:
    await cb.answer()
    data = await state.get_data()
    if isinstance(cb.message, Message) and "phone" in data:
        await _ask_day(cb.message, state, deps, edit=True)


@router.callback_query(Form.slot, ui.SlotCb.filter())
async def slot(
    cb: CallbackQuery, callback_data: ui.SlotCb, state: FSMContext, deps: ui.Deps
) -> None:
    await cb.answer()
    if not isinstance(cb.message, Message):
        return
    start = datetime.fromtimestamp(callback_data.ts, tz=UTC).astimezone(deps.booking.tz)
    await state.update_data(ts=callback_data.ts)
    await state.set_state(Form.confirm)
    d = await state.get_data()
    await cb.message.edit_text(
        "<b>Проверьте данные:</b>\n\n"
        f"🕒 {deps.booking.fmt(start)}\n👤 {escape(d['name'])} — {escape(d['phone'])}\n"
        f"🏢 {escape(d['sphere'])}\n📝 {escape(d['task'])}",
        reply_markup=ui.ikb(
            [
                [ui.act("✅ Подтвердить", "confirm")],
                [ui.act("🕒 Другое время", "change_time"), ui.act("✖️ Отмена", "cancel_flow")],
            ]
        ),
    )


@router.callback_query(Form.confirm, ui.Act.filter(F.name == "confirm"))
async def confirm(cb: CallbackQuery, state: FSMContext, deps: ui.Deps, bot: Bot) -> None:
    if not isinstance(cb.message, Message):
        await cb.answer()
        return
    d = await state.get_data()
    req = BookingRequest(
        user_id=cb.from_user.id,
        start=datetime.fromtimestamp(d["ts"], tz=UTC),
        name=d["name"],
        phone=d["phone"],
        sphere=d["sphere"],
        task=d["task"],
    )
    try:
        b = await deps.booking.create(req)
    except SlotTaken as e:
        await cb.answer(str(e), show_alert=True)
        await _ask_day(cb.message, state, deps, edit=True)
        return
    except BookingError as e:
        await cb.answer()
        await state.clear()
        await cb.message.edit_text(f"⚠️ {escape(str(e))}")
        return
    await state.clear()
    await cb.answer("Готово!")
    await cb.message.edit_text(
        f"✅ <b>Вы записаны!</b>\n\n🕒 {deps.booking.fmt(deps.booking.local(b))}\n"
        "Менеджер свяжется с вами перед созвоном. Отменить запись — «🗓 Мои записи»."
    )
    await notify_booked(bot, deps, b)


# ---------- мои записи ----------
@router.message(F.text == ui.BTN_MY)
@router.message(Command("my"))
async def my(msg: Message, state: FSMContext, deps: ui.Deps) -> None:
    await state.clear()
    if not msg.from_user:
        return
    items = await deps.booking.user_bookings(msg.from_user.id)
    if not items:
        await msg.answer("Активных записей нет.", reply_markup=ui.cta_kb())
        return
    rows = [
        [(f"❌ Отменить {deps.booking.fmt(deps.booking.local(b))}", ui.CancelCb(id=b.id).pack())]
        for b in items
    ]
    text = "<b>Ваши записи:</b>\n" + "\n".join(
        f"• {deps.booking.fmt(deps.booking.local(b))}" for b in items
    )
    await msg.answer(text, reply_markup=ui.ikb(rows))


@router.callback_query(ui.CancelCb.filter())
async def cancel_booking(
    cb: CallbackQuery, callback_data: ui.CancelCb, deps: ui.Deps, bot: Bot
) -> None:
    try:
        b = await deps.booking.cancel(
            cb.from_user.id, callback_data.id
        )  # проверка владельца внутри
    except BookingError as e:
        await cb.answer(str(e), show_alert=True)
        return
    await cb.answer("Запись отменена")
    if isinstance(cb.message, Message):
        await cb.message.edit_text(f"Запись на {deps.booking.fmt(deps.booking.local(b))} отменена.")
    await notify_cancelled(bot, deps, b)


@router.message(Form.sphere)
@router.message(Form.day)
@router.message(Form.slot)
@router.message(Form.confirm)
async def use_buttons(msg: Message) -> None:
    await msg.answer("Пожалуйста, выберите вариант кнопкой выше или отправьте /cancel.")


@router.message(Form.task)
@router.message(Form.name)
@router.message(Form.phone)
async def text_only(msg: Message) -> None:
    await msg.answer("Ожидаю текстовый ответ (или /cancel для отмены).")
