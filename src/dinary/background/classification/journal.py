"""Comparison of stored receipt items with the printed receipt total."""

import dataclasses
from decimal import Decimal


@dataclasses.dataclass(frozen=True, slots=True)
class JournalReconciliation:
    """Amount of the correction expense, and whether it replaces every stored item."""

    amount_original: Decimal | None = None
    discard_items: bool = False


def reconcile_journal(
    receipt_total: float | Decimal,
    items_total: float | Decimal,
) -> JournalReconciliation:
    expected, stored = (
        Decimal(str(amount)).quantize(Decimal("0.01")) for amount in (receipt_total, items_total)
    )
    if stored < expected:
        return JournalReconciliation(expected - stored)
    if stored > expected:
        return JournalReconciliation(expected, discard_items=True)
    return JournalReconciliation()
