from dataclasses import replace
from decimal import Decimal

import pytest

from dinary.recurrence.evidence import (
    DescriptionKey,
    Measure,
    ProductHint,
    RecurrenceType,
    current_group_key,
    group_evidence,
    group_key,
    measure_item,
)

from _recurrence_builders import spend


def test_types_come_only_from_labels():
    entries = [
        spend("2026-01-01", category="internet"),
        spend("2026-01-02", category="groceries", name="milk"),
        spend("2026-01-03", category="groceries", name="bread"),
    ]
    hints = {
        DescriptionKey("", "internet"): ProductHint("ignored", RecurrenceType.CALENDAR),
        DescriptionKey("milk", "groceries"): ProductHint("milk", RecurrenceType.SUPPLY),
    }
    types = {g.key: g.type for g in group_evidence(entries, hints)}
    assert types == {
        "category:internet": RecurrenceType.CALENDAR,
        "product:milk": RecurrenceType.SUPPLY,
        "name:groceries:bread": RecurrenceType.UNCERTAIN,
    }


def test_names_stay_distinct_within_a_category_and_unnamed_entries_share_it():
    groups = group_evidence(
        [
            spend("2026-01-01", category="groceries", name="apple juice"),
            spend("2026-01-02", category="groceries", name="apple vinegar"),
            spend("2026-01-03", category="mobile"),
            spend("2026-01-04", category="mobile"),
        ],
    )
    assert [(g.key, len(g.evidence)) for g in groups] == [
        ("category:mobile", 2),
        ("name:groceries:apple juice", 1),
        ("name:groceries:apple vinegar", 1),
    ]


def test_hints_merge_brands_and_carry_their_type():
    entries = [
        spend("2026-01-01", category="groceries", name="brand a milk"),
        spend("2026-01-02", category="delicacies", name="brand b milk"),
        spend("2026-01-03", category="delicacies", name="brand b milk"),
        spend("2026-01-04", category="groceries", name="cloud storage"),
    ]
    hints = {
        DescriptionKey("brand a milk", "groceries"): ProductHint("milk", RecurrenceType.SUPPLY),
        DescriptionKey("brand b milk", "delicacies"): ProductHint("milk", RecurrenceType.SUPPLY),
        DescriptionKey("cloud storage", "groceries"): ProductHint(None, RecurrenceType.CALENDAR),
    }
    milk, storage = sorted(group_evidence(entries, hints), key=lambda g: -len(g.evidence))
    assert (milk.key, milk.category, milk.type) == (
        "product:milk",
        "delicacies",
        RecurrenceType.SUPPLY,
    )
    assert storage.type is RecurrenceType.CALENDAR


def test_a_rule_key_follows_its_expenses():
    entry = spend("2026-01-01", category="software", name="video")
    other = spend("2026-01-02", category="software", name="audio")
    saved = group_key(DescriptionKey("video", "software"))
    assert current_group_key(saved, [entry.expense_id], group_evidence([entry, other])) == saved
    edited = group_evidence([replace(entry, category="subscriptions"), other])
    moved = "name:subscriptions:video"
    assert current_group_key(saved, [entry.expense_id], edited) == moved
    labelled = group_evidence(
        [entry, other],
        {DescriptionKey("video", "software"): ProductHint("video service")},
    )
    assert current_group_key(saved, [entry.expense_id], labelled) == "product:video service"
    assert current_group_key(saved, [entry.expense_id], group_evidence([other])) == saved
    assert current_group_key(saved, [], []) == saved


def test_refunds_are_not_purchase_evidence():
    assert group_evidence([spend("2026-01-01", -5), spend("2026-01-01", 0)]) == []


@pytest.mark.parametrize(
    ("name", "quantity", "expected"),
    [
        ("Milk 1,5L", "2", Measure(Decimal("3.0"), "l")),
        ("Cheese 250g/KOM/01", "2", Measure(Decimal("0.500"), "kg")),
        ("Apples/KG/01", "1.2", Measure(Decimal("1.2"), "kg")),
        ("Water 6x1.5L", "2", Measure(Decimal("18.0"), "l")),
        ("Pastry 75GX16", "1", Measure(Decimal("1.200"), "kg")),
        ("Вода 6 х 1,5 л", "1", Measure(Decimal("9.0"), "l")),
        ("Сыр 200г", "1", Measure(Decimal("0.200"), "kg")),
        ("Яблоки кг", "0.7", Measure(Decimal("0.7"), "kg")),
        ("Bread", "3", Measure(Decimal(3), "pc")),
        ("Bread", None, None),
        ("Bread", "0", None),
    ],
)
def test_measure_item(name, quantity, expected):
    assert measure_item(name, Decimal(quantity) if quantity else None) == expected
