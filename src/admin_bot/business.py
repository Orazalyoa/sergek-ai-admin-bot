"""Модель базы знаний бизнеса (business.yaml) со строгой валидацией."""

from __future__ import annotations

from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class Service(BaseModel):
    id: str
    name: str
    description: str = ""
    price_from: int | None = Field(default=None, ge=0)


class FAQItem(BaseModel):
    q: str
    a: str
    keywords: list[str] = []


class Consultation(BaseModel):
    title: str
    duration_minutes: int = Field(ge=10, le=240)
    workdays: list[int]
    start: time
    end: time
    days_ahead: int = Field(ge=1, le=90)
    min_notice_hours: int = Field(ge=0, le=72)
    max_active_per_user: int = Field(default=2, ge=1, le=10)

    @field_validator("workdays")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if not v or any(d not in range(7) for d in v):
            raise ValueError("workdays: числа 0..6")
        return sorted(set(v))

    @model_validator(mode="after")
    def _hours(self) -> Consultation:
        if self.start >= self.end:
            raise ValueError("consultation.start должен быть раньше end")
        return self


class Business(BaseModel):
    name: str
    description: str
    timezone: str
    currency: str = "₸"
    contacts: dict[str, str]
    pricing_note: str = ""
    services: list[Service]
    process: list[str]
    faq: list[FAQItem]
    spheres: list[str]
    consultation: Consultation

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        ZoneInfo(v)  # бросит ошибку при неверной зоне
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def price(self, s: Service) -> str:
        if s.price_from is None:
            return "по запросу"
        return f"от {s.price_from:,} {self.currency}".replace(",", " ")


def load_business(path: str | Path) -> Business:
    with open(path, encoding="utf-8") as f:
        return Business.model_validate(yaml.safe_load(f))
