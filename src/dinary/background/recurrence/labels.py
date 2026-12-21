"""Ask the free model pool which product a receipt item is, in small background batches."""

import asyncio
import json
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from llmbroker import AsyncBroker, LLMRequestError

from dinary.background.classification.examples import comparison_key
from dinary.background.recurrence.signal import request_refresh
from dinary.config import settings
from dinary.db import storage
from dinary.db.receipts import count_pending_classification_jobs
from dinary.db.recurrence_labels import (
    KnownGroup,
    WantedLabel,
    known_groups,
    next_wanted,
    save_answers,
)
from dinary.recurrence.evidence import DescriptionKey, ProductHint, RecurrenceType

logger = logging.getLogger(__name__)

LABEL_OPERATION = "recurrence_labels"
BATCH_SIZE = 15
_OFFERED_GROUPS = 40
_LONGEST_GROUP = 60
_BROKER_WAIT_SEC = 20.0
_PAUSE_SEC = 20.0
_IDLE_SEC = 300.0
_OUTAGE_DELAYS_SEC = (60.0, 300.0, 1800.0, 7200.0)
# An item that keeps getting no valid answer is asked about less and less often.
_ITEM_RETRY_DELAYS = (
    timedelta(minutes=30),
    timedelta(hours=6),
    timedelta(days=2),
    timedelta(days=30),
)

_SYSTEM_PROMPT = (
    "You group purchases for a personal expense tracker in Serbia. Each item is a shop"
    " receipt line or a short note the user typed for a manual expense.\n"
    "For each item give a reusable product group and a purchase type.\n"
    "The group names what the product is for, so that brands, spellings and pack sizes of the"
    " same thing share one group. Keep products that do not replace each other apart."
    " Use one to three words in the language of the category name, in the singular.\n"
    "A service, subscription, bill or account is named after the service itself: a company"
    " and its product for the same service share one group, two different services never do,"
    " even in the same category.\n"
    "Reuse a group from the list of existing groups when it fits.\n"
    "An item that is null stands for expenses recorded with no description, known only by"
    " their category. Give it the type of such an expense and the group null. Answer"
    " calendar_payment when expenses of the category are bills or services paid on a"
    " schedule, other when they never are, and uncertain when the category can hold both.\n"
    "Types:\n"
    "calendar_payment: a service, subscription, bill or phone or internet top-up paid on a"
    " schedule\n"
    "supply: something used up and bought again\n"
    "other: an occasional or one-time purchase\n"
    "uncertain: the name is not enough to tell\n"
    "Reply with a JSON array only, with exactly one element for each item:"
    ' {"id": <item id>, "group": "<product group>", "type": "<type>"}'
)


# Phone numbers, accounts and card numbers on top-up or payment lines.
_LONG_NUMBER = re.compile(r"\d(?:[\s./-]?\d){5,}")
# Answers that name no product would join everything the model could not place.
_GENERIC_GROUPS = frozenset(
    {
        "unknown",
        "other",
        "others",
        "misc",
        "miscellaneous",
        "various",
        "n/a",
        "na",
        "none",
        "uncertain",
        "item",
        "product",
        "nepoznato",
        "ostalo",
        "razno",
        "drugo",
        "непознато",
        "остало",
        "разно",
        "друго",
        "неизвестно",
        "прочее",
        "другое",
        "разное",
        "товар",
    },
)


@dataclass(frozen=True)
class Batch:
    items: tuple[WantedLabel, ...]
    groups: tuple[str, ...]


def relevant_groups(items: Sequence[WantedLabel], known: Sequence[KnownGroup]) -> tuple[str, ...]:
    """Offer groups that share a word with an item first, then those of the same categories."""
    words = {word for item in items for word in comparison_key(item.key.name).split()}
    categories = {item.key.category for item in items}
    scopes = {item.scope for item in items}
    known = [group for group in known if group.scope in scopes]
    similar = [g.name for g in known if words & set(comparison_key(g.name).split())]
    nearby = [g.name for g in known if g.category in categories]
    return tuple(dict.fromkeys([*similar, *nearby]))[:_OFFERED_GROUPS]


def label_messages(batch: Batch) -> list[dict[str, str]]:
    lines = "\n".join(
        json.dumps(
            {
                "id": number,
                "item": _LONG_NUMBER.sub("#", item.key.name) if item.key.name else None,
                "category": item.category_name,
            },
            ensure_ascii=False,
        )
        for number, item in enumerate(batch.items, 1)
    )
    groups = json.dumps(batch.groups, ensure_ascii=False)
    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": f"Existing groups: {groups}\n\nItems:\n{lines}"},
    ]


def _is_printable(name: str) -> bool:
    try:
        name.encode()
    except UnicodeEncodeError:
        return False
    return not any(unicodedata.category(char).startswith("C") for char in name)


