import json
import logging

import pytest
from pydantic import ValidationError

from admin_bot.bot.middlewares import RateLimiter
from admin_bot.business import Business
from admin_bot.config import Settings
from admin_bot.llm import tools
from admin_bot.services import knowledge as kb
from admin_bot.services.booking import BookingService
from admin_bot.services.users import UserService
from admin_bot.utils import PIIFilter, mask_pii, normalize_phone, split_text

TOKEN = "123456:" + "A" * 35


@pytest.mark.parametrize(
    ("raw", "out"),
    [
        ("+7 705 616 72 82", "+77056167282"),
        ("87056167282", "+77056167282"),
        ("7056167282", "+77056167282"),
        ("12345", None),
        ("abc", None),
    ],
)
def test_normalize_phone(raw: str, out: str | None) -> None:
    assert normalize_phone(raw) == out


def test_mask_pii_hides_phone_and_tokens() -> None:
    s = mask_pii(f"call +77056167282 token {TOKEN} key sk-abcdefghijklmnopqrstu")
    assert "7056167" not in s and TOKEN not in s and "sk-abc" not in s


def test_pii_filter_on_log_record() -> None:
    rec = logging.LogRecord("x", logging.INFO, "", 0, "phone %s", ("+77056167282",), None)
    PIIFilter().filter(rec)
    assert "7056167" not in rec.getMessage()


def test_split_text() -> None:
    parts = split_text("слово " * 2000, limit=4096)
    assert all(len(p) <= 4096 for p in parts) and len(parts) == 3


def test_rate_limiter() -> None:
    rl = RateLimiter(limit=3, window=60)
    assert all(rl.allow(1, now=t) for t in (0, 1, 2))
    assert not rl.allow(1, now=3)
    assert rl.allow(2, now=3)  # другие пользователи не страдают
    assert rl.allow(1, now=61)  # окно сдвинулось


def test_settings_secrets_hidden_and_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("ADMIN_IDS", "1, 2")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.admin_ids == {1, 2}
    assert TOKEN not in repr(s) and TOKEN not in str(s.model_dump())
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_business_yaml_and_texts(biz: Business) -> None:
    assert biz.name == "Sergek AI"
    assert "600 000 ₸" in kb.services_text(biz)
    item = kb.match_faq(biz, "Сколько стоит чат-бот?")
    assert item is not None and "₸" in item.a
    assert kb.match_faq(biz, "абракадабра") is None
    assert "ТОЛЬКО" in kb.system_prompt(biz)


def test_tool_schemas_are_valid() -> None:
    specs = tools.tool_specs()
    assert {s.name for s in specs} == set(tools.TOOLS)
    assert all(s.schema["type"] == "object" and s.description for s in specs)


async def _noop(*_: object) -> None:
    return None


def _ctx(booking: BookingService, user_id: int) -> tools.ToolContext:
    return tools.ToolContext(user_id, booking, _noop, _noop, _noop)


async def test_tools_booking_flow_and_isolation(
    booking: BookingService, users: UserService
) -> None:
    await users.give_consent(1)
    day = json.loads(await tools.execute(_ctx(booking, 1), "get_free_slots", {}))["days"][1]
    slot = json.loads(await tools.execute(_ctx(booking, 1), "get_free_slots", {"date": day}))[
        "free"
    ][0]
    args = {
        "slot": slot,
        "name": "Иван",
        "phone": "+77051234567",
        "sphere": booking.biz.spheres[0],
        "task": "CRM",
    }
    res = json.loads(await tools.execute(_ctx(booking, 1), "book_consultation", args))
    assert res["ok"]
    # другой пользователь не видит и не может отменить чужую запись (prompt injection)
    assert json.loads(await tools.execute(_ctx(booking, 2), "my_bookings", {}))["bookings"] == []
    res2 = json.loads(
        await tools.execute(_ctx(booking, 2), "cancel_booking", {"booking_id": res["booking_id"]})
    )
    assert "error" in res2


async def test_tools_reject_bad_input(booking: BookingService) -> None:
    ctx = _ctx(booking, 1)
    assert "error" in json.loads(await tools.execute(ctx, "drop_table", {}))
    assert "error" in json.loads(await tools.execute(ctx, "cancel_booking", {"booking_id": "x"}))
    assert "error" in json.loads(await tools.execute(ctx, "get_free_slots", {"date": "завтра"}))
    no_consent = {
        "slot": "2026-12-08 10:00",
        "name": "A B",
        "phone": "+77051234567",
        "sphere": "Другое",
        "task": "t",
    }
    assert (
        json.loads(await tools.execute(ctx, "book_consultation", no_consent))["error"]
        == "consent_required"
    )
