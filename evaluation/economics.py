"""Расчёт затрат на решение и мощности одного сервера."""

from dataclasses import dataclass
from decimal import Decimal
from math import floor
from statistics import quantiles

from evaluation.benchmark import Run

PILOT: int = 5000
OPEN_MODEL: str = "openai/gpt-oss-20b"
HOURS: int = 20 * 8
PEAK_FACTOR: float = 2.0
UTILIZATION: float = 0.8
PURCHASE_USD: int = 2899
LIFETIME_MONTHS: int = 36
MAINTENANCE_USD: int = 25
SPACE_USD: int = 10
KWH_USD: float = 0.1476
IDLE_KW: float = 0.1
EXTRA_KW: float = 0.35
PREFILL_TPS: float = 5170.56
DECODE_TPS: float = 161.77
SPEED_FACTOR: float = 0.5
OVERHEAD_S: float = 0.2


@dataclass(frozen=True)
class Totals:
    """Суммы за один запуск с учётом всех попыток."""

    tokens_in: int | None
    tokens_out: int | None
    cost: Decimal | None

    @property
    def tokens(self) -> int | None:
        """Суммирует вход и выход до расчёта квантилей."""
        if self.tokens_in is None or self.tokens_out is None:
            return None
        return self.tokens_in + self.tokens_out


def totals(run: Run) -> Totals:
    """Сохраняет пропуски и учитывает нулевые расходы локальной проверки."""
    inputs: list[int] = [a.input_tokens for a in run.attempts if a.input_tokens is not None]
    outputs: list[int] = [a.output_tokens for a in run.attempts if a.output_tokens is not None]
    costs: list[Decimal] = [a.cost_usd for a in run.attempts if a.cost_usd is not None]
    count: int = len(run.attempts)
    return Totals(
        sum(inputs) if len(inputs) == count else None,
        sum(outputs) if len(outputs) == count else None,
        sum(costs, Decimal(0)) if len(costs) == count else None,
    )


def percentiles(values: list[float]) -> tuple[float, float, float]:
    """Вычисляет p50, p90 и p95 линейной интерполяцией по индексам 0…n−1."""
    cuts: list[float] = quantiles(values, n=100, method="inclusive")
    return cuts[49], cuts[89], cuts[94]


@dataclass(frozen=True)
class ApiBudget:
    """Расходы на набор и средняя стоимость одной решённой задачи."""

    solved: int
    spend: Decimal
    missing_costs: int

    @property
    def unit(self) -> Decimal | None:
        """Распределяет все известные затраты по успешным исходам."""
        return self.spend / self.solved if self.solved else None


def api_budget(runs: list[Run]) -> ApiBudget:
    """Учитывает оплаченные вызовы в том числе у нерешённых задач."""
    costs: list[Decimal] = [
        a.cost_usd for run in runs for a in run.attempts if a.cost_usd is not None
    ]
    return ApiBudget(
        sum(run.solved for run in runs),
        sum(costs, Decimal(0)),
        sum(a.cost_usd is None for run in runs for a in run.attempts),
    )


@dataclass(frozen=True)
class Server:
    """Стоимость и предел мощности одной рабочей станции."""

    seconds_per_solution: float
    capacity: int
    fixed: float
    variable: float

    def monthly(self, volume: int) -> float:
        """Считает расходы только внутри доступной мощности."""
        if volume > self.capacity:
            raise ValueError("Нагрузка превышает мощность одной станции")
        return self.fixed + self.variable * volume

    def crossing(self, unit: Decimal) -> float | None:
        """Возвращает точку равенства при более дорогом API на запрос."""
        difference: float = float(unit) - self.variable
        return self.fixed / difference if difference > 0 else None


def server_budget(runs: list[Run], speed: float = SPEED_FACTOR) -> Server:
    """Оценивает время на задачу по токенам открытой модели и локальным шагам."""
    work: float = 0.0
    for run in runs:
        work += max(0.0, run.seconds - sum(a.seconds for a in run.attempts))
        for attempt in run.attempts:
            # При пропуске учитываем полный лимит ответа и длинный вход.
            prompt: int = attempt.input_tokens if attempt.input_tokens is not None else 2048
            output: int = attempt.output_tokens if attempt.output_tokens is not None else attempt.limit
            work += OVERHEAD_S + (prompt / PREFILL_TPS + output / DECODE_TPS) / speed
    solved: int = sum(run.solved for run in runs)
    seconds: float = work / solved
    capacity: int = floor(HOURS * 3600 * UTILIZATION / PEAK_FACTOR / seconds)
    fixed: float = (
        PURCHASE_USD / LIFETIME_MONTHS + MAINTENANCE_USD + SPACE_USD
        + HOURS * IDLE_KW * KWH_USD
    )
    return Server(seconds, capacity, fixed, seconds / 3600 * EXTRA_KW * KWH_USD)
