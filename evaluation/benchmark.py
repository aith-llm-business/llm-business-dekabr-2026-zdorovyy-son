"""Замер полного времени, расходов и исходов учебных обращений."""

import argparse
import json
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from openai import OpenAI
from pydantic import BaseModel, Field

from app.context import load_instructions
from app.draft import Attempt, Draft, PipelineResult, run_pipeline
from app.llm import LLMSettings, create_client
from app.models import InstructionBook, ManualReview
from evaluation.evaluate import CASES_PATH, EvaluationCase, EvaluationSet, ExpectedManual

MODELS: tuple[str, ...] = (
    "claude-haiku-5-5",
    "deepseek/deepseek-v4.1-flash",
    "openai/gpt-oss-20b",
)
LOG_PATH: Path = Path(__file__).with_name("runs.jsonl")


class Run(BaseModel):
    """Обезличенный журнал одного обращения со всеми попытками."""

    case_id: str = Field()
    model: str = Field()
    started_utc: datetime = Field()
    seconds: float = Field(ge=0)
    status: str = Field()
    solved: bool = Field()
    retrieved: list[str] = Field()
    attempts: list[Attempt] = Field()
    answer: Draft | ManualReview | None = Field()


def assess(case: EvaluationCase, result: PipelineResult) -> tuple[str, bool]:
    """Сверяет исход с эталоном после завершения пайплайна."""
    if isinstance(result.answer, ManualReview):
        correct: bool = (
            isinstance(case.expected, ExpectedManual)
            and result.answer.reason == case.expected.reason
        )
        return result.answer.reason, correct
    if result.answer is None:
        return result.attempts[-1].error or "failed", False
    if isinstance(case.expected, ExpectedManual):
        return "unexpected_draft", False
    if not set(case.expected.rule_ids) <= set(result.retrieved):
        return "retrieval_miss", False
    if not set(case.expected.rule_ids) <= set(result.answer.sources):
        return "missing_sources", False
    return "draft", True


def measure(
    case: EvaluationCase, model: str, instructions: InstructionBook, client: OpenAI
) -> Run:
    """Измеряет время от получения входа до результата или ошибки."""
    timestamp: datetime = datetime.now(timezone.utc)
    start: float = perf_counter()
    result: PipelineResult = run_pipeline(case.input, instructions, client, model)
    elapsed: float = perf_counter() - start
    status: str
    solved: bool
    status, solved = assess(case, result)
    return Run(
        case_id=case.id, model=model, started_utc=timestamp,
        seconds=round(elapsed, 6), status=status, solved=solved,
        retrieved=result.retrieved, attempts=result.attempts, answer=result.answer,
    )


def main() -> None:
    """Запускает по одному последовательному потоку на модель."""
    parser: argparse.ArgumentParser = argparse.ArgumentParser()
    parser.add_argument("--log", type=Path, default=LOG_PATH)
    args: argparse.Namespace = parser.parse_args()
    path: Path = args.log
    raw_cases: object = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    dataset: EvaluationSet = EvaluationSet.model_validate(raw_cases)
    instructions: InstructionBook = load_instructions()
    settings: LLMSettings = LLMSettings()
    completed: set[tuple[str, str]] = set()
    if path.exists():
        line: str
        for line in path.read_text(encoding="utf-8").splitlines():
            record: Run = Run.model_validate(json.loads(line))
            if (record.model, record.case_id) in completed:
                raise ValueError("В журнале повторяется пара модели и обращения")
            completed.add((record.model, record.case_id))

    with (
        create_client(settings).with_options(max_retries=0, timeout=90) as client,
        path.open("a", encoding="utf-8") as log,
        ThreadPoolExecutor(max_workers=len(MODELS)) as pool,
    ):
        case: EvaluationCase
        for case in dataset.cases:
            futures: list[Future[Run]] = [
                pool.submit(measure, case, model, instructions, client)
                for model in MODELS if (model, case.id) not in completed
            ]
            future: Future[Run]
            for future in futures:
                run: Run = future.result()
                log.write(run.model_dump_json() + "\n")
                log.flush()
                print(run.case_id, run.model, run.status, run.seconds, flush=True)


if __name__ == "__main__":
    main()
