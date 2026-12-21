"""Compute one recurrence refresh in a short-lived process.

The detectors are pure Python and would hold the interpreter lock of the web process for
seconds on the production CPU. This process only reads the database. It writes its result
as JSON to standard output, and the server publishes it.
"""

import argparse
import json
import logging
import os
import sys
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from dinary.db.recurrence_evidence import HISTORY_DAYS, Purchase, load_purchases_since
from dinary.db.recurrence_hidden import list_hidden
from dinary.db.recurrence_labels import load_hints
from dinary.db.recurrence_rules import list_rules
from dinary.db.storage import connect
from dinary.recurrence.evidence import (
    DescriptionKey,
    ProductGroup,
    ProductHint,
    group_evidence,
    relinked_key,
)
from dinary.recurrence.hidden import HiddenProduct, relink_hidden
from dinary.recurrence.matching import MonthlyTarget
from dinary.recurrence.overview import Overview, review_groups
from dinary.recurrence.rules import Rule, RuleKind, linked_expenses
from dinary.recurrence.screen import build_screen
from dinary.recurrence.supplies import interval_score, rank_supplies

logger = logging.getLogger(__name__)

_NICENESS = 10


@dataclass(frozen=True)
class Inputs:
    purchases: tuple[Purchase, ...]
    hints: Mapping[DescriptionKey, ProductHint]
    rules: tuple[Rule, ...]
    revisions: Mapping[int, int]
    hidden: tuple[HiddenProduct, ...] = ()


def load_inputs(path: str, timezone: ZoneInfo, today: date) -> Inputs:
    """Read one consistent snapshot and close the database before computing."""
    with closing(connect(path, read_only=True)) as con:
        con.execute("BEGIN")
        loaded = load_purchases_since(con, timezone, today - timedelta(days=HISTORY_DAYS))
        stored = list_rules(con)
        return Inputs(
            loaded.purchases,
            load_hints(con),
            tuple(item.rule for item in stored),
            {item.rule.id: item.revision for item in stored},
            tuple(list_hidden(con)),
        )


def wanted_labels(inputs: Inputs) -> dict[DescriptionKey, int]:
    """Count purchases of each product without a label. An unnamed one asks about its category."""
    keys = Counter(
        DescriptionKey(purchase.evidence.name, purchase.evidence.category)
        for purchase in inputs.purchases
    )
    return {key: count for key, count in keys.items() if key not in inputs.hints}


def _review(
    groups: Sequence[ProductGroup],
    rules: Sequence[Rule],
    hidden: Collection[str],
    today: date,
) -> Overview:
    payment_rules: dict[str, list[MonthlyTarget]] = defaultdict(list)
    not_ranked = set(hidden)
    for rule in rules:
        if rule.schedule.kind is RuleKind.CALENDAR:
            payment_rules[rule.group_key].append(rule.monthly_target())
        else:
            not_ranked.add(rule.group_key)
    return review_groups(groups, today, payment_rules, not_ranked)


def relink(rules: Iterable[Rule], groups: Sequence[ProductGroup]) -> list[Rule]:
    by_key = {group.key: group for group in groups}
    linked = []
    for rule in rules:
        moved = replace(
            rule,
            group_key=relinked_key(rule.group_key, rule.expense_ids, rule.source_name, groups),
        )
        group = by_key.get(moved.group_key)
        # Keep the old links while the product has no entries, in case they come back.
        ids = linked_expenses(moved, group.evidence) if group else rule.expense_ids
        linked.append(replace(moved, expense_ids=ids or rule.expense_ids))
    return linked


def compute(inputs: Inputs, today: date) -> dict:
    """Compute the screen. A rule that cannot be evaluated is left out, never the screen."""
    try:
        return _compute(inputs, today)
    except Exception:
        broken = [rule for rule in inputs.rules if not _evaluates(inputs, rule, today)]
        if not broken:
            raise
        logger.warning("recurrence rules %s are left out", [rule.id for rule in broken])
    usable = tuple(rule for rule in inputs.rules if rule not in broken)
    return _compute(replace(inputs, rules=usable), today)


def _evaluates(inputs: Inputs, rule: Rule, today: date) -> bool:
    try:
        _compute(replace(inputs, rules=(rule,)), today)
    except Exception:
        logger.exception("recurrence rule %s cannot be evaluated", rule.id)
        return False
    return True


def _compute(inputs: Inputs, today: date) -> dict:
    evidence = [purchase.evidence for purchase in inputs.purchases]
    groups = group_evidence(evidence, inputs.hints)
    rules = relink(inputs.rules, groups)
    hidden = relink_hidden(inputs.hidden, groups)
    hidden_keys = {item.group_key for item in hidden}
    overview = _review(groups, rules, hidden_keys, today)
    screen = build_screen(
        overview,
        rank_supplies(overview.supplies, interval_score, today),
        groups,
        rules,
        hidden_keys,
        today,
    )
    for rule_id, rule_state in screen["rule_states"].items():
        rule_state["revision"] = inputs.revisions[int(rule_id)]
    return {
        "screen": screen,
        "links": [
            [rule.id, rule.group_key, rule.expense_ids]
            for before, rule in zip(inputs.rules, rules, strict=True)
            if before != rule
        ],
        "hidden_links": [
            [item.id, item.group_key, item.expense_ids]
            for before, item in zip(inputs.hidden, hidden, strict=True)
            if before != item
        ],
        "wanted_labels": [
            [key.name, key.category, count] for key, count in wanted_labels(inputs).items()
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--timezone", required=True, type=ZoneInfo)
    parser.add_argument("--today", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    # API requests come first on the single production CPU.
    if sys.platform != "win32":
        os.nice(_NICENESS)
    inputs = load_inputs(args.database, args.timezone, args.today)
    json.dump(compute(inputs, args.today), sys.stdout)


if __name__ == "__main__":
    main()
