import json
from argparse import Namespace
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from _recurrence_replay_ledger import END, TZ

from dinary.db.receipts import JOURNAL_CORRECTION_COMMENT
from dinary.recurrence.evidence import DescriptionKey, ProductHint, RecurrenceType
from dinary.recurrence.payments import DEFAULT_SETTINGS
from dinary_analytics import recurrence_replay_run as runner
from dinary_analytics.recurrence_replay import (
    Reference,
    load_hints,
    reference_hints,
    uncertainty,
)
from dinary_analytics.recurrence_replay_payments import (
    forecast_months,
    replay_warnings,
    second_look,
    sweep_support,
)
from dinary_analytics.recurrence_replay_supplies import (
    compare_approaches,
    follow_gaps,
    frequent_staples,
    prepare_windows,
    purchases_by_day,
    score_slow_supplies,
    summarize_selection,
)

INTERNET = {DescriptionKey("", "internet"): ProductHint(None, RecurrenceType.CALENDAR)}
REFERENCE = Reference({"milk a": "milk", "milk b": "milk"}, frozenset({"category:internet"}))


def end_of(day):
    return datetime.combine(day, datetime.max.time(), TZ)


def test_only_positive_purchases_are_evidence(writer):
    receipt = writer.receipt("2026-06-01T10:00:00+00:00")
    writer.spend("2026-01-01T12:00:00", client_expense_id=None)
    writer.spend("2026-06-01T12:00:00+02:00", -50)
    writer.spend(
        "2026-06-01T12:00:00+02:00", comment=JOURNAL_CORRECTION_COMMENT, receipt_id=receipt
    )
    resolved = writer.spend("2026-06-01T12:00:00+02:00", receipt_id=receipt)
    ledger = writer.load()
    assert [e.expense_id for e in ledger.outcomes] == [resolved]
    assert ledger.excluded == {"aggregate_imports": 1, "refunds": 1, "receipt_adjustments": 1}


def test_purchase_day_is_the_recorded_one_and_names_are_normalized(writer):
    writer.scan("2026-06-02T00:30:00+02:00", "MILK 1L")
    # Recorded in New York's time; already 3 June in Belgrade, where the ledger is replayed.
    writer.spend("2026-06-02T23:30:00-04:00")
    ledger = writer.load()
    entry, abroad = ledger.outcomes
    assert (entry.day, entry.name, entry.measure.unit) == (date(2026, 6, 2), "milk", "l")
    assert abroad.day == date(2026, 6, 2)


def test_entries_are_visible_only_after_they_were_recorded(writer):
    late = writer.scan("2026-06-01T10:00:00+02:00", "late", recorded_at="2026-06-05T10:00:00+00:00")
    backdated = writer.spend("2026-06-02T00:00:00")
    ledger = writer.load()
    visible = [e.expense_id for e in ledger.evidence_at(end_of(date(2026, 6, 4)))]
    assert visible == []
    visible = [e.expense_id for e in ledger.evidence_at(end_of(date(2026, 6, 5)))]
    assert visible == [late, backdated]
    assert [r.backfilled for r in ledger.records] == [True, True]


def test_unproven_visibility_is_flagged(writer):
    writer.spend("2026-06-01T10:00:00+02:00")
    writer.scan("2026-06-04T10:00:00+02:00", "milk")
    (row,) = uncertainty(writer.load(), [end_of(date(2026, 6, 2))])
    assert (row["visible"], row["uncertain_visibility"]) == (1, 1)


def test_later_corrections_do_not_leak_into_earlier_categories(writer):
    reviewed = writer.rule("2026-06-10T10:00:00+00:00")
    unrecorded = writer.rule("2026-06-10T10:00:00+00:00")
    writer.scan("2026-06-01T10:00:00+02:00", "bar", rule_id=reviewed)
    writer.scan("2026-06-01T11:00:00+02:00", "soap", rule_id=unrecorded)
    writer.con.execute(
        "INSERT INTO classification_reviews (rule_id, product, previous_category_id,"
        " chosen_category_id, reviewed_at, action, scope, target)"
        " VALUES (?, 'bar', 3, 2, '2026-06-10T12:00:00+02:00', 'correct', 'all', 'rule')",
        [reviewed],
    )
    ledger = writer.load()
    before, after = end_of(date(2026, 6, 9)), end_of(date(2026, 6, 10))
    assert [e.category for e in ledger.evidence_at(before)] == ["wellness", "groceries"]
    assert [e.category for e in ledger.evidence_at(after)] == ["groceries", "groceries"]
    assert [row["uncertain_category"] for row in uncertainty(ledger, [before, after])] == [1, 0]


