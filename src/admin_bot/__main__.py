"""Точка входа: python -m admin_bot"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent
from pydantic import ValidationError

from admin_bot.bot import ui
from admin_bot.bot.handlers import admin, booking, chat, common, human
from admin_bot.bot.middlewares import GuardMiddleware, UserTouchMiddleware
from admin_bot.business import load_business
from admin_bot.config import Settings
from admin_bot.db.session import create_engine, init_db
from admin_bot.llm.factory import build_provider
from admin_bot.services.booking import BookingService
from admin_bot.services.users import UserService
from admin_bot.utils import PIIFilter

log = logging.getLogger("admin_bot")


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(PIIFilter())  # маскируем телефоны и токены во всех логах
    logging.basicConfig(
        level=level,
        handlers=[handler],
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx логирует URL запросов, а в URL Telegram API содержится токен бота
    logging.getLogger("httpx").setLevel(logging.WARNING)


def build_dispatcher(deps: ui.Deps) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage(), deps=deps)
    # бот работает только в личных сообщениях — в группах молчит
    dp.message.filter(F.chat.type == ChatType.PRIVATE)
    dp.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

    guard = GuardMiddleware(deps.cfg.rate_limit_per_minute, deps.cfg.admin_ids)
    touch = UserTouchMiddleware(deps.users.touch)
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(guard)
        observer.outer_middleware(touch)

    # порядок важен: админ → меню → менеджер → анкета → свободный текст
    dp.include_routers(
        admin.build_router(deps.cfg.admin_ids),
        common.router,
        human.router,
        booking.router,
        chat.router,
    )

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        log.error("Unhandled error: %s", type(event.exception).__name__, exc_info=event.exception)
        upd = event.update
        target = upd.message or (upd.callback_query.message if upd.callback_query else None)
        if target is not None:
            try:
                await target.answer("Что-то пошло не так 😔 Попробуйте ещё раз или нажмите /start.")
            except Exception:
                log.warning("не удалось отправить сообщение об ошибке")
        return True

    return dp


async def main() -> None:
    try:
        cfg = Settings()  # type: ignore[call-arg]
    except ValidationError as e:
        # без input=..., чтобы значения секретов не попали в вывод
        errs = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
        sys.exit(f"Ошибка конфигурации (.env): {errs}")
    setup_logging(cfg.log_level)

    biz = load_business(cfg.business_file)
    engine = create_engine(cfg.database_url)
    sessions = await init_db(engine)
    llm = build_provider(cfg)
    deps = ui.Deps(cfg, biz, BookingService(sessions, biz), UserService(sessions), llm)

    if not cfg.admin_ids:
        log.warning("ADMIN_IDS пуст — уведомления о записях никому не придут")
    log.info("Режим: %s", f"LLM ({cfg.llm_provider}, {cfg.model_name})" if llm else "без нейросети")

    bot = Bot(
        cfg.bot_token.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    dp = build_dispatcher(deps)
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="book", description="Записаться на бесплатный разбор"),
            BotCommand(command="my", description="Мои записи"),
            BotCommand(command="help", description="Помощь"),
            BotCommand(command="delete_me", description="Удалить мои данные"),
        ]
    )
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        await engine.dispose()


def run() -> None:
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as e:
        if isinstance(e, SystemExit) and e.code not in (None, 0):
            raise


if __name__ == "__main__":
    run()
