"""Arrange reviewed payments, supplies and user rules into the prepared mobile screen."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from dinary.recurrence.evidence import Evidence, ProductGroup
from dinary.recurrence.matching import MatchRange, day_in_month, month_index
from dinary.recurrence.overview import GroupReview, Overview
from dinary.recurrence.payments import (
    Coverage,
    Expectation,
    MonthComparison,
    PaymentPattern,
    PeriodTotal,
    Tier,
    discrepancy,
    period_total,
    previous_cutoff,
)
from dinary.recurrence.rules import Rule, RuleKind, group_key_is_category, matching_expenses
from dinary.recurrence.supplies import Purchase, SupplyRanking, combine_days, next_due

_NEXT_SHOPPING_SLOTS = 3
_ALSO_CONSIDER_SLOTS = 2


class Status(StrEnum):
    """What a payment, a rule or a whole row needs now, most urgent first."""

    MISSING = "missing"
    DUE = "due"
    REVIEW = "review"
    EXPECTED = "expected"
    RECORDED = "recorded"
    SETTLED = "settled"
    PAUSED = "paused"


_URGENCY = {status: position for position, status in enumerate(Status)}
_NEEDS_ATTENTION = (Status.MISSING, Status.DUE, Status.REVIEW)


@dataclass(frozen=True)
class _Payments:
    """What remains of one group's review after paused rules and interval rules are applied."""

    group: ProductGroup
    category: str
    comparison: MonthComparison
    expectations: tuple[Expectation, ...]
    patterns: Mapping[str, PaymentPattern]


def _money(totals: Iterable[tuple[str, Decimal]]) -> list[dict]:
    return [{"amount": float(amount), "currency": currency} for currency, amount in sorted(totals)]


def _entry(entry: Evidence) -> dict:
    return {
        "expense_id": entry.expense_id,
        "date": entry.day.isoformat(),
        "label": entry.name or None,
        "amount": float(entry.amount),
        "currency": entry.currency,
    }


def _last(purchase: Purchase) -> dict:
    return {"date": purchase.day.isoformat(), "totals": _money(purchase.totals)}


def _last_entry(entry: Evidence | None) -> dict | None:
    if entry is None:
        return None
    return {"date": entry.day.isoformat(), "totals": _money([(entry.currency, entry.amount)])}


def _period(period: PeriodTotal) -> dict:
    return {"count": period.count, "totals": _money(period.totals.items())}


def _accept_late(expectations: Iterable[Expectation]) -> list[Expectation]:
    """Let an unclaimed entry that fits a user rule satisfy it outside the learned date range."""
    settled, used = [], set()
    for expectation in expectations:
        late = next(
            (
                entry
                for entry in expectation.candidates
                if expectation.target.explicit
                and expectation.target.match.accepts(entry)
                and entry.expense_id not in used
            ),
            None,
        )
        if late and expectation.coverage is Coverage.AMBIGUOUS:
            used.add(late.expense_id)
            expectation = replace(  # noqa: PLW2901
                expectation,
                coverage=Coverage.RECORDED,
                entry=late,
                candidates=(),
            )
        settled.append(expectation)
    return settled


def _replaces(rule: Rule, pattern: PaymentPattern, group_key: str) -> bool:
    """Tell whether an interval rule is the user's version of a learned monthly payment.

    Expenses known only by their category share nothing but the category, so a rule made
    from one of them never stands for the others.
    """
    if rule.schedule.kind is not RuleKind.INTERVAL or group_key_is_category(group_key):
        return False
    if any(match.entry.expense_id == rule.source_expense_id for match in pattern.matches):
        return True
    return rule.match != MatchRange() and rule.match.overlaps(pattern.target.match)


def _status(expectation: Expectation, today: date) -> Status:
    if expectation.coverage is Coverage.MISSING:
        return Status.DUE if today <= expectation.expected else Status.MISSING
    return {
        Coverage.RECORDED: Status.RECORDED,
        Coverage.EXPECTED: Status.EXPECTED,
        Coverage.AMBIGUOUS: Status.REVIEW,
        Coverage.PAUSED: Status.PAUSED,
        Coverage.SETTLED: Status.SETTLED,
    }[expectation.coverage]