def test_hints_and_reference_files(tmp_path, writer):
    path = tmp_path / "hints.json"
    path.write_text(
        json.dumps(
            [
                {"name": "milk a", "category": "groceries", "group": "milk", "type": "supply"},
                {"name": "plan", "category": "mobile", "type": "other", "scope": "group:2"},
            ],
        ),
    )
    assert load_hints(path) == {
        DescriptionKey("milk a", "groceries"): ProductHint("milk", RecurrenceType.SUPPLY),
        DescriptionKey("plan", "mobile"): ProductHint(None, RecurrenceType.OTHER, "group:2"),
    }
    writer.scan("2026-06-01T10:00:00+02:00", "milk b")
    writer.spend("2026-06-01T10:00:00+02:00")
    assert reference_hints(writer.load(), REFERENCE) == {
        DescriptionKey("milk b", "groceries"): ProductHint("milk"),
    }


def pay_internet(writer, months, day=10):
    for month in months:
        writer.spend(f"2026-{month:02}-{day:02}T10:00:00+02:00")


def forecast(ledger, *months, **changes):
    settings = replace(DEFAULT_SETTINGS, **changes)
    starts = [date(2026, month, 1) for month in months]
    return list(forecast_months(ledger, REFERENCE, starts, settings, INTERNET).values())


def test_forecasts_use_only_earlier_months(writer):
    pay_internet(writer, range(4, 9))
    ledger = writer.load()
    ((august, missed),) = forecast(ledger, 8)
    assert (len(august), missed) == (1, [])
    ((july, missed),) = forecast(ledger, 7)
    assert (july, len(missed)) == ([], 1)


def test_sweep_covers_support_missed_cycles_and_share(writer):
    for month in (4, 6, 8, 10):
        writer.spend(f"2026-{month:02}-10T10:00:00+02:00")
    rows = sweep_support(writer.load(), REFERENCE, [date(2026, 11, 1)])
    forecasts = {
        (row["min_matched_share"], row["support_months"]): row["all"]["forecasts"]
        for row in rows
        if row["max_missed_cycles"] is None
    }
    assert len(rows) == 27
    assert forecasts[0.0, 4] == 1
    assert forecasts[0.6, 4] == forecasts[0.75, 4] == 0


def test_forecast_reports_date_error_and_misses(writer):
    pay_internet(writer, range(4, 8))
    writer.spend("2026-08-13T10:00:00+02:00")
    writer.spend("2026-08-25T10:00:00+02:00")
    ((forecasts, unmatched),) = forecast(writer.load(), 8)
    assert [f.days_off for f in forecasts] == [3]
    assert [entry.day.day for entry in unmatched] == [25]


def test_prepaid_cycle_is_not_a_forecast(writer):
    pay_internet(writer, range(4, 8), day=2)
    writer.spend("2026-07-31T10:00:00+02:00")
    assert forecast(writer.load(), 8)[0][0] == []


def test_an_entry_known_at_the_cutoff_is_not_a_later_match(writer):
    for month in range(4, 9):
        for day in (2, 28):
            writer.spend(f"2026-{month:02}-{day:02}T10:00:00+02:00")
    ((forecasts, _),) = forecast(writer.load(), 9)
    assert [f.days_off for f in forecasts] == [None, None]


def test_an_entry_satisfies_one_month_and_is_not_unforecast_in_the_next(writer):
    for day in ("04-30", "05-31", "06-30", "07-31", "09-01", "09-30"):
        writer.spend(f"2026-{day}T10:00:00+02:00")
    (august, _), (september, missed) = forecast(writer.load(), 8, 9)
    assert len({f.entry_id for f in (*august, *september)}) == 2
    assert missed == []


