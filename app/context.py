"""Поиск применимого учебного правила по фактам обращения."""

import json
from pathlib import Path

from pydantic import ValidationError

from app.models import (
    ContextReady,
    ContextResult,
    DeliveryContext,
    DeliveryRequest,
    InstructionBook,
    InstructionRule,
    ManualReview,
)

RULES_PATH: Path = Path(__file__).resolve().parents[1] / "data" / "instructions.json"


def load_instructions(path: Path = RULES_PATH) -> InstructionBook:
    """Загружает и проверяет учебную инструкцию."""
    raw_rules: object = json.loads(path.read_text(encoding="utf-8"))
    return InstructionBook.model_validate(raw_rules)


def build_context(raw_request: object, instructions: InstructionBook) -> ContextResult:
    """Собирает контекст либо возвращает причину ручной проверки."""
    try:
        request: DeliveryRequest = DeliveryRequest.model_validate(raw_request)
    except ValidationError as error:
        invalid_fields: list[str] = sorted(
            {
                str(issue["loc"][0])
                for issue in error.errors(include_input=False)
                if issue["loc"] and issue["loc"][0] in DeliveryRequest.model_fields
            }
        )
        detail: str = "Проверьте состав и значения входных полей."
        if invalid_fields:
            detail = f"Проверьте поля {', '.join(invalid_fields)}."
        return ManualReview(reason="invalid_input", detail=detail)

    if request.planned_delivery_date >= request.request_date:
        return ManualReview(
            reason="delay_not_confirmed",
            detail="Плановая дата ещё не прошла на дату обращения.",
        )

    if request.confirmed_delivery_date is not None:
        if request.confirmed_delivery_date <= request.planned_delivery_date:
            return ManualReview(
                reason="conflicting_dates",
                detail="Подтверждённая новая дата совпадает с плановой или предшествует ей.",
            )
        if request.confirmed_delivery_date < request.request_date:
            return ManualReview(
                reason="expired_confirmed_date",
                detail="Подтверждённая новая дата уже прошла на дату обращения.",
            )

    matching_rules: list[InstructionRule] = [
        rule
        for rule in instructions.rules
        if request.status in rule.statuses
        and rule.has_confirmed_date == (request.confirmed_delivery_date is not None)
    ]
    if not matching_rules:
        return ManualReview(
            reason="no_matching_rule",
            detail="В учебной инструкции нет правила для статуса и сведений о новой дате.",
        )
    if len(matching_rules) > 1:
        return ManualReview(
            reason="multiple_matching_rules",
            detail="Условия обращения подходят сразу к нескольким пунктам инструкции.",
        )

    rule: InstructionRule = matching_rules[0]
    context: DeliveryContext = DeliveryContext.model_validate(
        {
            **request.model_dump(),
            "instruction": rule.text,
        }
    )
    return ContextReady(rule_id=rule.id, context=context)
