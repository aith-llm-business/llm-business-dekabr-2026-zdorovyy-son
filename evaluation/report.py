"""Пересчёт таблиц и графика по журналу без доступа к API."""

import argparse
import csv
import json
from os.path import relpath
from collections import Counter
from decimal import Decimal
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from app.draft import Attempt
from evaluation.benchmark import CASES_PATH, LOG_PATH, MODELS, EvaluationSet, Run
from evaluation.economics import (
    HOURS, IDLE_KW, KWH_USD, OPEN_MODEL, PILOT, ApiBudget, Server, Totals,
    api_budget, percentiles, server_budget, totals,
)

LABELS: dict[str, str] = {
    "claude-haiku-5-5": "Claude Haiku 5.5",
    "deepseek/deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
    OPEN_MODEL: "GPT-OSS 20B",
}
SENSITIVITY_RATES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "deepseek/deepseek-v4.1-flash": (Decimal("0.30"), Decimal("1.20")),
    OPEN_MODEL: (Decimal("0.30"), Decimal("0.60")),
}


def count_label(number: int | float) -> str:
    """Форматирует число задач с пробелами между разрядами."""
    return f"{number:,.0f}".replace(",", " ")


def read_runs(path: Path) -> dict[str, list[Run]]:
    """Проверяет полноту и уникальность пар модель–обращение."""
    dataset: EvaluationSet = EvaluationSet.model_validate(json.loads(CASES_PATH.read_text(encoding="utf-8")))
    records: list[Run] = [
        Run.model_validate(json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines()
    ]
    expected: set[tuple[str, str]] = {(model, case.id) for model in MODELS for case in dataset.cases}
    actual: set[tuple[str, str]] = {(run.model, run.case_id) for run in records}
    if expected != actual or len(records) != len(expected):
        raise ValueError(f"Журнал неполный или содержит повторы. Ожидалось {len(expected)} пар, получено {len(records)}.")
    return {model: sorted((r for r in records if r.model == model), key=lambda r: r.case_id)
            for model in MODELS}


def write_csv(groups: dict[str, list[Run]], path: Path) -> None:
    """Сохраняет одну строку на запуск с агрегированными расходами."""
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["case_id", "model", "status", "solved", "seconds", "calls",
                         "input_tokens", "output_tokens", "total_tokens", "cost_usd"])
        for runs in groups.values():
            for run in runs:
                values: Totals = totals(run)
                writer.writerow([run.case_id, run.model, run.status, int(run.solved), run.seconds,
                                 len(run.attempts), values.tokens_in, values.tokens_out,
                                 values.tokens, values.cost])


def quantile_table(runs: list[Run]) -> list[str]:
    """Рассчитывает квантили для каждого показателя на полных наблюдениях."""
    values: list[Totals] = [totals(run) for run in runs]
    rows: dict[str, list[float]] = {
        "Время, с": [run.seconds for run in runs],
        "Входные токены": [v.tokens_in for v in values if v.tokens_in is not None],
        "Выходные токены": [v.tokens_out for v in values if v.tokens_out is not None],
        "Всего токенов": [v.tokens for v in values if v.tokens is not None],
    }
    lines: list[str] = ["| Показатель | N | p50 | p90 | p95 |", "| --- | ---: | ---: | ---: | ---: |"]
    for label, series in rows.items():
        cuts: str = " | ".join(f"{p:.2f}" for p in percentiles(series)) if len(series) > 1 else "— | — | —"
        lines.append(f"| {label} | {len(series)} | {cuts} |")
    return lines