@pytest.mark.parametrize(
    ("moment", "recorded_at", "outcome"),
    [
        ("2026-08-15T10:00:00+02:00", "2026-08-15T10:00:00+02:00", "warned_before_payment"),
        ("2026-08-10T10:00:00+02:00", "2026-08-15T10:00:00+02:00", "cleared_by_late_entry"),
        ("2026-08-21T10:00:00+02:00", "2026-08-21T10:00:00+02:00", "became_ambiguous"),
        (None, None, "still_open"),
    ],
)
def test_warning_outcomes(writer, moment, recorded_at, outcome):
    pay_internet(writer, range(4, 8))
    if moment:
        receipt = writer.receipt(recorded_at)
        writer.spend(moment, receipt_id=receipt)
    result = replay_warnings(writer.load(), date(2026, 8, 1), date(2026, 8, 25))
    assert result["outcomes"] == {outcome: 1}
    assert result["episodes"][0]["started"] == date(2026, 8, 13)
    quiet = {"still_open": 12, "became_ambiguous": 12}.get(outcome, 23)
    assert result["quiet_days"] == quiet


def test_an_unrelated_entry_does_not_explain_a_warning(writer):
    pay_internet(writer, range(4, 8))
    writer.spend("2026-08-15T10:00:00+02:00", 5)
    result = replay_warnings(writer.load(), date(2026, 8, 1), date(2026, 9, 5))
    assert result["outcomes"] == {"lapsed_without_entry": 1}


def test_quiet_days_count_only_days_with_something_to_check(writer):
    pay_internet(writer, range(4, 8))
    result = replay_warnings(writer.load(), date(2026, 7, 1), date(2026, 7, 31))
    assert (result["days"], result["days_with_main_patterns"], result["quiet_days"]) == (31, 22, 22)


def test_second_look_sees_later_entries(writer):
    pay_internet(writer, range(8, 12), day=14)
    writer.spend("2026-12-16T10:00:00+01:00")
    result = second_look(writer.load(), date(2026, 12, 15), END)
    assert result["main_patterns_learned_before_this_month"] == 1
    assert result["coverage"] == {"expected": 1}
    assert result["coverage_at_second_look"] == {"recorded": 1}


def buy_milk(writer, first, last, step=3):
    day = first
    while day <= last:
        name = "Milk A" if day.toordinal() % 2 else "Milk B"
        writer.scan(f"{day}T10:00:00+02:00", name)
        day += timedelta(days=step)


def test_shopping_replay_scores_by_reference_product(writer):
    buy_milk(writer, date(2026, 6, 1), END)
    ledger = writer.load()
    fitted = []

    def fit(histories, today):
        assert all(history.last.day < today for history in histories)
        fitted.append(today)

    starts = runner.window_starts(date(2026, 12, 1), END)
    windows = prepare_windows(ledger, REFERENCE, starts, fit_model=fit)
    purchases = purchases_by_day(ledger.outcomes, REFERENCE)
    staples = frequent_staples(purchases, starts[0])
    assert fitted == starts
    assert staples == ["milk"]
    results = compare_approaches(windows, purchases, staples)
    every = results["frequency_filling_every_slot"]
    assert (every["all"]["filled"], every["all"]["hits"]) == (12, 6)
    assert every["all"]["duplicate_suggestions"] == 6
    assert every["without_two_most_frequent_staples"]["filled"] == 0
    selection = summarize_selection(windows, purchases)
    assert selection["candidate_products"] == 1


def test_gaps_and_slow_supplies_are_followed(writer):
    # One long gap in the past keeps an overdue product out of Next shopping.
    buy_milk(writer, date(2026, 8, 1), date(2026, 9, 1))
    buy_milk(writer, date(2026, 9, 21), date(2026, 10, 30))
    for day in ("06-13", "07-20", "08-26", "10-02", "11-10"):
        writer.scan(f"2026-{day}T10:00:00+02:00", "Flour")
    writer.scan("2026-11-15T10:00:00+01:00", "Milk A")
    writer.scan("2026-11-15T11:00:00+01:00", "Milk B")
    ledger = writer.load(date(2026, 11, 30))
    hints = reference_hints(ledger, REFERENCE)
    starts = runner.window_starts(date(2026, 11, 1), date(2026, 11, 30))
    windows = prepare_windows(ledger, REFERENCE, starts, hints, fit_model=lambda *_: None)
    purchases = purchases_by_day(ledger.outcomes, REFERENCE)
    details = follow_gaps(windows, purchases, date(2026, 11, 30))["details"]
    shown = [(g["last_bought"], g["windows_shown"], g["windows_prominent"]) for g in details]
    # Overdue by two to fourteen days: prominent for the first week, then less so.
    assert shown == [(date(2026, 10, 30), 4, 2), (date(2026, 11, 15), 4, 3)]
    assert [gap["restocked"] for gap in details] == [True, False]
    slow = score_slow_supplies(windows, purchases, date(2026, 11, 30))
    assert (slow["forecasts"], slow["matched"]) == (1, 1)


