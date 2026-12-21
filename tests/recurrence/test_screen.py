from datetime import date
from decimal import Decimal

import pytest
from _recurrence_builders import every, spend

from dinary.background.recurrence.compute import Inputs, compute
from dinary.db.recurrence_evidence import Purchase
from dinary.recurrence.evidence import DescriptionKey, ProductHint, RecurrenceType
from dinary.recurrence.hidden import HiddenProduct
from dinary.recurrence.matching import MatchRange, month_index
from dinary.recurrence.rules import Rule, RuleKind, Schedule

TODAY = date(2026, 12, 15)


def monthly(day, months, amount=100, **fields):
    return [spend(f"2026-{month:02}-{day:02}", amount, **fields) for month in months]


def internet_rule(entries, **fields):
    defaults = {
        "id": 1,
        "label": "Fibre",
        "schedule": Schedule(RuleKind.CALENDAR, day=8),
        "start": date(2026, 8, 8),
        "group_key": "category:internet",
        "source_category": "internet",
        "match": MatchRange("RSD", Decimal(80), Decimal(120)),
        "amount": Decimal(100),
        "expense_ids": tuple(entry.expense_id for entry in entries[-1:]),
    }
    return Rule(**defaults | fields)


def interval_rule(entries, days=7, **fields):
    key = f"name:{entries[0].category}:{entries[0].name}" if entries else "name:groceries:salt"
    defaults = {
        "id": 2,
        "label": "Milk for coffee",
        "schedule": Schedule(RuleKind.INTERVAL, interval_days=days),
        "start": date(2026, 12, 1),
        "group_key": key,
        "source_category": "groceries",
        "expense_ids": tuple(entry.expense_id for entry in entries[-1:]),
    }
    return Rule(**defaults | fields)


def hide(entries, **fields):
    entry = entries[-1]
    kind = "name" if entry.name else "category"
    key = ":".join(filter(None, (kind, entry.category, entry.name)))
    defaults = {
        "id": 1,
        "label": entry.name,
        "source_name": entry.name,
        "source_category": entry.category,
        "group_key": key,
        "expense_ids": (entry.expense_id,),
    }
    return HiddenProduct(**defaults | fields)


def screen(*entries, rules=(), today=TODAY, hints=None, hidden=()):
    purchases = tuple(Purchase(entry, None) for entry in entries)
    inputs = Inputs(
        purchases, hints or {}, tuple(rules), {rule.id: 1 for rule in rules}, tuple(hidden)
    )
    return compute(inputs, today)["screen"]


def suggestions(result):
    sections = ("next_shopping", "also_consider", "discover_more")
    expectations = [
        item
        for section in ("payments", "worth_checking")
        for row in result[section]
        for item in row["expectations"]
    ]
    return [item for section in sections for item in result[section]] + expectations


def test_a_recorded_payment_stays_visible():
    result = screen(*monthly(8, range(8, 13), 3600))
    (row,) = result["payments"]
    assert (row["status"], row["discrepancy"], row["title"]) == ("recorded", "none", None)
    assert row["last"] == {
        "date": "2026-12-08",
        "totals": [{"amount": 3600.0, "currency": "RSD"}],
    }
    assert result["worth_checking"] == []


def test_a_group_compares_with_the_same_part_of_last_month():
    entries = [
        *monthly(2, range(7, 12), 1000, category="mobile"),
        *monthly(6, range(7, 13), 600, category="mobile"),
        *monthly(25, range(7, 12), 1500, category="mobile"),
    ]
    mobile = {DescriptionKey("", "mobile"): ProductHint(None, RecurrenceType.CALENDAR)}
    (row,) = screen(*entries, hints=mobile)["payments"]
    assert row["current"] == {"count": 1, "totals": [{"amount": 600.0, "currency": "RSD"}]}
    assert row["previous_to_date"]["through"] == "2026-11-15"
    assert row["previous_to_date"]["count"] == 2
    assert row["previous_full"]["month"] == "2026-11"
    assert row["previous_full"]["totals"] == [{"amount": 3100.0, "currency": "RSD"}]
    assert (row["status"], row["discrepancy"]) == ("missing", "worth_checking")
    assert [(e["due_date"], e["status"]) for e in row["expectations"]] == [
        ("2026-12-02", "missing"),
        ("2026-11-25", "recorded"),
        ("2026-12-06", "recorded"),
    ]
    assert len(row["entries"]) == 1


