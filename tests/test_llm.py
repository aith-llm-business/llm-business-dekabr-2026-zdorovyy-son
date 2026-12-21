"""Проверки подключения SDK без обращения к шлюзу."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from app.llm import LLMSettings, create_client

EXAMPLE_ENV_PATH: Path = Path(__file__).resolve().parents[1] / ".env.example"


class LLMSettingsTests(unittest.TestCase):
    """Проверки загрузки параметров и обработки ключа."""

    def test_create_client_from_settings(self) -> None:
        """Клиент использует адрес шлюза и ключ из окружения."""
        test_key: str = "synthetic-test-key"
        with patch.dict(os.environ, {"OPENAI_API_KEY": test_key}, clear=True):
            settings: LLMSettings = LLMSettings(_env_file=EXAMPLE_ENV_PATH)
            with create_client(settings) as client:
                self.assertEqual(str(client.base_url).rstrip("/"), "https://disputa.ru/api/llm/v1")
                self.assertEqual(client.api_key, test_key)
                self.assertEqual(settings.model, "claude-haiku-5-5")
            self.assertNotIn(test_key, repr(settings))

    def test_empty_api_key(self) -> None:
        """Пустой ключ в шаблоне требует заполнения."""
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValidationError) as raised:
                LLMSettings(_env_file=EXAMPLE_ENV_PATH)
        self.assertIn(
            ("api_key",),
            [issue["loc"] for issue in raised.exception.errors(include_input=False)],
        )
