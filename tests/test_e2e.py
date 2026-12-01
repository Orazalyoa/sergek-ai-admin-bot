"""Сквозной тест: апдейты Telegram проходят через весь диспетчер с фейковым Telegram API."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import CallbackQuery, Chat, Contact, Message, Update, User

from admin_bot.__main__ import build_dispatcher
from admin_bot.bot import ui
from admin_bot.bot.handlers import booking as booking_h
from admin_bot.bot.handlers import chat, common, human
from admin_bot.config import Settings
from admin_bot.services.booking import BookingService
from admin_bot.services.users import UserService

ADMIN, CLIENT = 1000, 2000
TOKEN = "123456:" + "A" * 35


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109
    ) -> Any:
        self.calls.append(method)
        name = type(method).__name__
        if name in {"SendMessage", "EditMessageText"}:
            chat_id = getattr(method, "chat_id", None) or CLIENT
            return Message(
                message_id=len(self.calls),
                date=datetime.now(UTC),
                chat=Chat(id=int(chat_id), type="private"),
                text=getattr(method, "text", ""),
            )
        if name == "CopyMessage":
            from aiogram.types import MessageId

            return MessageId(message_id=1)
        return True

    async def close(self) -> None:
        pass

    async def stream_content(self, *a: Any, **kw: Any) -> Any:  # pragma: no cover
        raise NotImplementedError

    def texts(self, chat_id: int | None = None) -> list[str]:
        return [
            str(getattr(c, "text", ""))
            for c in self.calls
            if hasattr(c, "text") and (chat_id is None or getattr(c, "chat_id", None) == chat_id)
        ]


@pytest.fixture
def env(booking: BookingService, users: UserService, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("ADMIN_IDS", str(ADMIN))
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    deps = ui.Deps(cfg, booking.biz, booking, users, llm=None)
    # роутеры модульные: отвязываем от диспетчера прошлого теста
    for r in (common.router, human.router, booking_h.router, chat.router):
        r._parent_router = None
    session = FakeSession()
    bot = Bot(TOKEN, session=session)
    return build_dispatcher(deps), bot, session


_uid = 0


def _user(uid: int) -> User:
    return User(id=uid, is_bot=False, first_name="Тест<b>")


def msg(uid: int, text: str | None = None, **kw: Any) -> Update:
    global _uid
    _uid += 1
    m = Message(
        message_id=_uid,
        date=datetime.now(UTC),
        chat=Chat(id=uid, type=kw.pop("chat_type", "private")),
        from_user=_user(uid),
        text=text,
        **kw,
    )
    return Update(update_id=_uid, message=m)


def cb(uid: int, data: str) -> Update:
    global _uid
    _uid += 1
    m = Message(message_id=1, date=datetime.now(UTC), chat=Chat(id=uid, type="private"), text="x")
    q = CallbackQuery(id=str(_uid), from_user=_user(uid), chat_instance="c", data=data, message=m)
    return Update(update_id=_uid, callback_query=q)


async def test_full_booking_flow(env, booking: BookingService) -> None:  # type: ignore[no-untyped-def]
    dp, bot, s = env
    feed = dp.feed_update

    await feed(bot, msg(CLIENT, "/start"))
    assert (
        "Тест&lt;b&gt;" in s.texts(CLIENT)[-1]
    )  # имя пользователя экранировано (нет HTML-инъекции)

    await feed(bot, msg(CLIENT, ui.BTN_BOOK))
    assert "персональных данных" in s.texts(CLIENT)[-1]
    await feed(bot, cb(CLIENT, ui.Act(name="consent").pack()))
    await feed(bot, cb(CLIENT, ui.SphereCb(i=1).pack()))
    await feed(bot, msg(CLIENT, ui.BTN_SERVICES))  # кнопка меню посреди анкеты не ломает поток
    await feed(bot, msg(CLIENT, ui.BTN_BOOK))
    await feed(bot, cb(CLIENT, ui.SphereCb(i=1).pack()))
    await feed(bot, msg(CLIENT, "Хочу бота для записи клиентов"))
    await feed(bot, msg(CLIENT, "Айгерим"))
    contact = Contact(phone_number="87011234567", first_name="A", user_id=CLIENT)
    await feed(bot, msg(CLIENT, contact=contact))

    day = (await booking.available_days())[0]
    await feed(bot, cb(CLIENT, ui.DayCb(d=f"{day:%Y%m%d}").pack()))
    slot = (await booking.free_slots(day))[0]
    await feed(bot, cb(CLIENT, ui.SlotCb(ts=int(slot.timestamp())).pack()))
    await feed(bot, cb(CLIENT, ui.Act(name="confirm").pack()))

    items = await booking.user_bookings(CLIENT)
    assert len(items) == 1 and items[0].phone == "+77011234567"
    assert any("Новая запись" in t for t in s.texts(ADMIN))


async def test_offline_faq_and_handoff(env) -> None:  # type: ignore[no-untyped-def]
    dp, bot, s = env
    await dp.feed_update(bot, msg(CLIENT, "Сколько стоит ваш бот?"))
    assert "₸" in s.texts(CLIENT)[-1]

    await dp.feed_update(bot, msg(CLIENT, ui.BTN_HUMAN))
    await dp.feed_update(bot, msg(CLIENT, "Нужна интеграция с Kaspi <script>"))
    card = s.texts(ADMIN)[-1]
    assert f"#u{CLIENT}" in card and "&lt;script&gt;" in card

    # менеджер отвечает реплаем → ответ копируется клиенту
    reply_src = Message(
        message_id=99,
        date=datetime.now(UTC),
        chat=Chat(id=ADMIN, type="private"),
        from_user=User(id=123456, is_bot=True, first_name="bot"),
        text=f"Клиент просит менеджера #u{CLIENT}",
    )
    await dp.feed_update(bot, msg(ADMIN, "Добрый день!", reply_to_message=reply_src))
    copies = [c for c in s.calls if type(c).__name__ == "CopyMessage"]
    assert copies and copies[-1].chat_id == CLIENT


async def test_non_admin_cannot_open_admin_panel(env) -> None:  # type: ignore[no-untyped-def]
    dp, bot, s = env
    await dp.feed_update(bot, msg(CLIENT, "/admin"))
    assert not any("Панель администратора" in t for t in s.texts())
    await dp.feed_update(bot, msg(ADMIN, "/admin"))
    assert "Панель администратора" in s.texts(ADMIN)[-1]


async def test_group_messages_ignored_and_rate_limit(env) -> None:  # type: ignore[no-untyped-def]
    dp, bot, s = env
    await dp.feed_update(bot, msg(-100, "/start", chat_type="group"))
    assert s.calls == []
    for _ in range(30):
        await dp.feed_update(bot, msg(CLIENT, "привет"))
    assert any("Слишком много" in t for t in s.texts(CLIENT))
    assert len(s.texts(CLIENT)) <= 21  # 20 ответов + 1 предупреждение