def _valid_hint(answer: dict, item: WantedLabel) -> ProductHint | None:
    group, kind, scope = answer.get("group"), answer.get("type"), item.scope
    if not isinstance(kind, str) or kind not in RecurrenceType:
        return None
    if not item.key.name:
        return ProductHint(None, RecurrenceType(kind), scope)
    if not isinstance(group, str):
        return None
    name = " ".join(group.split()).lower()
    if not name or len(name) > _LONGEST_GROUP or not _is_printable(name):
        return None
    if name.strip(" .-_?!") in _GENERIC_GROUPS:
        return None
    return ProductHint(name, RecurrenceType(kind), scope)


def parse_answers(text: str, items: Sequence[WantedLabel]) -> dict[DescriptionKey, ProductHint]:
    """Keep each item that got exactly one answer, if that answer is valid."""
    try:
        # Some models wrap the array in a Markdown fence.
        parsed = json.loads(text[text.find("[") : text.rfind("]") + 1])
    except (ValueError, RecursionError):
        return {}
    if not isinstance(parsed, list):
        return {}
    numbered = [a for a in parsed if isinstance(a, dict) and type(a.get("id")) is int]
    counts = Counter(answer["id"] for answer in numbered)
    by_number = {answer["id"]: answer for answer in numbered}
    return {
        item.key: hint
        for number, item in enumerate(items, 1)
        if counts[number] == 1 and (hint := _valid_hint(by_number[number], item))
    }


def _without_uncertain_merges(
    answers: dict[DescriptionKey, ProductHint],
    known: Sequence[KnownGroup],
) -> dict[DescriptionKey, ProductHint]:
    """Keep an uncertain item in its own group rather than join it to others."""
    taken: Counter[tuple[str, str | None]] = Counter((g.scope, g.name) for g in known)
    taken.update((hint.scope, hint.group) for hint in answers.values())
    return {
        key: ProductHint(None, hint.type, hint.scope)
        if hint.type is RecurrenceType.UNCERTAIN and taken[hint.scope, hint.group] > 1
        else hint
        for key, hint in answers.items()
    }


def load_batch() -> Batch | None:
    """Return the next batch, or None while a receipt waits or nothing needs a label."""
    with storage.connection() as con:
        if count_pending_classification_jobs(con):
            return None
        items = next_wanted(con, datetime.now(UTC), BATCH_SIZE)
        return Batch(tuple(items), relevant_groups(items, known_groups(con))) if items else None


def store_answers(batch: Batch, answers: dict[DescriptionKey, ProductHint]) -> None:
    now = datetime.now(UTC)
    unanswered = [
        (item.key, now + _ITEM_RETRY_DELAYS[min(item.attempts, len(_ITEM_RETRY_DELAYS) - 1)])
        for item in batch.items
        if item.key not in answers
    ]
    with storage.connection() as con, storage.transaction(con):
        answers = _without_uncertain_merges(answers, known_groups(con))
        save_answers(con, answers, unanswered, now)


async def label_batch(broker: AsyncBroker, batch: Batch) -> int:
    """Return how many items got an answer. Raises when no provider replied."""
    reply = await broker.chat(
        label_messages(batch),
        operation=LABEL_OPERATION,
        wait=_BROKER_WAIT_SEC,
    )
    try:
        answers = parse_answers(reply.text or "", batch.items)
        await asyncio.to_thread(store_answers, batch, answers)
    except Exception:
        # A reply that cannot be stored still counts against its items, or it would block them.
        logger.exception("recurrence labels: unusable reply")
        await asyncio.to_thread(store_answers, batch, {})
        return 0
    return len(answers)


async def recurrence_labels_task(broker: AsyncBroker) -> None:
    """Work through unlabelled items while no receipt is being classified."""
    if not settings.recurrence_labels_enabled:
        return
    failures = learned = 0
    batch: Batch | None = None
    delay = _PAUSE_SEC
    while True:
        await asyncio.sleep(delay)
        try:
            batch = await asyncio.to_thread(load_batch)
            if batch is not None:
                answered = await label_batch(broker, batch)
                learned += answered
                failures = 0 if answered else failures + 1
        except LLMRequestError as exc:
            failures += 1
            logger.warning("no provider for recurrence labels: %s", exc)
        except Exception:
            failures += 1
            logger.exception("recurrence labels failed")
        if learned and (batch is None or failures):
            # The whole run of batches shares one refresh.
            learned = 0
            request_refresh()
        if failures:
            delay = _OUTAGE_DELAYS_SEC[min(failures, len(_OUTAGE_DELAYS_SEC)) - 1]
        else:
            delay = _IDLE_SEC if batch is None else _PAUSE_SEC