def test_replay_writes_private_reports_once(writer, tmp_path):
    buy_milk(writer, date(2026, 6, 1), END)
    pay_internet(writer, range(6, 12))
    writer.con.commit()
    reference = tmp_path / "reference.json"
    reference.write_text(
        json.dumps({"products": dict(REFERENCE.products), "calendar": ["category:internet"]})
    )
    args = Namespace(
        snapshot=tmp_path / "ledger.db",
        reference=reference,
        hints=None,
        report=tmp_path / "report.json",
        payments_from=date(2026, 10, 1),
        shopping_from=date(2026, 12, 14),
        mid_month=date(2026, 12, 15),
        end=END,
    )
    runner.run(args)
    report = json.loads(args.report.read_text())
    summary = args.report.with_suffix(".md")
    assert set(report["arms"]) == {"local_names", "reference_products"}
    assert "not independent validation" in summary.read_text()
    assert "milk" not in summary.read_text()
    assert {path.stat().st_mode & 0o777 for path in (args.report, summary)} == {0o600}
    with pytest.raises(FileExistsError):
        runner.run(args)


def test_month_starts_skip_the_incomplete_month():
    assert runner.month_starts(date(2026, 8, 1), END) == [date(2026, m, 1) for m in range(8, 12)]


def test_windows_do_not_overlap():
    starts = runner.window_starts(date(2026, 11, 1), END)
    assert (len(starts), starts[0], starts[-1]) == (16, date(2026, 11, 1), date(2026, 12, 16))


def test_a_cut_ledger_forgets_later_entries_and_corrections(writer):
    rule = writer.rule("2026-06-10T10:00:00+00:00")
    writer.scan("2026-06-01T10:00:00+02:00", "bar", rule_id=rule)
    writer.scan("2026-06-08T10:00:00+02:00", "late", recorded_at="2026-06-12T10:00:00+00:00")
    writer.scan("2026-06-11T10:00:00+02:00", "after")
    writer.con.execute(
        "INSERT INTO classification_reviews (rule_id, product, previous_category_id,"
        " chosen_category_id, reviewed_at, action, scope, target)"
        " VALUES (?, 'bar', 3, 2, '2026-06-10T12:00:00+02:00', 'correct', 'all', 'rule')",
        [rule],
    )
    cut = writer.load().until(date(2026, 6, 9))
    assert cut.last_day == date(2026, 6, 9)
    assert [(e.name, e.category) for e in cut.outcomes] == [("bar", "wellness")]
    assert cut.evidence_at(end_of(date(2026, 6, 30))) == cut.outcomes


def test_an_open_forecast_window_is_unresolved(writer):
    pay_internet(writer, range(4, 8), day=20)
    ledger = writer.load(date(2026, 8, 24))
    ((forecasts, _),) = forecast(ledger, 8)
    assert [f.resolved for f in forecasts] == [False]
    writer.spend("2026-08-22T10:00:00+02:00")
    ((forecasts, _),) = forecast(writer.load(date(2026, 8, 24)), 8)
    assert [(f.resolved, f.days_off) for f in forecasts] == [(True, 2)]


def test_false_warnings_exclude_entries_recorded_late(writer):
    pay_internet(writer, range(4, 8))
    receipt = writer.receipt("2026-08-15T10:00:00+02:00")
    writer.spend("2026-08-10T10:00:00+02:00", receipt_id=receipt)
    result = replay_warnings(writer.load(), date(2026, 8, 1), date(2026, 8, 25))
    assert (result["warnings"], result["false_warnings"]) == (1, 0)
    lapsed = replay_warnings(
        writer.load(),
        date(2026, 9, 1),
        date(2026, 10, 20),
        settings=replace(DEFAULT_SETTINGS, main_months=5),
    )
    assert (lapsed["warnings"], lapsed["false_warnings"], lapsed["support_months"]) == (1, 1, 5)