class _Screen:
    def __init__(
        self,
        overview: Overview,
        ranking: SupplyRanking,
        groups: Iterable[ProductGroup],
        rules: Sequence[Rule],
        today: date,
    ) -> None:
        self.today = today
        self.ranking = ranking
        self.rules = rules
        self.by_key = {rule.key: rule for rule in rules}
        self.groups = {group.key: group for group in groups}
        self.expectations = {
            review.group.key: _accept_late(review.payments.expectations)
            for review in overview.payments
        }
        self.payments = [self._remaining(review) for review in overview.payments]
        self.paid = {review.group.key: self._scheduled(review) for review in overview.payments}

    def _scheduled(self, review: GroupReview) -> set[int]:
        """Return the expenses that belong to monthly payments of the group."""
        known = self._known(review.group.key)
        paid = {m.entry.expense_id for p in review.payments.patterns for m in p.matches}
        for rule in self.rules:
            if rule.group_key == review.group.key and rule.schedule.kind is RuleKind.CALENDAR:
                paid.update(entry.expense_id for entry in matching_expenses(rule, known))
        return paid

    def _remaining(self, review: GroupReview) -> _Payments:
        key = review.group.key
        ruled = [rule for rule in self.rules if rule.group_key == key]
        patterns = {
            pattern.target.key: pattern
            for pattern in review.payments.patterns
            if not any(_replaces(rule, pattern, key) for rule in ruled)
        }
        expectations = tuple(
            expectation
            for expectation in self.expectations[review.group.key]
            if not expectation.target.paused
            and (expectation.target.explicit or expectation.target.key in patterns)
        )
        category = review.group.category or next(
            rule.source_category for rule in self.rules if rule.group_key == review.group.key
        )
        return _Payments(
            review.group,
            category,
            review.payments.comparison,
            expectations,
            patterns,
        )

    def _known(self, group_key: str) -> list[Evidence]:
        group = self.groups.get(group_key)
        return [entry for entry in group.evidence if entry.day <= self.today] if group else []

    def _purchases(self, rule: Rule) -> list[Evidence]:
        """Return what an interval rule counts as a purchase.

        In a group known only by its category, the monthly bills of that category are not
        the thing the rule waits for, so they do not reset it.
        """
        known = self._known(rule.group_key)
        if not group_key_is_category(rule.group_key):
            return known
        paid = self.paid.get(rule.group_key, set()) - {rule.source_expense_id}
        return [entry for entry in known if entry.expense_id not in paid]

    def _last_match(self, rule: Rule) -> Evidence | None:
        matched = matching_expenses(rule, self._known(rule.group_key))
        return matched[-1] if matched else None

    def _expectation(self, expectation: Expectation, payments: _Payments) -> dict:
        target = expectation.target
        rule = self.by_key.get(target.key)
        if rule:
            last, suggestion = expectation.entry or self._last_match(rule), None
        else:
            last = payments.patterns[target.key].last
            suggestion = f"{RuleKind.CALENDAR}-{last.expense_id}"
        return {
            "suggestion_id": suggestion,
            "rule_id": rule.id if rule else None,
            "label": rule.label if rule else payments.group.name or None,
            "status": _status(expectation, self.today),
            "due_date": expectation.expected.isoformat(),
            "amount": float(target.amount) if target.amount else None,
            "currency": target.match.currency,
            "last": _last_entry(last),
            "entry": _entry(expectation.entry) if expectation.entry else None,
            "candidates": [_entry(entry) for entry in expectation.candidates],
        }

    def _row(self, category: str, members: list[_Payments]) -> dict:
        expected = [
            (expectation, payments) for payments in members for expectation in payments.expectations
        ]
        comparison = MonthComparison(
            *(
                period_total(
                    entry
                    for payments in members
                    for entry in getattr(payments.comparison, period).entries
                )
                for period in ("current", "previous_to_date", "previous_full")
            ),
        )
        current = sorted(comparison.current.entries, key=lambda e: (e.day, e.expense_id))
        known = [entry for payments in members for entry in self._known(payments.group.key)]
        last = max(known, key=lambda e: (e.day, e.expense_id), default=None)
        cutoff = previous_cutoff(self.today)
        shown = [self._expectation(*pair) for pair in expected]
        shown.sort(key=lambda item: (_URGENCY[item["status"]], item["due_date"]))
        return {
            "id": category,
            "title": shown[0]["label"] if len(shown) == 1 else None,
            "category": category,
            "status": shown[0]["status"],
            "discrepancy": discrepancy((e for e, _ in expected), comparison),
            "last": _last_entry(last),
            "current": _period(comparison.current),
            "previous_to_date": {
                "through": cutoff.isoformat(),
                **_period(comparison.previous_to_date),
            },
            "previous_full": {
                "month": cutoff.strftime("%Y-%m"),
                **_period(comparison.previous_full),
            },
            "entries": [_entry(entry) for entry in reversed(current)],
            "expectations": shown,
        }

    def payment_rows(self) -> tuple[list[dict], list[dict]]:
        """Return visible payments and those with nothing recorded that need a look."""
        by_category = defaultdict(list)
        for payments in self.payments:
            if payments.expectations:
                by_category[payments.category].append(payments)
        rows = [self._row(category, members) for category, members in by_category.items()]
        rows.sort(key=lambda row: (_URGENCY[row["status"]], row["id"]))
        worth_checking = [
            row for row in rows if row["status"] in _NEEDS_ATTENTION and not row["current"]["count"]
        ]
        return [row for row in rows if row not in worth_checking], worth_checking

    def _supply(self, group_key: str, purchase: Purchase) -> dict:
        group = self.groups[group_key]
        return {
            "suggestion_id": f"{RuleKind.INTERVAL}-{purchase.expense_ids[-1]}",
            "rule_id": None,
            "kind": "supply",
            "label": group.name or None,
            "category": group.category,
            "last": _last(purchase),
            "due_date": None,
        }

    def _interval_due(self, rule: Rule) -> date | None:
        return next_due(rule.interval_target(), self._purchases(rule), self.today)

    def _last_purchase(self, rule: Rule) -> Purchase | None:
        matched = matching_expenses(rule, self._purchases(rule))
        return combine_days(rule.group_key, matched).last if matched else None

    def _is_active(self, rule: Rule, due: date) -> bool:
        return self.today >= due + timedelta(days=rule.remind_offset_days)

    def due_supplies(self) -> list[dict]:
        items = []
        for rule in self.rules:
            if rule.schedule.kind is not RuleKind.INTERVAL:
                continue
            due = self._interval_due(rule)
            if due is None or not self._is_active(rule, due):
                continue
            last = self._last_purchase(rule)
            group = self.groups.get(rule.group_key)
            items.append(
                {
                    "suggestion_id": None,
                    "rule_id": rule.id,
                    "kind": "supply",
                    "label": rule.label,
                    "category": group.category if group else rule.source_category,
                    "last": _last(last) if last else None,
                    "due_date": due.isoformat(),
                },
            )
        return sorted(items, key=lambda item: item["due_date"])

    def shopping(self) -> tuple[list[dict], list[dict], list[dict]]:
        """Fill the shopping slots, user reminders first, and pass the rest to discovery."""
        due = self.due_supplies()
        primary = [self._supply(s.history.key, s.history.last) for s in self.ranking.primary]
        secondary = [self._supply(s.history.key, s.history.last) for s in self.ranking.secondary]
        gaps = [
            (gap.prominent, self._supply(gap.history.key, gap.history.last))
            for gap in self.ranking.unusual_gaps
        ]
        free = max(0, _NEXT_SHOPPING_SLOTS - len(due))
        prominent = [item for is_prominent, item in gaps if is_prominent]
        waiting = [*primary[free:], *secondary]
        # One slot goes to an unusual gap, which would otherwise never surface beside staples.
        waiting = [*waiting[:1], *prominent[:1], *waiting[1:], *prominent[1:]]
        faded = [item for is_prominent, item in gaps if not is_prominent]
        seen = {gap.history.key for gap in self.ranking.unusual_gaps}
        slower = [
            self._supply(slow.history.key, slow.history.last)
            for slow in self.ranking.slower
            if slow.history.key not in seen
        ]
        return (
            [*due, *primary[:free]],
            waiting[:_ALSO_CONSIDER_SLOTS],
            [*waiting[_ALSO_CONSIDER_SLOTS:], *faded, *slower],
        )

    def weaker_payments(self, shown_supplies: set[str]) -> list[dict]:
        return [
            {
                "suggestion_id": f"{RuleKind.CALENDAR}-{pattern.last.expense_id}",
                "rule_id": None,
                "kind": "payment",
                "label": payments.group.name or None,
                "category": payments.category,
                "last": _last_entry(pattern.last),
                "due_date": None,
            }
            for payments in self.payments
            if payments.group.key not in shown_supplies
            for pattern in payments.patterns.values()
            if pattern.tier is Tier.DISCOVER
        ]

    def _suggested_supplies(self) -> set[str]:
        ranked = (*self.ranking.primary, *self.ranking.secondary)
        others = (*self.ranking.unusual_gaps, *self.ranking.slower)
        return {item.history.key for item in (*ranked, *others)}

    def _calendar_state(self, rule: Rule) -> dict:
        expectation = next(e for e in self.expectations[rule.group_key] if e.target.key == rule.key)
        status = Status.PAUSED if rule.paused else _status(expectation, self.today)
        due = expectation.expected
        if expectation.coverage in (Coverage.RECORDED, Coverage.SETTLED):
            due = day_in_month(month_index(due) + rule.schedule.every_months, rule.schedule.day)
        last = expectation.entry or self._last_match(rule)
        return {"status": status, "next_date": due.isoformat(), "last": _last_entry(last)}

    def _interval_state(self, rule: Rule) -> dict:
        due = self._interval_due(rule)
        last = self._last_purchase(rule)
        if due is None:
            status = Status.PAUSED
        else:
            status = Status.DUE if self._is_active(rule, due) else Status.EXPECTED
        return {
            "status": status,
            "next_date": due.isoformat() if due else None,
            "last": _last(last) if last else None,
        }

    def rule_states(self) -> dict[str, dict]:
        return {
            str(rule.id): self._calendar_state(rule)
            if rule.schedule.kind is RuleKind.CALENDAR
            else self._interval_state(rule)
            for rule in self.rules
        }

    def build(self) -> dict:
        payments, worth_checking = self.payment_rows()
        next_shopping, also_consider, other_supplies = self.shopping()
        return {
            "payments": payments,
            "worth_checking": worth_checking,
            "next_shopping": next_shopping,
            "also_consider": also_consider,
            "discover_more": [
                *self.weaker_payments(self._suggested_supplies()),
                *other_supplies,
            ],
            "rule_states": self.rule_states(),
        }


def build_screen(
    overview: Overview,
    ranking: SupplyRanking,
    groups: Iterable[ProductGroup],
    rules: Sequence[Rule],
    today: date,
) -> dict:
    """Return the screen as plain JSON values, showing each suggestion once."""
    return _Screen(overview, ranking, groups, rules, today).build()
