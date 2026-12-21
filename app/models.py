"""Входные данные, учебные правила и результат сборки контекста."""

from datetime import date
from typing import Literal, Self, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DeliveryRequest(BaseModel):
    """Обезличенный вопрос и сведения карточки, если она нужна."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, pattern=r"\S")
    request_date: date = Field()
    planned_delivery_date: date | None = Field()
    status: str | None = Field(min_length=1, pattern=r"\S")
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


class InstructionFragment(BaseModel):
    """Фрагмент базы знаний, готовый для передачи модели."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, pattern=r"\S")
    title: str = Field(min_length=1, pattern=r"\S")
    text: str = Field(min_length=1, pattern=r"\S")


class InstructionRule(InstructionFragment):
    """Фрагмент инструкции с условиями применимости к карточке."""

    statuses: list[str] | None = Field(default=None, min_length=1)
    overdue: bool | None = Field(default=None, strict=True)
    has_confirmed_date: bool | None = Field(default=None, strict=True)
    requires_manual_review: bool = Field(default=False, strict=True)


class InstructionBook(BaseModel):
    """Набор правил из локального файла."""

    rules: list[InstructionRule] = Field()

    @model_validator(mode="after")
    def validate_unique_ids(self) -> Self:
        """Проверяет однозначность ссылок на фрагменты."""
        if len({rule.id for rule in self.rules}) != len(self.rules):
            raise ValueError("Номера фрагментов инструкции должны быть уникальными")
        return self


class DeliveryContext(DeliveryRequest):
    """Факты обращения и ранжированные фрагменты учебной инструкции."""

    instructions: list[InstructionFragment] = Field(min_length=1)


class ContextReady(BaseModel):
    """Контекст собран с источниками найденных правил."""

    outcome: Literal["ready"] = Field(default="ready")
    context: DeliveryContext = Field()


ReviewReason: TypeAlias = Literal[
    "invalid_input",
    "conflicting_dates",
    "expired_confirmed_date",
    "no_matching_rule",
    "outside_scope",
]


class ManualReview(BaseModel):
    """Причина, по которой оператору нужно проверить обращение вручную."""

    outcome: Literal["manual_review"] = Field(default="manual_review")
    reason: ReviewReason = Field()
    detail: str = Field(min_length=1)


ContextResult: TypeAlias = ContextReady | ManualReview
