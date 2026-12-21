"""Route product groups to the payment and supply detectors."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from dinary.recurrence import payments, supplies
from dinary.recurrence.evidence import ProductGroup, RecurrenceType
from dinary.recurrence.matching import MonthlyTarget
from dinary.recurrence.payments import PaymentReview, PaymentSettings, Tier, review_payments
from dinary.recurrence.supplies import SupplyHistory, combine_days


@dataclass(frozen=True)
class GroupReview:
    group: ProductGroup
    payments: PaymentReview


@dataclass(frozen=True)
class Overview:
    payments: tuple[GroupReview, ...]
    supplies: tuple[SupplyHistory, ...]


def _best_tier(review: PaymentReview) -> Tier:
    return max((pattern.tier for pattern in review.patterns), default=Tier.PREFILL)


def _may_be_supply(group: ProductGroup, review: PaymentReview) -> bool:
    if not group.name:
        # A category alone names nothing to buy.
        return False
    best = _best_tier(review)
    if group.type is RecurrenceType.SUPPLY:
        return best < Tier.MAIN
    # Purchases that contradict or never settled the type still deserve the other detector.
    unsettled = group.type in (RecurrenceType.UNCERTAIN, RecurrenceType.CALENDAR)
    return unsettled and best < Tier.DISCOVER


def review_groups(
    groups: Iterable[ProductGroup],
    today: date,
    payment_rules: Mapping[str, Sequence[MonthlyTarget]] | None = None,
    supply_rule_groups: Collection[str] = (),
    settings: PaymentSettings = payments.DEFAULT_SETTINGS,
) -> Overview:
    """Review payments in every group and select the histories left for supply ranking.

    Both rule arguments refer to group keys. A group with any rule, paused or active, gets no
    automatic supply suggestion. A rule whose group has no evidence is still reviewed.
    """
    rules = payment_rules or {}
    groups = list(groups)
    present = {group.key for group in groups}
    groups += [
        ProductGroup(key, "", "", RecurrenceType.CALENDAR, ())
        for key, group_rules in rules.items()
        if group_rules and key not in present
    ]
    oldest = today - timedelta(days=supplies.DEFAULT_SETTINGS.history_days)
    reviews, histories = [], []
    for group in groups:
        group_rules = rules.get(group.key, ())
        review = review_payments(group.evidence, today, group.type, group_rules, settings)
        if review.expectations or _best_tier(review) >= Tier.DISCOVER:
            reviews.append(GroupReview(group, review))
        ruled = bool(group_rules) or group.key in supply_rule_groups
        if not ruled and _may_be_supply(group, review):
            entries = [entry for entry in group.evidence if oldest <= entry.day <= today]
            if entries:
                histories.append(combine_days(group.key, entries))
    return Overview(tuple(reviews), tuple(histories))
