"""Проверка фактов обращения и BM25-поиск применимых правил."""

import json
from pathlib import Path

from pydantic import ValidationError

from app.models import (
    ContextReady,
    ContextResult,
    DeliveryContext,
    DeliveryRequest,
    InstructionBook,
    InstructionFragment,
    InstructionRule,
    ManualReview,
)
from app.search import RELATIVE_SCORE, TOP_K, WEAK_SCORE, search_rules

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

    if (request.status is None) != (request.planned_delivery_date is None):
        return ManualReview(
            reason="invalid_input",
            detail="Передайте статус и плановую дату вместе или отметьте отсутствие карточки.",
        )

    if request.confirmed_delivery_date is not None:
        if request.planned_delivery_date is None:
            return ManualReview(
                reason="invalid_input",
                detail="Передайте плановую дату вместе с подтверждённой новой датой.",
            )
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

    supported_statuses: set[str] = {
        status for rule in instructions.rules for status in (rule.statuses or [])
    }
    if request.status is not None and request.status not in supported_statuses:
        return ManualReview(
            reason="no_matching_rule",
            detail="Статус карточки отсутствует в учебной инструкции или неоднозначен.",
        )

    overdue: bool | None = (
        request.planned_delivery_date < request.request_date
        if request.planned_delivery_date is not None
        else None
    )
    applicable_rules: list[InstructionRule] = [
        rule
        for rule in instructions.rules
        if (rule.statuses is None or request.status in rule.statuses)
        and (rule.overdue is None or rule.overdue == overdue)
        and (
            rule.has_confirmed_date is None
            or rule.has_confirmed_date == (request.confirmed_delivery_date is not None)
        )
    ]
    applicable_ids: set[str] = {rule.id for rule in applicable_rules}
    has_date_rules: bool = any(rule.overdue is not None for rule in applicable_rules)
    query_hint: str = ""
    if has_date_rules and overdue:
        query_hint = " задержка доставки срок"
    elif has_date_rules and request.confirmed_delivery_date is not None:
        query_hint = " подтверждённая новая дата доставки"

    ranked_rules: list[tuple[InstructionRule, float]] = search_rules(
        request.question + query_hint, instructions.rules
    )
    if request.status is None and ranked_rules and any(
        rule.statuses is not None and score == ranked_rules[0][1]
        for rule, score in ranked_rules
    ):
        return ManualReview(
            reason="no_matching_rule",
            detail="Для найденного правила нужны проверенные сведения карточки заказа.",
        )

    if request.status is not None and not query_hint:
        strongest_score: float = next(
            (score for rule, score in ranked_rules if rule.id in applicable_ids), 0.0
        )
        if strongest_score < WEAK_SCORE:
            query_hint = " статус плановая дата" if has_date_rules else f" {request.status}"
            ranked_rules = search_rules(request.question + query_hint, instructions.rules)

    applicable_ranked: list[tuple[InstructionRule, float]] = [
        (rule, score) for rule, score in ranked_rules if rule.id in applicable_ids
    ]
    if not applicable_ranked:
        return ManualReview(
            reason="no_matching_rule",
            detail="По вопросу и сведениям карточки не найдено применимых фрагментов инструкции.",
        )
    best_rule: InstructionRule
    best_score: float
    best_rule, best_score = applicable_ranked[0]
    if best_rule.requires_manual_review:
        return ManualReview(reason="outside_scope", detail=best_rule.text)

    matching_rules: list[InstructionRule] = [
        rule for rule, score in applicable_ranked
        if score >= best_score * RELATIVE_SCORE and not rule.requires_manual_review
    ][:TOP_K]

    fragments: list[InstructionFragment] = [
        InstructionFragment(id=rule.id, title=rule.title, text=rule.text)
        for rule in matching_rules
    ]
    context: DeliveryContext = DeliveryContext.model_validate(
        {
            **request.model_dump(),
            "instructions": fragments,
        }
    )
    return ContextReady(context=context)