def plot(budgets: dict[str, ApiBudget], server: Server, path: Path) -> None:
    """Сравнивает все API и ограничивает линию сервера его мощностью."""
    figure, axes = plt.subplots(figsize=(11, 6.2), layout="constrained")
    maximum: int = max(round(server.capacity * 1.12), PILOT)
    axes.set_title("Месячные расходы на обработку обращений о доставке", loc="left", fontsize=15)
    axes.set_xlabel("Решённые задачи в месяц")
    axes.set_ylabel("Полные расходы в месяц, USD")
    axes.grid(alpha=0.2)
    axes.set_axisbelow(True)
    for model, budget in budgets.items():
        if budget.unit is None:
            continue
        label: str = LABELS[model] + " · API"
        if budget.missing_costs:
            label += " (нижняя граница)"
        axes.plot([0, maximum], [0, maximum * float(budget.unit)], label=label, linewidth=2)
        crossing: float | None = server.crossing(budget.unit)
        if crossing is not None and crossing <= server.capacity:
            axes.scatter([crossing], [server.fixed + crossing * server.variable], zorder=5)
            axes.annotate(f"{crossing:,.0f}", (crossing, server.fixed + crossing * server.variable),
                          xytext=(0, 10), textcoords="offset points", ha="center")
    axes.plot([0, server.capacity], [server.fixed, server.monthly(server.capacity)],
              color="#8b2f62", linewidth=2.6, label="GPT-OSS 20B · RTX 3090")
    axes.scatter([server.capacity], [server.monthly(server.capacity)], color="#8b2f62", zorder=5)
    for volume, label in [(PILOT, "Пилот"), (server.capacity, "Предел")]:
        axes.axvline(volume, color="#596574", linestyle="--", linewidth=1)
        axes.text(volume, 0.96, f" {label} · {count_label(volume)}", transform=axes.get_xaxis_transform(),
                  fontsize=10, va="top", ha="left" if volume == PILOT else "right")
    axes.set_xlim(0, maximum)
    axes.set_ylim(0, axes.get_ylim()[1] * 1.12)
    axes.legend(loc="center left", framealpha=0.95)
    figure.savefig(path, dpi=160)
    plt.close(figure)


def model_report(model: str, runs: list[Run]) -> list[str]:
    """Показывает статистику запусков, отклонения и пробелы в телеметрии."""
    calls: list[Attempt] = [a for run in runs for a in run.attempts]
    active: list[Run] = [run for run in runs if run.attempts]
    errors: Counter[str] = Counter(a.error for a in calls if a.error)
    failures: str = ", ".join(f"{run.case_id} ({run.status})" for run in runs if not run.solved) or "нет"
    returned: str = ", ".join(sorted({a.model for a in calls if a.model}))
    failed_calls: str = ", ".join(
        f"№ {run.case_id}, попытка {index} ({attempt.error})"
        for run in runs for index, attempt in enumerate(run.attempts, start=1) if attempt.error
    )
    result: list[str] = [
        f"### {LABELS[model]}", "",
        f"Запрошена `{model}`. Идентификаторы в ответах шлюза — {returned}. "
        f"Запусков — {len(runs)}, из них с API — {len(active)}. Вызовов — {len(calls)}, "
        f"повторных — {len(calls) - len(active)}.", "",
        *quantile_table(runs), "",
        "Только обращения с API, включая поиск и повторы.", "",
        *quantile_table(active), "",
        f"Нерешённые обращения — {failures}. Ошибки попыток — "
        + (", ".join(f"{key} × {count}" for key, count in sorted(errors.items())) or "нет") + ".", "",
        "Пропуски по вызовам (вход / выход / стоимость / кэш / рассуждение) — "
        + " / ".join(str(sum(getattr(a, name) is None for a in calls)) for name in
                     ("input_tokens", "output_tokens", "cost_usd", "cached_tokens", "reasoning_tokens")) + ".",
        "",
    ]
    if failed_calls:
        result.extend([f"Детализация ошибок — {failed_calls}.", ""])
    return result


