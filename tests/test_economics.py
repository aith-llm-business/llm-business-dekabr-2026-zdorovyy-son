"""Проверки учёта повторов, пропусков и ограничений сервера."""

import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import Mock

from app.context import load_instructions
from app.draft import Attempt, run_pipeline
from app.models import ManualReview
from evaluation.benchmark import Run
from evaluation.economics import api_budget, percentiles, server_budget, totals


class EconomicsTests(unittest.TestCase):
    """Проверяет расчёт на искусственном журнале без обращения к сети."""

    def record(self, solved: bool, attempts: list[Attempt]) -> Run:
        """Создаёт учебное наблюдение."""
        return Run(
            case_id="test", model="test", started_utc=datetime.now(timezone.utc),
            seconds=5, status="test", solved=solved, retrieved=[], attempts=attempts, answer=None,
        )

    def test_paid_errors(self) -> None:
        """Неудачные попытки и нерешённая задача входят в числитель."""
        failed: Attempt = Attempt(
            limit=100, seconds=1, input_tokens=20, output_tokens=10,
            cost_usd=Decimal("0.01"), error="invalid_format",
        )
        success: Attempt = Attempt(
            limit=100, seconds=1, input_tokens=30, output_tokens=20, cost_usd=Decimal("0.02"),
        )
        run: Run = self.record(True, [failed, success])
        self.assertEqual(totals(run).tokens, 80)
        self.assertEqual(totals(run).cost, Decimal("0.03"))
        self.assertEqual(api_budget([run, self.record(False, [failed])]).unit, Decimal("0.04"))
        self.assertIsNone(api_budget([self.record(False, [failed])]).unit)

    def test_missing_and_zero_usage(self) -> None:
        """Пропуск расхода отличается от локального решения без API."""
        missing: Run = self.record(False, [Attempt(limit=100, seconds=1, error="connection")])
        self.assertIsNone(totals(missing).tokens)
        self.assertIsNone(totals(missing).cost)
        self.assertEqual(api_budget([missing]).missing_costs, 1)
        local: Run = self.record(True, [])
        self.assertEqual(totals(local).tokens, 0)
        self.assertEqual(totals(local).cost, Decimal(0))

    def test_percentiles(self) -> None:
        """Проверяет линейную интерполяцию между наблюдениями."""
        self.assertEqual(percentiles([0, 100]), (50, 90, 95))

    def test_server_capacity(self) -> None:
        """Месячный бюджет одной станции ограничен её мощностью."""
        attempt: Attempt = Attempt(limit=100, seconds=1, input_tokens=20, output_tokens=10)
        server = server_budget([self.record(True, [attempt])])
        self.assertGreater(server.monthly(server.capacity), server.fixed)
        with self.assertRaises(ValueError):
            server.monthly(server.capacity + 1)

    def test_review_avoids_api(self) -> None:
        """Противоречивые даты передаются оператору без запроса к модели."""
        client: Mock = Mock()
        result = run_pipeline(
            {
                "question": "Где заказ?", "request_date": "2026-12-14",
                "planned_delivery_date": "2026-12-13", "status": "В пути",
                "confirmed_delivery_date": "2026-12-13",
            },
            load_instructions(), client, "test",
        )
        self.assertIsInstance(result.answer, ManualReview)
        self.assertEqual(result.attempts, [])
        self.assertEqual(client.mock_calls, [])