def test_a_payment_without_any_entry_is_worth_checking():
    result = screen(*monthly(5, range(7, 12), 5200, category="utilities"))
    assert result["payments"] == []
    (row,) = result["worth_checking"]
    assert (row["status"], row["current"]["count"]) == ("missing", 0)
    assert row["last"]["date"] == "2026-11-05"


def test_mixed_currencies_are_split():
    entries = monthly(3, range(7, 13), 10, currency="EUR", category="software")
    entries += monthly(9, range(7, 13), 900, category="software")
    (row,) = screen(*entries)["payments"]
    assert row["current"]["totals"] == [
        {"amount": 10.0, "currency": "EUR"},
        {"amount": 900.0, "currency": "RSD"},
    ]


def test_groups_of_one_category_share_a_row():
    entries = monthly(3, range(7, 13), name="alpha", category="software")
    entries += monthly(9, range(7, 13), name="beta", category="software")
    (row,) = screen(*entries)["payments"]
    assert [e["label"] for e in row["expectations"]] == ["alpha", "beta"]
    assert row["current"]["count"] == 2


def test_an_explicit_rule_replaces_the_suggestion():
    entries = monthly(8, range(8, 13))
    result = screen(*entries, rules=[internet_rule(entries)])
    assert suggestions(result) == []
    state = result["rule_states"]["1"]
    assert (state["status"], state["cycle_date"]) == ("recorded", "2026-12-08")
    assert (state["next_date"], state["last"]["date"]) == ("2027-01-08", "2026-12-08")


def test_a_learned_payment_beside_a_rule_does_not_count_the_payment_of_the_rule():
    ruled = monthly(8, range(8, 13))
    other = monthly(2, range(8, 13), 900)
    (row,) = screen(*ruled, *other, rules=[internet_rule(ruled)])["payments"]
    assert [e["amount"] for e in row["expectations"]] == [900.0]
    assert row["current"] == {"count": 1, "totals": [{"amount": 900.0, "currency": "RSD"}]}
    assert row["previous_full"]["count"] == 1
    assert row["last"]["date"] == "2026-12-02"
    assert [entry["date"] for entry in row["entries"]] == ["2026-12-02"]


def test_a_supply_bought_once_a_month_is_not_a_payment():
    flour = monthly(16, range(8, 13), 54, category="groceries", name="flour")
    supply = {DescriptionKey("flour", "groceries"): ProductHint("flour", RecurrenceType.SUPPLY)}
    result = screen(*flour, hints=supply, today=date(2026, 12, 21))
    assert result["payments"] == result["worth_checking"] == []
    assert all(item["kind"] == "supply" for item in result["discover_more"])


def test_a_hidden_product_is_never_suggested():
    bags = every("2026-08-20", [3] * 38)
    fibre = monthly(8, range(8, 13))
    weak = monthly(8, (6, 8, 10, 12), category="software", name="game")
    assert len(suggestions(screen(*bags, *fibre, *weak))) == 3
    hidden = [hide(bags), hide(fibre, id=2), hide(weak, id=3)]
    assert suggestions(screen(*bags, *fibre, *weak, hidden=hidden)) == []


def test_a_hidden_product_stays_hidden_under_a_new_group():
    bags = every("2026-08-20", [3] * 38)
    hints = {DescriptionKey("milk", "groceries"): ProductHint("dairy", RecurrenceType.SUPPLY)}
    assert suggestions(screen(*bags, hints=hints, hidden=[hide(bags)])) == []


