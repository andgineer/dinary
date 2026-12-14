"""Select spelling-matched historical assignments for a receipt batch."""

import math
import sqlite3
import unicodedata
from collections import Counter, deque
from collections.abc import Collection, Iterator
from contextlib import nullcontext

from dinary.db.classification_rules import ExampleRule, list_example_rules
from dinary.db.storage import connection

_EXAMPLE_LIMIT = 8
_SERBIAN_LATIN = str.maketrans(
    "абвгдежзијклмнопрстћуфхцчш",
    "abvgdežzijklmnoprstćufhcčš",
) | str.maketrans({"ђ": "dj", "љ": "lj", "њ": "nj", "џ": "dž", "đ": "dj"})


def _comparison_key(name: str) -> str:
    translated = name.casefold().translate(_SERBIAN_LATIN)
    letters = "".join(
        char if char.isalpha() else " "
        for char in unicodedata.normalize("NFD", translated)
        if not unicodedata.category(char).startswith("M")
    )
    return " ".join(letters.split())


def _ngrams(key: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for word in key.split():
        padded = f" {word} "
        for length in range(3, 6):
            counts.update(padded[i : i + length] for i in range(len(padded) - length + 1))
    return counts


def _unit_vector(counts: Counter[str], idf: dict[str, float]) -> dict[str, float]:
    weights = {gram: count * idf[gram] for gram, count in counts.items() if gram in idf}
    norm = math.sqrt(math.fsum(weight * weight for weight in weights.values()))
    return {gram: weight / norm for gram, weight in weights.items()}


def _rank(
    query: dict[str, float],
    candidates: list[tuple[ExampleRule, dict[str, float]]],
) -> Iterator[ExampleRule]:
    if not query:
        return
    scores = []
    for rule, vector in candidates:
        score = math.fsum(weight * vector.get(gram, 0.0) for gram, weight in query.items())
        if score > 0:
            scores.append((score, rule))
    for _, rule in sorted(scores, key=lambda entry: entry[0], reverse=True):
        yield rule


def _interleave(rankings: deque[Iterator[ExampleRule]]) -> list[ExampleRule]:
    selected: dict[ExampleRule, None] = {}
    while rankings and len(selected) < _EXAMPLE_LIMIT:
        ranking = rankings.popleft()
        match = next((rule for rule in ranking if rule not in selected), None)
        if match is not None:
            selected[match] = None
            rankings.append(ranking)
    return list(selected)


def select_examples(
    items: list[str],
    category_ids: Collection[int],
    *,
    conn: sqlite3.Connection | None = None,
) -> list[ExampleRule]:
    """Return up to eight examples shared across the items sent to the classifier."""
    query_keys = list(filter(None, map(_comparison_key, dict.fromkeys(items))))
    if not query_keys or not category_ids:
        return []
    with connection() if conn is None else nullcontext(conn) as read_conn:
        rules = list_example_rules(read_conn)

    excluded_keys = set(query_keys)
    documents = []
    frequencies: Counter[str] = Counter()
    for rule in rules:
        if rule.category_id not in category_ids:
            continue
        key = _comparison_key(rule.item_name_normalized)
        if key and key not in excluded_keys:
            counts = _ngrams(key)
            frequencies.update(counts.keys())
            documents.append((rule, counts))

    idf = {
        gram: 1 + math.log((1 + len(documents)) / (1 + frequency))
        for gram, frequency in frequencies.items()
    }
    candidates = [(rule, _unit_vector(counts, idf)) for rule, counts in documents]
    rankings = deque(_rank(_unit_vector(_ngrams(key), idf), candidates) for key in query_keys)
    return _interleave(rankings)
