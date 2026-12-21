"""Проверка результатов сборки контекста по эталонным случаям."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.context import build_context, load_instructions
from app.models import (
    ContextReady,
    ContextResult,
    InstructionBook,
    ManualReview,
    ReviewReason,
)

CASES_PATH: Path = Path(__file__).with_name("cases.json")


class ExpectedReady(BaseModel):
    """Эталон успешного выбора правила."""

    outcome: Literal["ready"] = Field()
    rule_id: str = Field()


class ExpectedManual(BaseModel):
    """Эталон передачи на ручную проверку."""

    outcome: Literal["manual_review"] = Field()
    reason: ReviewReason = Field()


class EvaluationCase(BaseModel):
    """Входные данные одного обращения и эталон результата."""

    id: str = Field()
    description: str = Field()
    input: dict[str, object] = Field()
    expected: ExpectedReady | ExpectedManual = Field(discriminator="outcome")


class EvaluationSet(BaseModel):
    """Непустой набор эталонных обращений."""

    cases: list[EvaluationCase] = Field(min_length=1)


def check_case(
    case: EvaluationCase, instructions: InstructionBook
) -> tuple[bool, str, str]:
    """Сравнивает исход, выбранное правило, факты и текст инструкции."""
    result: ContextResult = build_context(case.input, instructions)
    actual: str = (
        f"§ {result.rule_id}" if isinstance(result, ContextReady) else result.reason
    )

    if isinstance(case.expected, ExpectedManual):
        passed: bool = (
            isinstance(result, ManualReview)
            and result.reason == case.expected.reason
            and bool(result.detail.strip())
            and set(result.model_dump()) == {"outcome", "reason", "detail"}
        )
        return passed, case.expected.reason, actual

    expected_label: str = f"§ {case.expected.rule_id}"
    if not isinstance(result, ContextReady) or result.rule_id != case.expected.rule_id:
        return False, expected_label, actual

    rule_texts: dict[str, str] = {rule.id: rule.text for rule in instructions.rules}
    expected_context: dict[str, object] = {
        **case.input,
        "instruction": rule_texts[case.expected.rule_id],
    }
    actual_context: dict[str, object] = result.context.model_dump(mode="json")
    if actual_context != expected_context:
        return False, expected_label, f"{actual}, контекст отличается от эталона"
    return True, expected_label, actual


def main() -> int:
    """Измеряет долю полностью корректных результатов и печатает отчёт."""
    raw_cases: object = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    dataset: EvaluationSet = EvaluationSet.model_validate(raw_cases)
    instructions: InstructionBook = load_instructions()
    passed_count: int = 0

    print("# Результаты замера качества сборки контекста\n")
    print("| Случай | Эталон | Получено | Итог |")
    print("| --- | --- | --- | --- |")
    case: EvaluationCase
    for case in dataset.cases:
        passed: bool
        expected: str
        actual: str
        passed, expected, actual = check_case(case, instructions)
        passed_count += int(passed)
        verdict: str = "OK" if passed else "Ошибка"
        print(f"| {case.id}. {case.description} | {expected} | {actual} | {verdict} |")

    total: int = len(dataset.cases)
    print(f"\n**Доля полностью корректных результатов** — {passed_count}/{total} ({passed_count / total:.1%}).")
    print(f"\nОшибок — {total - passed_count}.")
    return int(passed_count != total)


if __name__ == "__main__":
    raise SystemExit(main())
