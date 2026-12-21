"""Локальный BM25-поиск по фрагментам учебной инструкции."""

import re
import sqlite3
from contextlib import closing

from snowballstemmer.russian_stemmer import RussianStemmer

from app.models import InstructionRule

TOP_K: int = 3
MIN_SCORE: float = 0.1
WEAK_SCORE: float = 1.0
RELATIVE_SCORE: float = 0.2
STOP_WORDS: frozenset[str] = frozenset({
    "а", "без", "бы", "был", "была", "были", "в", "во", "вопрос", "вопросы", "вы", "да", "для",
    "до", "его", "ее", "если", "есть", "же", "за", "и", "из", "или", "им",
    "к", "как", "какая", "какие", "какой", "какое", "ли", "меня", "мне", "мог", "могу",
    "можно", "мой", "моя", "мы", "на", "над", "нам", "наш", "но",
    "о", "об", "он", "она", "они", "от", "по", "под", "пожалуйста", "при", "про", "с",
    "со", "так", "то", "только", "у", "уже", "хочу", "что", "это", "я",
})


def tokenize(text: str) -> list[str]:
    """Нормализует русские словоформы для индекса и запроса."""
    words: list[str] = re.findall(r"[^\W\d_]+", text.casefold().replace("ё", "е"))
    stemmer: RussianStemmer = RussianStemmer()
    return stemmer.stemWords([word for word in words if word not in STOP_WORDS])


def search_rules(
    question: str, rules: list[InstructionRule]
) -> list[tuple[InstructionRule, float]]:
    """Ранжирует фрагменты с достаточным сигналом BM25."""
    terms: list[str] = list(dict.fromkeys(tokenize(question)))
    if not terms or not rules:
        return []

    query: str = " OR ".join(f'"{term}"' for term in terms)
    index_rows: list[tuple[str, str, str]] = [
        (rule.id, " ".join(tokenize(rule.title)), " ".join(tokenize(rule.text)))
        for rule in rules
    ]
    rules_by_id: dict[str, InstructionRule] = {rule.id: rule for rule in rules}

    with closing(sqlite3.connect(":memory:")) as database:
        database.execute(
            "CREATE VIRTUAL TABLE knowledge USING fts5(rule_id UNINDEXED, title, body)"
        )
        database.executemany("INSERT INTO knowledge VALUES (?, ?, ?)", index_rows)
        ranked: list[tuple[str, float]] = database.execute(
            """SELECT rule_id, -bm25(knowledge, 0.0, 2.0, 1.0) AS relevance
               FROM knowledge WHERE knowledge MATCH ?
               ORDER BY relevance DESC, rule_id""",
            (query,),
        ).fetchall()

    return [
        (rules_by_id[rule_id], score)
        for rule_id, score in ranked
        if score >= MIN_SCORE
    ]
