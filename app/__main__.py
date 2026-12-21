"""Команда сборки контекста для одного учебного обращения."""

import argparse
import json
from pathlib import Path

from app.context import build_context, load_instructions
from app.models import ContextResult


def main() -> None:
    """Читает обращение из JSON и выводит результат сборки."""
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        description="Собрать контекст учебного обращения о задержке доставки."
    )
    parser.add_argument("request_file", type=Path, help="Путь к JSON-файлу обращения")
    args: argparse.Namespace = parser.parse_args()
    request_file: Path = args.request_file
    raw_request: object = json.loads(request_file.read_text(encoding="utf-8"))
    result: ContextResult = build_context(raw_request, load_instructions())
    print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
