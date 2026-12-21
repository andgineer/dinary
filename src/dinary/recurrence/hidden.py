"""Products the user asked never to be suggested."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from dinary.recurrence.evidence import ProductGroup, relinked_key

_LINKED_EXPENSES = 12


@dataclass(frozen=True)
class HiddenProduct:
    """An empty label or source name marks a product known only by its category."""

    id: int
    label: str
    source_name: str
    source_category: str
    group_key: str
    expense_ids: tuple[int, ...] = ()


def relink_hidden(
    hidden: Iterable[HiddenProduct],
    groups: Sequence[ProductGroup],
) -> list[HiddenProduct]:
    """Follow each product to the group its expenses are in now."""
    by_key = {group.key: group for group in groups}
    linked = []
    for item in hidden:
        key = relinked_key(item.group_key, item.expense_ids, item.source_name, groups)
        group = by_key.get(key)
        recent = group.evidence[-_LINKED_EXPENSES:] if group else ()
        ids = tuple(entry.expense_id for entry in recent) or item.expense_ids
        linked.append(replace(item, group_key=key, expense_ids=ids))
    return linked