def test_hiding_a_product_keeps_the_rules_of_the_user():
    entries = monthly(8, range(8, 13))
    result = screen(*entries, rules=[internet_rule(entries)], hidden=[hide(entries)])
    assert result["rule_states"]["1"]["status"] == "recorded"


def test_a_paused_rule_silences_the_suggestion():
    entries = monthly(8, range(7, 12))
    result = screen(*entries, rules=[internet_rule(entries, paused=True)])
    assert suggestions(result) == []
    assert result["rule_states"]["1"]["status"] == "paused"
    assert len(suggestions(screen(*entries))) == 1


def test_an_orphaned_rule_is_relinked_before_the_review():
    entries = monthly(8, range(8, 13))
    rule = internet_rule(entries, group_key="name:mobile:old name")
    result = screen(*entries, rules=[rule])
    assert suggestions(result) == []
    assert result["rule_states"]["1"]["status"] == "recorded"


def test_a_rule_without_any_expense_left_still_reminds():
    state = screen(rules=[internet_rule([])])["rule_states"]["1"]
    assert (state["status"], state["cycle_date"], state["last"]) == ("missing", "2026-12-08", None)


def test_a_rule_survives_a_price_change_through_its_new_amount():
    entries = monthly(8, range(1, 5)) + monthly(8, range(5, 13), 150)
    rule = internet_rule(entries, match=MatchRange("RSD", Decimal(125), Decimal(180)))
    result = screen(*entries, rules=[rule])
    assert suggestions(result) == []
    assert result["rule_states"]["1"]["status"] == "recorded"


@pytest.mark.parametrize(
    ("offset", "today", "status"),
    [
        (0, "2026-12-07", "expected"),
        (0, "2026-12-08", "due"),
        (0, "2026-12-09", "missing"),
        (-3, "2026-12-04", "expected"),
        (-3, "2026-12-05", "due"),
        (5, "2026-12-12", "expected"),
        (5, "2026-12-13", "missing"),
    ],
)
def test_reminder_timing(offset, today, status):
    entries = monthly(8, range(8, 12))
    rule = internet_rule(entries, remind_offset_days=offset)
    result = screen(*entries, rules=[rule], today=date.fromisoformat(today))
    assert result["rule_states"]["1"]["status"] == status


def test_a_late_entry_in_the_range_satisfies_a_rule():
    entries = [*monthly(8, range(8, 12)), spend("2026-12-19", 110)]
    rules = [internet_rule(entries)]
    result = screen(*entries, rules=rules, today=date(2026, 12, 20))
    assert result["rule_states"]["1"]["status"] == "recorded"


def test_one_late_entry_satisfies_only_one_of_two_rules():
    entries = [*monthly(8, range(8, 12)), spend("2026-12-19", 110)]
    rules = [internet_rule(entries), internet_rule(entries, id=3)]
    states = screen(*entries, rules=rules, today=date(2026, 12, 20))["rule_states"]
    assert sorted(state["status"] for state in states.values()) == ["recorded", "review"]


def test_a_rule_to_review_names_the_possible_match():
    entries = [*monthly(8, range(8, 12)), spend("2026-12-08", 150)]
    state = screen(*entries, rules=[internet_rule(entries[:-1])])["rule_states"]["1"]
    assert state["status"] == "review"
    assert [entry["amount"] for entry in state["candidates"]] == [150.0]


def test_quarterly_rule_waits_for_its_month():
    paid = spend("2026-10-08")
    rule = internet_rule(
        [paid],
        schedule=Schedule(RuleKind.CALENDAR, day=8, every_months=3),
        start=date(2026, 10, 8),
    )
    state = screen(paid, rules=[rule])["rule_states"]["1"]
    assert (state["status"], state["next_date"]) == ("recorded", "2027-01-08")


