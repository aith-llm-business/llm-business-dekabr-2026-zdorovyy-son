"""Проверки применимости правил и сохранения фактов при BM25-поиске."""

import json
import unittest
from pathlib import Path

from app.context import build_context, load_instructions
from app.models import ContextReady, ContextResult, InstructionBook, ManualReview
from app.search import TOP_K

EXAMPLE_PATH: Path = Path(__file__).resolve().parents[1] / "data" / "example_request.json"


class ContextTests(unittest.TestCase):
    """Проверки ключевых условий сборки контекста."""

    def setUp(self) -> None:
        """Загружает инструкцию и вход учебного обращения."""
        self.instructions: InstructionBook = load_instructions()
        self.request: dict[str, object] = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))

    def test_delay_without_date(self) -> None:
        """При отсутствии даты выбирается применимое правило задержки."""
        result: ContextResult = build_context(self.request, self.instructions)
        self.assertIsInstance(result, ContextReady)
        assert isinstance(result, ContextReady)
        self.assertEqual(result.context.model_dump(mode="json", exclude={"instructions"}), self.request)
        rule_ids: list[str] = [fragment.id for fragment in result.context.instructions]
        self.assertIn("2", rule_ids)
        self.assertNotIn("3", rule_ids)
        self.assertLessEqual(len(rule_ids), TOP_K)

    def test_confirmed_date(self) -> None:
        """Новая дата сохраняется, правило соответствует её наличию."""
        self.request["confirmed_delivery_date"] = "2026-12-16"
        result: ContextResult = build_context(self.request, self.instructions)
        self.assertIsInstance(result, ContextReady)
        assert isinstance(result, ContextReady)
        self.assertEqual(result.context.model_dump(mode="json", exclude={"instructions"}), self.request)
        rule_ids: list[str] = [fragment.id for fragment in result.context.instructions]
        self.assertIn("3", rule_ids)
        self.assertNotIn("2", rule_ids)

    def test_conflicting_dates(self) -> None:
        """Противоречивые даты требуют ручной проверки."""
        self.request["confirmed_delivery_date"] = "2026-12-13"
        result: ContextResult = build_context(self.request, self.instructions)
        self.assertIsInstance(result, ManualReview)
        self.assertEqual(result.model_dump().get("reason"), "conflicting_dates")
        self.assertNotIn("context", result.model_dump())

    def test_question_with_multiple_rules(self) -> None:
        """BM25 возвращает несколько фрагментов для составного вопроса."""
        request: dict[str, object] = {
            "question": "Сколько стоит доставка по городу и подъём на этаж?",
            "request_date": "2026-12-14",
            "planned_delivery_date": None,
            "status": None,
            "confirmed_delivery_date": None,
        }
        result: ContextResult = build_context(request, self.instructions)
        self.assertIsInstance(result, ContextReady)
        assert isinstance(result, ContextReady)
        self.assertEqual({fragment.id for fragment in result.context.instructions}, {"12", "14", "16"})

    def test_missing_order_card(self) -> None:
        """Для трек-номера требуется карточка заказа."""
        request: dict[str, object] = {
            "question": "Где посмотреть мой трек-номер?",
            "request_date": "2026-12-14",
            "planned_delivery_date": None,
            "status": None,
            "confirmed_delivery_date": None,
        }
        result: ContextResult = build_context(request, self.instructions)
        self.assertIsInstance(result, ManualReview)
        self.assertEqual(result.model_dump().get("reason"), "no_matching_rule")
        self.assertNotIn("context", result.model_dump())

    def test_outside_scope(self) -> None:
        """Правило маршрутизации передаёт вопрос о гарантии оператору."""
        self.request["question"] = "Какой гарантийный срок на кровать?"
        result: ContextResult = build_context(self.request, self.instructions)
        self.assertIsInstance(result, ManualReview)
        self.assertEqual(result.model_dump().get("reason"), "outside_scope")
        self.assertNotIn("context", result.model_dump())

    def test_empty_instructions(self) -> None:
        """Без учебных правил контекст для LLM не собирается."""
        instructions: InstructionBook = InstructionBook(rules=[])
        result: ContextResult = build_context(self.request, instructions)
        self.assertIsInstance(result, ManualReview)
        self.assertEqual(result.model_dump().get("reason"), "no_matching_rule")
        self.assertNotIn("context", result.model_dump())
