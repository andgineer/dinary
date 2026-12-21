import json
from datetime import date
from decimal import Decimal

import pytest

from dinary.recurrence.evidence import (
    DescriptionKey,
    Evidence,
    ProductHint,
    RecurrenceType,
    group_evidence,
)
from dinary.recurrence.matching import month_index
from dinary.recurrence.payments import DEFAULT_SETTINGS, Tier
from dinary_analytics import recurrence_monthly_replay as monthly

CALENDAR = {DescriptionKey("phone", "mobile"): ProductHint(None, RecurrenceType.CALENDAR)}
_ids = iter(range(1, 100_000))


def entry(year, month, name="phone", amount=500, category="mobile"):
    return Evidence(next(_ids), date(year, month, 15), Decimal(amount), "RSD", category, name)


def series(months, **fields):
    return [entry(2020 + (m - 1) // 12, (m - 1) % 12 + 1, **fields) for m in months]


def index(year, month):
    return month_index(date(year, month, 1))


def forecasts(entries, month, last_month=None, settings=DEFAULT_SETTINGS):
    groups = group_evidence(entries, CALENDAR)
    last = last_month or max(month_index(e.day) for e in entries)
    return monthly.forecast_month(groups, month, settings, last)


@pytest.fixture
def imported(writer):
    for day, comment, client in (
        ("2015-03-01 12:00:00", "Phone  Plan", None),
        ("2015-04-01 12:00:00", None, None),
        ("2026-05-03 10:00:00", "Phone plan", "client-1"),
    ):
        writer.spend(day, 700, category="internet", comment=comment, client_expense_id=client)
    writer.spend("2015-05-01 12:00:00", -5, category="internet", client_expense_id=None)
    writer.con.commit()
    return writer


def test_imports_become_entries_on_a_fixed_day(imported):
    entries = monthly.load_monthly(imported.con)
    assert [(e.day, e.name, e.category, e.amount) for e in entries] == [
        (date(2015, 3, 15), "phone plan", "internet", Decimal(700)),
        (date(2015, 4, 15), "", "internet", Decimal(700)),
    ]


def test_a_steady_payment_is_forecast_and_matched():
    entries = series(range(1, 8))
    (forecast,) = forecasts(entries, index(2020, 7))
    assert (forecast.tier, forecast.outcome, forecast.calendar) == (Tier.MAIN, "matched", True)
    assert forecast.entry_id == entries[-1].expense_id


def test_a_missing_month_is_false_when_the_series_returns_and_true_when_it_ended():
    returns = series([*range(1, 7), 9])
    (warning,) = forecasts(returns, index(2020, 7))
    assert warning.outcome == "false_warning"
    ended = series(range(1, 7))
    (warning,) = forecasts(ended, index(2020, 7), last_month=index(2021, 7))
    assert warning.outcome == "ended"
    (warning,) = forecasts(ended, index(2020, 7), last_month=index(2021, 6))
    assert warning.outcome == "unresolved"


def test_a_warning_is_judged_within_twelve_months():
    assert monthly.warning_outcome({30}, 10, 40) == "ended"
    assert monthly.warning_outcome({22}, 10, 40) == "false_warning"


def test_a_repriced_entry_asks_for_a_review():
    entries = [*series(range(1, 7)), *series([7], amount=1500)]
    (forecast,) = forecasts(entries, index(2020, 7))
    assert forecast.outcome == "review"


def test_regular_months_need_most_neighbours():
    entries = [*series([1, 2, 3, 4, 5]), *series([9], name="gift")]
    regular = monthly.regular_months(entries)
    assert sorted(regular[("mobile", "phone")]) == [index(2020, m) for m in (1, 2, 3, 4, 5)][1:4]
    assert ("mobile", "gift") not in regular


def test_score_counts_matches_false_warnings_and_missed_months():
    made = [
        monthly.MonthForecast(1, "a", Tier.MAIN, True, "matched", 7),
        monthly.MonthForecast(1, "b", Tier.MAIN, False, "false_warning", None),
        monthly.MonthForecast(2, "a", Tier.MAIN, True, "unresolved", None),
        monthly.MonthForecast(2, "c", Tier.DISCOVER, True, "matched", 8),
    ]
    regular = {("x", "a"): {1: {7}, 2: {9}}}
    score = monthly.score_months(made, [1, 2], regular)
    assert (score["forecasts"], score["matched"], score["false_warnings"]) == (2, 1, 1)
    assert (score["regular_months"], score["missed_months"]) == (2, 1)
    assert score["objective"] == pytest.approx((1 - 2) / 2)
    assert monthly.score_months(made, [1, 2], calendar_only=True)["forecasts"] == 1
    assert monthly.score_months(made, [1, 2], tier=Tier.DISCOVER)["matched"] == 1
    assert monthly.score_months(made, [1, 2, 3])["objective"] is None


def test_tuning_months_exclude_those_judged_after_the_fold():
    months = list(range(2018 * 12, 2020 * 12))
    assert max(monthly.tuning_months(months, 2020)) == 2018 * 12 + 11


def test_the_grid_and_single_changes():
    assert len(monthly.candidates()) == 5 * 5 * 4 * 2
    named = monthly.one_at_a_time()
    assert f"main_months={DEFAULT_SETTINGS.main_months}" not in named
    assert named["main_months=2"].main_months == 2


def test_rolling_years_tune_on_earlier_judged_months_only():
    entries = series(range(1, 49))
    groups = group_evidence(entries, CALENDAR)
    months = list(range(index(2020, 3), index(2023, 12) + 1))
    settings = [DEFAULT_SETTINGS, *monthly.one_at_a_time().values()]
    results = monthly.forecasts_by_setting(groups, months, settings, months[-1])
    regular = monthly.regular_months(entries)
    (fold,) = monthly.rolling_years(results, months, [2022], regular)
    assert fold["arms"]["current"]["matched"] == 12
    assert fold["arms"]["current"]["missed_months"] == 0
    split = monthly.split_result(results, months, 2022, regular)
    assert split["current"]["forecasts"] == 24


def test_a_resumed_payment_is_covered_again_after_its_support_returns():
    entries = series([*range(1, 13), *range(16, 30)])
    groups = group_evidence(entries, CALENDAR)
    months = list(range(index(2020, 3), index(2022, 6)))
    made = [
        f for m in months for f in monthly.forecast_month(groups, m, DEFAULT_SETTINGS, months[-1])
    ]
    result = monthly.resumptions(entries, made)
    # The long history before the pause keeps the share, so one month back is enough.
    assert (result["resumed_after_a_covered_month"], result["covered_again"]) == (1, 1)
    assert result["median_months_to_cover"] == 1


def test_command_line_writes_private_count_only_reports(imported, tmp_path, monkeypatch):
    for m in range(1, 30):
        imported.spend(
            f"{2012 + (m - 1) // 12}-{(m - 1) % 12 + 1:02}-01 12:00:00",
            300,
            category="internet",
            comment="Secret Provider",
            client_expense_id=None,
        )
    imported.con.commit()
    hints = tmp_path / "hints.json"
    hints.write_text(
        json.dumps(
            [{"name": "secret provider", "category": "internet", "type": "calendar_payment"}]
        ),
    )
    report = tmp_path / "monthly.json"
    args = [
        *("--snapshot", str(tmp_path / "ledger.db"), "--report", str(report)),
        *("--hints", str(hints), "--first-month", "2012-09-01", "--last-month", "2014-12-01"),
        *("--first-year", "2013", "--split-year", "2014"),
    ]
    monkeypatch.setattr("sys.argv", ["monthly", *args])
    monthly.main()
    text = report.with_suffix(".md").read_text()
    assert "secret" not in text.lower()
    assert "llm/current" in text
    assert {path.stat().st_mode & 0o777 for path in (report, report.with_suffix(".md"))} == {0o600}
    with pytest.raises(FileExistsError):
        monthly.main()