def test_interval_rule_reminds_after_the_last_purchase():
    entries = every("2026-11-24", [7, 7])
    due = screen(*entries, rules=[interval_rule(entries)])
    assert suggestions(due) == []
    state = due["rule_states"]["2"]
    assert (state["status"], state["next_date"]) == ("due", "2026-12-15")
    restocked = [*entries, spend("2026-12-15", category="groceries", name="milk")]
    cleared = screen(*restocked, rules=[interval_rule(entries)])
    state = cleared["rule_states"]["2"]
    assert (state["status"], state["next_date"]) == ("expected", "2026-12-22")


def test_paused_interval_rule_silences_the_product():
    entries = every("2026-08-20", [3] * 38)
    assert len(suggestions(screen(*entries))) == 1
    assert suggestions(screen(*entries, rules=[interval_rule(entries, paused=True)])) == []


def test_interval_rule_replaces_the_monthly_payment_it_was_made_from():
    entries = monthly(8, range(8, 13), category="internet", name="fibre")
    rule = interval_rule(entries, days=30, source_expense_id=entries[-1].expense_id)
    result = screen(*entries, rules=[rule])
    assert suggestions(result) == []
    assert result["rule_states"]["2"]["status"] == "expected"


def test_a_limited_interval_rule_replaces_an_overlapping_payment_only():
    entries = monthly(8, range(8, 13), category="internet", name="fibre")
    other = MatchRange("RSD", Decimal(500), Decimal(600))
    near = MatchRange("RSD", Decimal(90), Decimal(110))
    for match, shown in ((other, 1), (near, 0)):
        rule = interval_rule(entries[:1], days=30, match=match, source_expense_id=None)
        result = screen(*entries, rules=[rule])
        assert len(result["payments"]) == shown


def test_an_unrelated_timer_in_a_category_keeps_its_bills():
    bills = monthly(5, range(6, 12), 5200, category="utilities")
    bottle = spend("2026-12-06", 150, category="utilities")
    rule = interval_rule(
        [bottle],
        days=30,
        group_key="category:utilities",
        source_category="utilities",
        source_expense_id=bottle.expense_id,
        start=bottle.day,
    )
    result = screen(*bills, bottle, rules=[rule])
    (row,) = result["payments"]
    assert row["expectations"][0]["status"] == "missing"
    # A bill paid after the bottle is not a new bottle.
    late_bill = spend("2026-12-10", 5200, category="utilities")
    state = screen(*bills, bottle, late_bill, rules=[rule])["rule_states"]["2"]
    assert (state["next_date"], state["last"]["date"]) == ("2027-01-05", "2026-12-06")


def test_interval_rule_without_purchases_counts_from_its_start():
    state = screen(rules=[interval_rule([])])["rule_states"]["2"]
    assert (state["status"], state["next_date"], state["last"]) == ("due", "2026-12-08", None)


def test_rules_take_no_shopping_slots_and_every_product_appears_once():
    products = [
        entry
        for offset, name in enumerate("abcdefgh")
        for entry in [
            spend(e.day, category="groceries", name=f"product {name}")
            for e in every(f"2026-08-{10 + offset:02}", [3] * 41)
            if e.day < TODAY
        ]
    ]
    coffee = [spend("2026-12-01", category="groceries", name="coffee")]
    rules = [interval_rule(coffee, id=number) for number in (5, 6)]
    result = screen(*products, *coffee, rules=rules)
    assert len(result["next_shopping"]) == 3
    assert len(result["also_consider"]) == 2
    labels = [item["label"] for item in suggestions(result)]
    assert "coffee" not in labels
    assert len(labels) == len(set(labels))


def test_weaker_payments_wait_in_discovery():
    result = screen(*monthly(8, (6, 8, 10, 12)))
    assert result["payments"] == []
    (item,) = result["discover_more"]
    assert item["kind"] == "payment"
    assert item["suggestion_id"].startswith("calendar-")


def test_scores_and_intervals_stay_off_the_screen():
    entries = [*every("2026-08-20", [3] * 38), *monthly(8, range(8, 13))]
    text = str(screen(*entries))
    assert not any(word in text for word in ("score", "usual", "stability", "support"))


