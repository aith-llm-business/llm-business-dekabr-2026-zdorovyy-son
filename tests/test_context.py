"""Проверки сборки при изменении набора учебных правил."""

import json
import unittest
from pathlib import Path

from app.context import build_context, load_instructions
from app.models import ContextResult, InstructionBook, InstructionRule, ManualReview

EXAMPLE_PATH: Path = Path(__file__).resolve().parents[1] / "data" / "example_request.json"


class ContextTests(unittest.TestCase):
    """Проверки однозначности выбора при изменении инструкции."""

    def test_overlapping_rules(self) -> None:
        """Два подходящих правила требуют ручной проверки."""
        request: object = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        instructions: InstructionBook = load_instructions()
        duplicate: InstructionRule = instructions.rules[0].model_copy(update={"id": "4"})
        instructions.rules.append(duplicate)

        result: ContextResult = build_context(request, instructions)

        self.assertIsInstance(result, ManualReview)
        self.assertEqual(result.model_dump().get("reason"), "multiple_matching_rules")
        self.assertNotIn("context", result.model_dump())

    def test_empty_instructions(self) -> None:
        """Без учебных правил контекст для LLM не собирается."""
        request: object = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        instructions: InstructionBook = InstructionBook(rules=[])

        result: ContextResult = build_context(request, instructions)

        self.assertIsInstance(result, ManualReview)
        self.assertEqual(result.model_dump().get("reason"), "no_matching_rule")
        self.assertNotIn("context", result.model_dump())
