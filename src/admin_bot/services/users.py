"""Пользователи, согласие, история диалога, лимит токенов, статистика."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_bot.db.models import Booking, ChatMessage, TokenUsage, User, utcnow


class UserService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def touch(self, user_id: int, full_name: str, username: str | None) -> User:
        async with self.sessions() as s:
            user = await s.get(User, user_id)
            if user is None:
                user = User(id=user_id)
                s.add(user)
            user.full_name = full_name[:128]
            user.username = username[:64] if username else None
            user.bot_blocked = False
            await s.commit()
            return user

    async def has_consent(self, user_id: int) -> bool:
        async with self.sessions() as s:
            user = await s.get(User, user_id)
            return bool(user and user.consent_at)

    async def give_consent(self, user_id: int) -> None:
        async with self.sessions() as s:
            user = await s.get(User, user_id)
            if user is None:
                user = User(id=user_id)
                s.add(user)
            user.consent_at = utcnow()
            await s.commit()

    async def delete_all(self, user_id: int) -> None:
        """Право на удаление персональных данных: стираем пользователя и всё связанное."""
        async with self.sessions() as s:
            for model in (ChatMessage, Booking):
                await s.execute(delete(model).where(model.user_id == user_id))
            await s.execute(delete(User).where(User.id == user_id))
            await s.commit()

    async def set_blocked(self, user_id: int) -> None:
        async with self.sessions() as s:
            user = await s.get(User, user_id)
            if user:
                user.bot_blocked = True
                await s.commit()

    async def broadcast_targets(self) -> list[int]:
        async with self.sessions() as s:
            q = select(User.id).where(User.bot_blocked.is_(False))
            return list((await s.scalars(q)).all())

    # --- история для LLM ---
    async def history(self, user_id: int, limit: int) -> list[tuple[str, str]]:
        async with self.sessions() as s:
            q = (
                select(ChatMessage)
                .where(ChatMessage.user_id == user_id)
                .order_by(ChatMessage.id.desc())
                .limit(limit)
            )
            rows = list((await s.scalars(q)).all())
        return [(m.role, m.content) for m in reversed(rows)]

    async def add_messages(self, user_id: int, pairs: list[tuple[str, str]], keep: int) -> None:
        async with self.sessions() as s:
            s.add_all(ChatMessage(user_id=user_id, role=r, content=c) for r, c in pairs)
            await s.flush()
            # обрезаем старую историю, чтобы БД и контекст не росли бесконечно
            ids = select(ChatMessage.id).where(ChatMessage.user_id == user_id)
            keep_ids = ids.order_by(ChatMessage.id.desc()).limit(keep)
            await s.execute(
                delete(ChatMessage).where(
                    ChatMessage.user_id == user_id, ChatMessage.id.not_in(keep_ids)
                )
            )
            await s.commit()

    async def clear_history(self, user_id: int) -> None:
        async with self.sessions() as s:
            await s.execute(delete(ChatMessage).where(ChatMessage.user_id == user_id))
            await s.commit()

    # --- бюджет токенов ---
    async def tokens_today(self) -> int:
        async with self.sessions() as s:
            row = await s.get(TokenUsage, datetime.now(UTC).date())
            return row.tokens if row else 0

    async def add_tokens(self, n: int) -> None:
        async with self.sessions() as s:
            day = datetime.now(UTC).date()
            row = await s.get(TokenUsage, day)
            if row is None:
                s.add(TokenUsage(day=day, tokens=n))
            else:
                row.tokens += n
            await s.commit()

    async def stats(self) -> dict[str, int]:
        async with self.sessions() as s:
            users = await s.scalar(select(func.count()).select_from(User))
            consented = await s.scalar(select(func.count()).where(User.consent_at.is_not(None)))
            active = await s.scalar(
                select(func.count()).where(Booking.status == "active", Booking.start_at >= utcnow())
            )
            total = await s.scalar(select(func.count()).select_from(Booking))
        return {
            "users": users or 0,
            "consented": consented or 0,
            "upcoming": active or 0,
            "bookings_total": total or 0,
        }
