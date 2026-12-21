"""Purchase evidence, product grouping and recurrence types shared by both detectors."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from dinary.background.classification.item_normalizer import normalize_item_name


class RecurrenceType(StrEnum):
    CALENDAR = "calendar_payment"
    SUPPLY = "supply"
    OTHER = "other"
    UNCERTAIN = "uncertain"


# Count before or after the size, with a Latin or Cyrillic x: "6x1.5L", "65g x 10".
_PACK_SIZE = re.compile(
    r"(?:(\d+)\s*[xх×*]\s*)?(\d+(?:[.,]\d+)?)\s*(kg|gr|g|ml|cl|dl|l|кг|гр|г|мл|л)"
    r"(?:\s*[xх×*]\s*(\d+)|(?!\w))",
    re.IGNORECASE,
)
_SOLD_BY_WEIGHT = re.compile(r"/\s*(?:kg|кг)\b|\b(?:kg|кг)\s*$|\[kgr\]", re.IGNORECASE)
_BASE_UNITS = {
    "kg": (Decimal(1), "kg"),
    "g": (Decimal("0.001"), "kg"),
    "gr": (Decimal("0.001"), "kg"),
    "кг": (Decimal(1), "kg"),
    "г": (Decimal("0.001"), "kg"),
    "гр": (Decimal("0.001"), "kg"),
    "l": (Decimal(1), "l"),
    "dl": (Decimal("0.1"), "l"),
    "cl": (Decimal("0.01"), "l"),
    "ml": (Decimal("0.001"), "l"),
    "л": (Decimal(1), "l"),
    "мл": (Decimal("0.001"), "l"),
}


@dataclass(frozen=True)
class Measure:
    value: Decimal
    unit: str


@dataclass(frozen=True)
class Evidence:
    """One positive expense. An empty name marks an entry known only by its category."""

    expense_id: int
    day: date
    amount: Decimal
    currency: str
    category: str
    name: str = ""
    measure: Measure | None = None


@dataclass(frozen=True)
class DescriptionKey:
    name: str
    category: str


@dataclass(frozen=True)
class ProductHint:
    """An externally supplied answer. Either part may be missing.

    A group joins items only within one scope, so that one wrong answer cannot merge
    unrelated products from distant categories.
    """

    group: str | None = None
    type: RecurrenceType | None = None
    scope: str = ""


@dataclass(frozen=True)
class ProductGroup:
    key: str
    name: str
    category: str
    type: RecurrenceType
    evidence: tuple[Evidence, ...]


def measure_item(raw_name: str, quantity: Decimal | None) -> Measure | None:
    """Convert a receipt quantity to kilograms, litres or pieces."""
    if quantity is None or quantity <= 0:
        return None
    sizes = _PACK_SIZE.findall(raw_name)
    if len(sizes) == 1:
        before, size, unit, after = sizes[0]
        factor, base = _BASE_UNITS[unit.lower()]
        pieces = quantity * int(before or 1) * int(after or 1)
        return Measure(pieces * Decimal(size.replace(",", ".")) * factor, base)
    if not sizes and _SOLD_BY_WEIGHT.search(raw_name):
        return Measure(quantity, "kg")
    return Measure(quantity, "pc")


def normalize_description(raw_name: str | None) -> str:
    return normalize_item_name(raw_name or "")


def _most_common(values: Iterable[str]) -> str:
    """Prefer the latest value on a tie, given values in date order."""
    ordered = list(values)
    counts = Counter(ordered)
    return max(reversed(ordered), key=counts.__getitem__)


def group_key(description: DescriptionKey, hint: ProductHint | None = None) -> str:
    if description.name and hint and hint.group:
        return f"product:{hint.scope}:{hint.group}" if hint.scope else f"product:{hint.group}"
    if description.name:
        return f"name:{description.category}:{description.name}"
    return f"category:{description.category}"


def _group_type(
    evidence: tuple[Evidence, ...],
    hints: Mapping[DescriptionKey, ProductHint],
) -> RecurrenceType:
    """Take the most common labelled type. An unnamed entry is labelled by its category."""
    hinted = [
        hint.type
        for entry in evidence
        if (hint := hints.get(DescriptionKey(entry.name, entry.category))) and hint.type
    ]
    if hinted:
        return RecurrenceType(_most_common(hinted))
    return RecurrenceType.UNCERTAIN


def group_evidence(
    evidence: Iterable[Evidence],
    hints: Mapping[DescriptionKey, ProductHint] | None = None,
) -> list[ProductGroup]:
    """Group by supplied product, otherwise by name within a category, otherwise by category."""
    hints = hints or {}
    grouped: dict[str, list[Evidence]] = defaultdict(list)
    names: dict[str, str] = {}
    for entry in sorted(evidence, key=lambda e: (e.day, e.expense_id)):
        if entry.amount <= 0:
            continue
        description = DescriptionKey(entry.name, entry.category)
        hint = hints.get(description, ProductHint())
        key = group_key(description, hint)
        grouped[key].append(entry)
        names[key] = hint.group or entry.name
    groups = []
    for key, entries in sorted(grouped.items()):
        category = _most_common(entry.category for entry in entries)
        members = tuple(entries)
        kind = _group_type(members, hints)
        groups.append(ProductGroup(key, names[key], category, kind, members))
    return groups


def current_group_key(
    saved_key: str,
    expense_ids: Iterable[int],
    groups: Iterable[ProductGroup],
) -> str:
    """Find where a rule's own expenses are now, after a new label or an edited category.

    The saved key stands when none of those expenses exist any more.
    """
    wanted = set(expense_ids)
    found = {
        group.key: sum(entry.expense_id in wanted for entry in group.evidence) for group in groups
    }
    best = max(found, key=lambda key: (found[key], key == saved_key), default=saved_key)
    return best if found.get(best) else saved_key


def relinked_key(
    saved_key: str,
    expense_ids: Iterable[int],
    source_name: str,
    groups: Sequence[ProductGroup],
) -> str:
    """Follow saved expenses to their group, or their product name once they are all gone."""
    key = current_group_key(saved_key, expense_ids, groups)
    if not source_name or any(group.key == key for group in groups):
        return key
    named = Counter(
        group.key for group in groups for entry in group.evidence if entry.name == source_name
    )
    return named.most_common(1)[0][0] if named else key
