"""Измерение качества BM25-поиска и сборки контекста."""

import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Literal

from pydantic import BaseModel, Field

from app.context import build_context, load_instructions
from app.models import (
    ContextReady,
    ContextResult,
    InstructionBook,
    InstructionFragment,
    ManualReview,
    ReviewReason,
)
from app.search import TOP_K

CASES_PATH: Path = Path(__file__).with_name("cases.json")


class ExpectedReady(BaseModel):
    """Эталон необходимых фрагментов для ответа на вопрос."""

    outcome: Literal["ready"] = Field()
    rule_ids: list[str] = Field(min_length=1)


class ExpectedManual(BaseModel):
    """Эталон передачи на ручную проверку."""

    outcome: Literal["manual_review"] = Field()
    reason: ReviewReason = Field()


class EvaluationCase(BaseModel):
    """Учебное обращение и заданный вручную эталон."""

    id: str = Field()
    description: str = Field()
    input: dict[str, object] = Field()
    expected: ExpectedReady | ExpectedManual = Field(discriminator="outcome")


class EvaluationSet(BaseModel):
    """Непустой набор эталонных обращений."""

    cases: list[EvaluationCase] = Field(min_length=1)


@dataclass(frozen=True)
class Measurement:
    """Фактический результат и показатели одного обращения."""

    expected: str
    actual: str
    passed: bool
    recall: float | None = None
    precision: float | None = None
    facts_match: bool | None = None


def check_case(case: EvaluationCase, instructions: InstructionBook) -> Measurement:
    """Сопоставляет найденные источники и факты с эталоном."""
    result: ContextResult = build_context(case.input, instructions)
    actual_ids: list[str] = (
        [fragment.id for fragment in result.context.instructions]
        if isinstance(result, ContextReady)
        else []
    )
    actual: str = ", ".join(actual_ids) if isinstance(result, ContextReady) else result.reason

    if isinstance(case.expected, ExpectedManual):
        passed: bool = (
            isinstance(result, ManualReview)
            and result.reason == case.expected.reason
            and bool(result.detail.strip())
            and set(result.model_dump()) == {"outcome", "reason", "detail"}
        )
        return Measurement(case.expected.reason, actual, passed)

    gold: set[str] = set(case.expected.rule_ids)
    sources: dict[str, InstructionFragment] = {
        rule.id: InstructionFragment(id=rule.id, title=rule.title, text=rule.text)
        for rule in instructions.rules
    }
    if not gold.issubset(sources):
        raise ValueError(f"Неизвестный фрагмент в эталоне {case.id}")

    matched: int = len(gold.intersection(actual_ids))
    recall: float = matched / len(gold)
    precision: float = matched / len(actual_ids) if actual_ids else 0.0
    facts_match: bool = (
        isinstance(result, ContextReady)
        and result.context.model_dump(mode="json", exclude={"instructions"}) == case.input
        and all(fragment == sources.get(fragment.id) for fragment in result.context.instructions)
    )
    return Measurement(
        ", ".join(case.expected.rule_ids), actual,
        recall == 1.0 and facts_match, recall, precision, facts_match,
    )


def main() -> None:
    """Печатает результаты по каждому запросу и итоговые метрики."""
    raw_cases: object = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    dataset: EvaluationSet = EvaluationSet.model_validate(raw_cases)
    instructions: InstructionBook = load_instructions()
    measurements: list[Measurement] = []

    print("# Результаты замера качества BM25-поиска\n")
    print("| Случай | Эталон | Получено (по рангу) | Recall | Итог |")
    print("| --- | --- | --- | ---: | --- |")
    case: EvaluationCase
    for case in dataset.cases:
        measurement: Measurement = check_case(case, instructions)
        measurements.append(measurement)
        recall_label: str = f"{measurement.recall:.0%}" if measurement.recall is not None else "—"
        verdict: str = "OK" if measurement.passed else "Ошибка"
        print(
            f"| {case.id}. {case.description} | {measurement.expected} | "
            f"{measurement.actual} | {recall_label} | {verdict} |"
        )

    recalls: list[float] = [item.recall for item in measurements if item.recall is not None]
    precisions: list[float] = [item.precision for item in measurements if item.precision is not None]
    manuals: list[Measurement] = [item for item in measurements if item.recall is None]
    manual_passed: int = sum(item.passed for item in manuals)
    full_passed: int = sum(item.passed for item in measurements)
    fact_passed: int = sum(item.facts_match is True for item in measurements)
    hit_count: int = sum(recall > 0 for recall in recalls)

    print(f"\n- **Recall@{TOP_K}** (среднее по запросам) — {mean(recalls):.1%}.")
    print(f"- Hit Rate@{TOP_K} — {hit_count}/{len(recalls)} ({hit_count / len(recalls):.1%}).")
    print(f"- Precision среди возвращённых фрагментов (среднее) — {mean(precisions):.1%}.")
    print(f"- Контекст с точными фактами и текстами — {fact_passed}/{len(recalls)}.")
    print(f"- Корректная ручная проверка — {manual_passed}/{len(manuals)} ({manual_passed / len(manuals):.1%}).")
    print(f"- Полностью корректные случаи — {full_passed}/{len(measurements)} ({full_passed / len(measurements):.1%}).")


if __name__ == "__main__":
    main()