def test_an_empty_ledger_gives_an_empty_screen():
    result = screen()
    assert not any(result.values())


def test_an_early_payment_satisfies_a_user_rule():
    entries = [
        *monthly(20, range(9, 12), 3600, category="internet"),
        spend("2026-12-10", 3600, category="internet"),
    ]
    rule = internet_rule(
        entries,
        schedule=Schedule(RuleKind.CALENDAR, day=20),
        start=date(2026, 9, 20),
        match=MatchRange("RSD", Decimal(3000), Decimal(4000)),
        amount=Decimal(3600),
    )
    result = screen(*entries, rules=[rule], today=date(2026, 12, 22))
    state = result["rule_states"]["1"]
    assert (state["status"], state["last"]["date"]) == ("recorded", "2026-12-10")
    assert state["next_date"] == "2027-01-20"


def rent_state(*days, today, **fields):
    entries = [spend(day, 550) for day in days]
    rule = internet_rule(
        entries,
        schedule=Schedule(RuleKind.CALENDAR, day=15),
        start=date(2026, 11, 15),
        match=MatchRange("RSD", Decimal(367), Decimal(825)),
        amount=Decimal(550),
        **fields,
    )
    state = screen(*entries, rules=[rule], today=date.fromisoformat(today))["rule_states"]["1"]
    return state["status"], state["cycle_date"], state["last"]["date"]


@pytest.mark.parametrize(
    ("today", "status", "cycle"),
    [
        ("2026-12-07", "recorded", "2026-11-15"),
        ("2026-12-08", "expected", "2026-12-15"),
        ("2026-12-21", "missing", "2026-12-15"),
        ("2027-01-10", "expected", "2027-01-15"),
    ],
)
def test_a_late_payment_does_not_pay_the_next_cycle(today, status, cycle):
    state = rent_state("2026-10-15", "2026-11-26", today=today)
    assert state == (status, cycle, "2026-11-26")


@pytest.mark.parametrize(
    "days",
    [
        # November was paid on time.
        ("2026-11-15", "2026-11-26"),
        # November was paid late, and a second payment followed.
        ("2026-11-24", "2026-11-26"),
        # November was never paid, and the payment is closer to December.
        ("2026-10-15", "2026-12-03"),
    ],
)
def test_a_payment_between_windows_can_still_be_early(days):
    state = rent_state(*days, today="2026-12-21")
    assert state == ("recorded", "2026-12-15", days[-1])


def test_a_late_entry_for_a_settled_cycle_does_not_pay_the_next_one():
    november = frozenset({month_index(date(2026, 11, 1))})
    state = rent_state("2026-11-26", today="2026-12-21", settled_months=november)
    assert state == ("missing", "2026-12-15", "2026-11-26")


def test_a_quarterly_payment_made_on_time_leaves_the_next_one_to_be_early():
    schedule = Schedule(RuleKind.CALENDAR, day=8, every_months=3)
    entries = [spend("2026-06-08"), spend("2026-07-10")]
    rule = internet_rule(entries, schedule=schedule, start=date(2026, 6, 8))
    state = screen(*entries, rules=[rule], today=date(2026, 11, 30))["rule_states"]["1"]
    assert (state["status"], state["cycle_date"]) == ("recorded", "2026-09-08")


def history_days(item):
    return [entry["date"] for entry in item["history"]]


def test_a_rule_shows_its_payments_newest_first_with_the_late_ones():
    days = ("2026-10-08", "2026-11-19", "2026-12-08")
    entries = [*(spend(day) for day in days), spend("2026-12-09", 900)]
    state = screen(*entries, rules=[internet_rule(entries[:1])])["rule_states"]["1"]
    assert history_days(state) == list(reversed(days))
    assert state["history"][0]["totals"] == [{"amount": 100.0, "currency": "RSD"}]


