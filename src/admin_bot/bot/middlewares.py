"""Защита от спама/перерасхода и гонок: rate limit + последовательная обработка на пользователя."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject, User


class RateLimiter:
    """Скользящее окно: не больше `limit` событий за `window` секунд на пользователя."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[int, deque[float]] = defaultdict(deque)
        self._last_gc = time.monotonic()

    def allow(self, user_id: int, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        q = self._hits[user_id]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        self._gc(now)
        return True

    def _gc(self, now: float) -> None:
        # периодически чистим неактивных пользователей, чтобы словарь не рос бесконечно
        if now - self._last_gc < self.window * 5:
            return
        self._last_gc = now
        for uid in [u for u, q in self._hits.items() if not q or now - q[-1] > self.window]:
            del self._hits[uid]


class GuardMiddleware(BaseMiddleware):
    def __init__(self, limit_per_minute: int, admin_ids: frozenset[int]) -> None:
        self.limiter = RateLimiter(limit_per_minute)
        self.admins = admin_ids
        self._locks: dict[int, asyncio.Lock] = {}
        self._warned: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        chat = data.get("event_chat")
        if user is None or user.is_bot or (chat is not None and chat.type != "private"):
            return None  # группы и боты игнорируются полностью
        if user.id not in self.admins and not self.limiter.allow(user.id):
            await self._warn(event, user.id)
            return None

        lock = self._locks.setdefault(user.id, asyncio.Lock())
        try:
            async with lock:
                return await handler(event, data)
        finally:
            if not lock.locked() and not getattr(lock, "_waiters", None):
                self._locks.pop(user.id, None)

    async def _warn(self, event: TelegramObject, user_id: int) -> None:
        now = time.monotonic()
        if now - self._warned.get(user_id, 0) < 30:  # не спамим предупреждениями
            if isinstance(event, CallbackQuery):
                await event.answer()
            return
        if len(self._warned) > 10_000:
            self._warned.clear()
        self._warned[user_id] = now
        text = "Слишком много сообщений. Подождите минуту 🙏"
        if isinstance(event, Message):
            await event.answer(text)
        elif isinstance(event, CallbackQuery):
            await event.answer(text, show_alert=True)


class UserTouchMiddleware(BaseMiddleware):
    """Регистрирует пользователя в БД (для рассылки). Кэш — без записи в БД на каждое сообщение."""

    def __init__(self, touch: Callable[[int, str, str | None], Awaitable[Any]]) -> None:
        self.touch = touch
        self._seen: set[int] = set()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        if user is not None and user.id not in self._seen:
            await self.touch(user.id, user.full_name, user.username)
            if len(self._seen) > 50_000:
                self._seen.clear()
            self._seen.add(user.id)
        return await handler(event, data)