def cost_table(
    groups: dict[str, list[Run]], budgets: dict[str, ApiBudget], server: Server | None
) -> list[str]:
    """Сравнивает все расходы и месячные бюджеты при одинаковой нагрузке."""
    lines: list[str] = [
        f"## Бюджет на {count_label(PILOT)} решённых задач в месяц", "",
        "Все суммы в USD. Платежи за API считаем переменными, фиксированная плата принята равной нулю. "
        "При пропуске стоимости знак ≥ означает нижнюю границу по известным списаниям.", "",
        "| Вариант | Запусков | Решено | Набор, $ | Переменные на задачу, $ | Фиксированные в месяц, $ | Месяц, $ | Полная цена задачи, $ |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for model, budget in budgets.items():
        prefix: str = "≥" if budget.missing_costs else ""
        cost: str = f"{prefix}{budget.spend:.8f}"
        unit: str = f"{prefix}{budget.unit:.8f}" if budget.unit is not None else "—"
        month: str = f"{prefix}{budget.unit * PILOT:.4f}" if budget.unit is not None else "—"
        lines.append(f"| {LABELS[model]} · API | {len(groups[model])} | {budget.solved} | "
                     f"{cost} | {unit} | 0 | {month} | {unit} |")
    if server is None:
        lines.append("| RTX 3090 · расчёт | — | — | — | — | — | Нет решённых задач | — |")
    elif PILOT <= server.capacity:
        month_cost: float = server.monthly(PILOT)
        lines.append(f"| RTX 3090 · расчёт | — | — | — | {server.variable:.8f} | "
                     f"{server.fixed:.2f} | {month_cost:.4f} | {month_cost / PILOT:.8f} |")
    else:
        lines.append("| RTX 3090 · расчёт | — | — | — | — | — | За пределом мощности | — |")
    return lines


def sensitivity(groups: dict[str, list[Run]], budgets: dict[str, ApiBudget]) -> list[str]:
    """Оценивает влияние пропусков без подмены фактических сумм в журнале."""
    lines: list[str] = []
    for model, runs in groups.items():
        budget: ApiBudget = budgets[model]
        if not budget.missing_costs or not budget.solved:
            continue
        rate_in: Decimal
        rate_out: Decimal
        rate_in, rate_out = SENSITIVITY_RATES[model]
        extra: Decimal = Decimal(0)
        missing: list[str] = []
        for run in runs:
            for index, attempt in enumerate(run.attempts, start=1):
                if attempt.cost_usd is not None:
                    continue
                missing.append(f"№ {run.case_id}, попытка {index}")
                tokens_in: int = attempt.input_tokens if attempt.input_tokens is not None else 2048
                tokens_out: int = attempt.output_tokens if attempt.output_tokens is not None else attempt.limit
                extra += (tokens_in * rate_in + tokens_out * rate_out) / 1_000_000
        projected: Decimal = (budget.spend + extra) * PILOT / budget.solved
        lines.extend([
            f"**{LABELS[model]}** — нет цены для {', '.join(missing)}. Если за эти попытки "
            f"начислить {rate_in} $ за миллион входных и {rate_out} $ за миллион выходных токенов, "
            f"добавится {extra:.8f} $ за набор. При отсутствии счётчиков берём вход 2 048 и полный "
            f"лимит ответа. Бюджет пилота в этом сценарии — {projected:.4f} $. Это оценка чувствительности.", "",
        ])
    return lines


def comparison(budgets: dict[str, ApiBudget], server: Server, ideal: Server) -> list[str]:
    """Сопоставляет окупаемость с физическим пределом станции."""
    lines: list[str] = [
        "## Свой сервер и точки пересечения", "",
        f"На одну решённую задачу приходится {server.seconds_per_solution:.3f} с работы станции. "
        f"При {HOURS} ч в месяц, двукратном пике и загрузке до 80% получаем "
        f"**{count_label(server.capacity)} решений в месяц**. На полной скорости опубликованного теста "
        f"оценка возрастает до {count_label(ideal.capacity)}.", "",
        f"Постоянные расходы — {server.fixed:.2f} $ в месяц, включая "
        f"{HOURS * IDLE_KW * KWH_USD:.2f} $ за электричество в простое. "
        f"Переменные — {server.variable:.8f} $ на решение. "
        f"При максимальной нагрузке сервер стоит {server.monthly(server.capacity):.2f} $ в месяц.", "",
        "![Расходы по моделям и предел мощности](costs.png)", "",
        "| API | Равенство расходов, задач/мес. | Где сервер дешевле | API на пределе мощности, $/мес. |",
        "| --- | ---: | --- | ---: |",
    ]
    for model in (OPEN_MODEL, *[name for name in MODELS if name != OPEN_MODEL]):
        budget: ApiBudget = budgets[model]
        if budget.unit is None:
            lines.append(f"| {LABELS[model]} | — | Нет решённых задач | — |")
            continue
        crossing: float | None = server.crossing(budget.unit)
        threshold: str = count_label(crossing) if crossing is not None else "Нет"
        interval: str = "Нет в пределах мощности"
        if crossing is not None and crossing < server.capacity:
            interval = f"{count_label(int(crossing) + 1)}–{count_label(server.capacity)}"
        if budget.missing_costs:
            threshold += " (по известным расходам)"
        lines.append(f"| {LABELS[model]} | {threshold} | {interval} | {budget.unit * server.capacity:.2f} |")
    threshold_price: float = server.monthly(server.capacity) / server.capacity
    lines.extend([
        "",
        f"При предельной загрузке полная цена решения на станции — {threshold_price:.8f} $. "
        "Чтобы сервер стал дешевле хотя бы на части диапазона, цена решения через API "
        "должна превысить этот уровень. При меньшей загрузке доля постоянных затрат на задачу растёт.",
    ])
    return lines


def example(run: Run, budget: ApiBudget) -> list[str]:
    """Показывает арифметику конкретного запуска и всей модели."""
    values: Totals = totals(run)
    parts: str = " + ".join(str(a.cost_usd) for a in run.attempts)
    return [
        "## Проверка расчёта по журналу", "",
        f"Обращение № {run.case_id}, `{run.model}`. За {run.seconds:.3f} с выполнено "
        f"{len(run.attempts)} вызовов. Вход — {values.tokens_in}, выход — {values.tokens_out}, "
        f"всего — {values.tokens} токенов. Расход по попыткам в USD — {parts} = {values.cost}. "
        "Стоимость уже включает кэш и токены рассуждения. BM25 и проверка карточки локальны.", "",
        f"Известные расходы на весь набор — {budget.spend:.8f} $. "
        f"Делим на {budget.solved} решённых задач и получаем {budget.unit:.8f} $ за решение. "
        f"При {count_label(PILOT)} решениях это {budget.unit * PILOT:.4f} $ в месяц.", "",
    ]


def main() -> None:
    """Пересчитывает все артефакты из сохранённого журнала."""
    parser: argparse.ArgumentParser = argparse.ArgumentParser()
    parser.add_argument("--log", type=Path, default=LOG_PATH)
    args: argparse.Namespace = parser.parse_args()
    path: Path = args.log
    groups: dict[str, list[Run]] = read_runs(path)
    budgets: dict[str, ApiBudget] = {model: api_budget(runs) for model, runs in groups.items()}
    server: Server | None = server_budget(groups[OPEN_MODEL]) if budgets[OPEN_MODEL].solved else None
    write_csv(groups, path.with_name("runs.csv"))
    method: str = relpath(Path(__file__).with_name("method.md"), path.parent)
    lines: list[str] = [
        "# Экономика помощника по доставке", "",
        "Строки по обращениям доступны в [таблице](runs.csv), отдельные попытки и ответы — "
        f"в [журнале]({path.name}). [Методика и источники]({method}).", "",
        *cost_table(groups, budgets, server), "",
        *sensitivity(groups, budgets),
        "## Время и токены", "",
        "Первый блок для каждой модели включает локальные проверки с нулевым расходом токенов. "
        "Второй показывает ожидание при обращении к API. Для каждого показателя N — число "
        "запусков с полными данными. Пропуски исключаются только из соответствующей строки.", "",
    ]
    for model, runs in groups.items():
        lines.extend(model_report(model, runs))
    example_run: Run | None = next(
        (run for run in groups[OPEN_MODEL] if len(run.attempts) > 1 and totals(run).cost is not None),
        None,
    )
    if example_run is None:
        example_run = next(
            (run for run in groups[OPEN_MODEL] if run.attempts and totals(run).cost is not None), None
        )
    if example_run is not None and budgets[OPEN_MODEL].solved:
        lines.extend(example(example_run, budgets[OPEN_MODEL]))
    if server is not None:
        ideal: Server = server_budget(groups[OPEN_MODEL], speed=1.0)
        plot(budgets, server, path.with_name("costs.png"))
        open_runs: list[Run] = groups[OPEN_MODEL]
        open_calls: list[Attempt] = [a for run in open_runs for a in run.attempts]
        if open_calls and all(a.input_tokens is not None and a.output_tokens is not None for a in open_calls):
            input_sum: int = sum(a.input_tokens or 0 for a in open_calls)
            output_sum: int = sum(a.output_tokens or 0 for a in open_calls)
            largest: int = max((a.input_tokens or 0) + (a.output_tokens or 0) for a in open_calls)
            local: float = sum(run.seconds - sum(a.seconds for a in run.attempts) for run in open_runs)
            lines.extend([
                "## Нагрузка открытой модели", "",
                f"За {len(open_calls)} вызовов получено {input_sum} входных и {output_sum} выходных токенов. "
                f"Максимальная длина одного вызова с ответом — {largest} токенов. "
                f"Локальные шаги и паузы заняли {local:.3f} с за весь набор. "
                f"Делим расчётное время всех попыток и локальных шагов на {budgets[OPEN_MODEL].solved} решений.", "",
            ])
        lines.extend(comparison(budgets, server, ideal))
    else:
        lines.append("Для открытой модели нет решённых задач. Мощность в решениях и цену решения оценить нельзя.")
    readme: str = relpath(Path(__file__).resolve().parents[1] / "README.md", path.parent)
    lines.extend(["", f"[Выбор для пилота]({readme}#решение-для-пилота)."])
    path.with_name("economics.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