def test_a_pattern_too_weak_to_show_takes_nothing_from_the_history_of_a_rule():
    # The payments of October 1 and November 26 also look like one made around the 28th.
    days = ("2026-05-21", "2026-08-15", "2026-10-01", "2026-10-15", "2026-11-26")
    amounts = (550, 400, 550, 550, 550)
    entries = [spend(day, amount) for day, amount in zip(days, amounts, strict=True)]
    entries.append(spend("2026-06-28", 800))
    rule = internet_rule(
        entries,
        schedule=Schedule(RuleKind.CALENDAR, day=15),
        start=date(2026, 11, 15),
        match=MatchRange("RSD", Decimal(367), Decimal(825)),
        amount=Decimal(550),
    )
    state = screen(*entries, rules=[rule], today=date(2026, 12, 21))["rule_states"]["1"]
    assert (state["status"], state["last"]["date"]) == ("missing", "2026-11-26")
    assert history_days(state) == sorted([*days, "2026-06-28"], reverse=True)


def test_a_history_holds_the_latest_twelve():
    entries = every("2026-11-01", [3] * 14)
    state = screen(*entries, rules=[interval_rule(entries)])["rule_states"]["2"]
    assert history_days(state) == [entry.day.isoformat() for entry in reversed(entries[-12:])]


def test_every_suggestion_shows_its_own_history():
    fibre, phone = monthly(8, range(7, 13)), monthly(3, range(7, 13), 900)
    milk = every("2026-11-01", [3] * 14)
    result = screen(*fibre, *phone, *milk, hints=None)
    (row,) = result["payments"]
    for expectation in row["expectations"]:
        paid = {item["totals"][0]["amount"] for item in expectation["history"]}
        assert (len(expectation["history"]), paid) == (6, {expectation["amount"]})
    supplies = result["next_shopping"] + result["also_consider"] + result["discover_more"]
    assert supplies
    assert all(item["history"][0] == item["last"] for item in supplies)


def test_an_early_payment_satisfies_a_learned_payment():
    entries = [
        *monthly(20, range(7, 12), 3600, category="internet"),
        spend("2026-12-10", 3600, category="internet"),
    ]
    result = screen(*entries, today=date(2026, 12, 22))
    (row,) = result["payments"]
    assert [item["status"] for item in row["expectations"]] == ["recorded"]
    assert row["discrepancy"] == "none"


def test_a_product_is_suggested_once_even_as_a_weak_payment():
    days = ("2026-09-10", "2026-10-10", "2026-11-10", "2026-11-25")
    coffee = DescriptionKey("coffee beans", "groceries")
    hints = {coffee: ProductHint("coffee", RecurrenceType.SUPPLY)}
    entries = [spend(day, 900, category="groceries", name="coffee beans") for day in days]
    result = screen(*entries, hints=hints)
    assert [item["kind"] for item in result["discover_more"]] == ["supply"]


def test_a_settled_cycle_keeps_its_date_and_the_next_one_is_due_later():
    entries = monthly(8, range(8, 12))
    december = frozenset({month_index(date(2026, 12, 1))})
    result = screen(*entries, rules=[internet_rule(entries, settled_months=december)])
    state = result["rule_states"]["1"]
    assert (state["status"], state["cycle_date"]) == ("settled", "2026-12-08")
    assert state["next_date"] == "2027-01-08"


def test_a_settled_cycle_of_another_month_changes_nothing():
    entries = monthly(8, range(8, 12))
    november = frozenset({month_index(date(2026, 11, 1))})
    result = screen(*entries, rules=[internet_rule(entries, settled_months=november)])
    assert result["rule_states"]["1"]["status"] == "missing"


def test_next_shopping_follows_the_usual_gap():
    bread = [
        spend(e.day, category="groceries", name="bread") for e in every("2026-10-01", [4] * 18)
    ]
    rice = [spend(e.day, category="groceries", name="rice") for e in every("2026-08-05", [10] * 13)]
    result = screen(*bread, *rice)
    assert [item["label"] for item in result["next_shopping"]] == ["bread"]
