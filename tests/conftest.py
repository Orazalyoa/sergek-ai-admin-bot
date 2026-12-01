from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from admin_bot.business import Business, load_business
from admin_bot.db.session import create_engine, init_db
from admin_bot.services.booking import BookingService
from admin_bot.services.users import UserService

ROOT = Path(__file__).resolve().parents[1]
# Понедельник 05:00 UTC = 10:00 по Алматы (UTC+5)
NOW = datetime(2026, 12, 7, 5, 0, tzinfo=UTC)


@pytest.fixture
def biz() -> Business:
    return load_business(ROOT / "business.yaml")


@pytest.fixture
async def sessions(tmp_path: Path) -> AsyncIterator[object]:
    engine = create_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    yield await init_db(engine)
    await engine.dispose()


@pytest.fixture
def booking(sessions, biz: Business, monkeypatch: pytest.MonkeyPatch) -> BookingService:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(BookingService, "now", staticmethod(lambda: NOW))
    return BookingService(sessions, biz)


@pytest.fixture
def users(sessions) -> UserService:  # type: ignore[no-untyped-def]
    return UserService(sessions)
