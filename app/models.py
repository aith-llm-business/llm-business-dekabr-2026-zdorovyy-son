"""Входные данные, учебные правила и результат сборки контекста."""

from datetime import date
from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DeliveryRequest(BaseModel):
    """Обезличенный вопрос и проверенные оператором поля карточки."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, pattern=r"\S")
    request_date: date = Field()
    planned_delivery_date: date = Field()
    status: str = Field(min_length=1, pattern=r"\S")
    confirmed_delivery_date: date | None = Field()

    @field_validator(
        "request_date", "planned_delivery_date", "confirmed_delivery_date", mode="before"
    )
    @classmethod
    def validate_date(cls, value: object) -> object:
        """Принимает календарные даты в формате ГГГГ-ММ-ДД."""
        if value is None or type(value) is date:
            return value
        if isinstance(value, str):
            parsed_date: date = date.fromisoformat(value)
            if parsed_date.isoformat() == value:
                return parsed_date
        raise ValueError("Ожидается дата в формате ГГГГ-ММ-ДД")


class InstructionRule(BaseModel):
    """Пункт учебной инструкции с условиями применимости."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, pattern=r"\S")
    statuses: list[str] = Field(min_length=1)
    has_confirmed_date: bool = Field(strict=True)
    text: str = Field(min_length=1, pattern=r"\S")


class InstructionBook(BaseModel):
    """Набор правил из локального файла."""

    rules: list[InstructionRule] = Field()


class DeliveryContext(DeliveryRequest):
    """Факты обращения и текст применимого пункта инструкции."""

    instruction: str = Field(min_length=1)


class ContextReady(BaseModel):
    """Контекст собран, известен источник учебного правила."""

    outcome: Literal["ready"] = Field(default="ready")
    rule_id: str = Field(min_length=1)
    context: DeliveryContext = Field()


ReviewReason: TypeAlias = Literal[
    "invalid_input",
    "delay_not_confirmed",
    "conflicting_dates",
    "expired_confirmed_date",
    "no_matching_rule",
    "multiple_matching_rules",
]


class ManualReview(BaseModel):
    """Причина, по которой оператору нужно проверить обращение вручную."""

    outcome: Literal["manual_review"] = Field(default="manual_review")
    reason: ReviewReason = Field()
    detail: str = Field(min_length=1)


ContextResult: TypeAlias = ContextReady | ManualReview
