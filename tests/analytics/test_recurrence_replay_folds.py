import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from _recurrence_replay_ledger import END

from dinary.recurrence.evidence import DescriptionKey, ProductHint, RecurrenceType
from dinary_analytics import recurrence_replay_folds as folds
from dinary_analytics import recurrence_replay_validation as validation
from dinary_analytics.recurrence_replay import Reference

REFERENCE = Reference({"milk a": "milk", "milk b": "milk"}, frozenset({"category:internet"}))
HINTS = {
    DescriptionKey("", "internet"): ProductHint(None, RecurrenceType.CALENDAR),
    DescriptionKey("milk a", "groceries"): ProductHint("milk", RecurrenceType.SUPPLY),
    DescriptionKey("milk b", "groceries"): ProductHint("milk", RecurrenceType.SUPPLY),
}


@pytest.fixture
def small_grids(monkeypatch):
    monkeypatch.setattr(
        validation,
        "PAYMENT_GRID",
        {"main_months": (2, 4), "max_amount_ratio": (Decimal("1.20"),)},
    )
    monkeypatch.setattr(
        validation,
        "SUPPLY_GRID",
        {"regularisation": (1.0,), "min_score": (0.45, 0.99)},
    )


def history(writer):
    for month in range(4, 13):
        writer.spend(f"2026-{month:02}-10T10:00:00+02:00")
    day = date(2026, 5, 1)
    while day <= END:
        writer.scan(f"{day}T10:00:00+02:00", "Milk A" if day.toordinal() % 2 else "Milk B")
        day += timedelta(days=3)


def score(objective, **counts):
    return {"objective": objective, "forecasts": 4, "matched": 2, "false_warnings": 0} | counts


def test_origins_and_fold_ends():
    assert folds.monthly_origins(date(2026, 6, 15), date(2026, 9, 1)) == [
        date(2026, 7, 1),
        date(2026, 8, 1),
        date(2026, 9, 1),
    ]
    weeks = folds.weekly_origins(date(2026, 7, 6), date(2026, 7, 27))
    assert weeks == [date(2026, 7, 6) + timedelta(weeks=n) for n in range(4)]
    assert folds.fold_ends(weeks[:2], END) == [date(2026, 7, 12), END]


def test_sign_test_is_one_sided():
    assert folds.sign_test(5, 0) == 1 / 32
    assert folds.sign_test(0, 0) == 1.0
    assert folds.sign_test(1, 1) == 0.75


def test_a_challenger_needs_a_clear_majority_a_sign_test_and_the_pooled_result():
    default = [score(0.5)] * 6
    clear = [score(0.6, matched=3)] * 5 + [score(0.4)]
    result = folds.compare(clear, default, folds.pooled_payments)
    assert (result["wins"], result["losses"], result["ties"]) == (5, 1, 0)
    assert not result["replaces_default"]
    assert folds.compare([score(0.6, matched=3)] * 6, default, folds.pooled_payments)[
        "replaces_default"
    ]
    worse_pooled = [score(0.6, matched=0, false_warnings=3)] * 6
    assert not folds.compare(worse_pooled, default, folds.pooled_payments)["replaces_default"]
    ineligible = [score(None)] * 6
    assert folds.compare(ineligible, default, folds.pooled_payments)["eligible_folds"] == 0


def test_distribution_reports_median_worst_and_best():
    scores = [score(value) for value in (0.2, None, 0.8, 0.5, 0.4)]
    assert folds.distribution(scores) == {"eligible": 4, "median": 0.45, "worst": 0.2, "best": 0.8}
    assert folds.distribution([score(None)]) == {"eligible": 0}


def test_pooled_supplies_count_hits_per_filled_slot():
    rows = [{"hits": 2, "filled": 3}, {"hits": 1, "filled": 1}]
    assert folds.pooled_supplies(rows) == 0.75
    assert folds.pooled_supplies([{"hits": 0, "filled": 0}]) is None


def test_without_groups_keeps_types():
    milk = folds.without_groups(HINTS)[DescriptionKey("milk a", "groceries")]
    assert milk == ProductHint(None, RecurrenceType.SUPPLY)


def test_payment_folds_tune_before_each_origin(writer, small_grids):
    history(writer)
    origins = [date(2026, 10, 1), date(2026, 11, 1)]
    result = folds.payment_folds(writer.load(), REFERENCE, date(2026, 7, 1), origins, END, HINTS)
    assert [(f["origin"], f["last"]) for f in result] == [
        (date(2026, 10, 1), date(2026, 10, 31)),
        (date(2026, 11, 1), END),
    ]
    current = result[0]["arms"]["current"]
    assert (current["forecast_months"], current["matched"], current["false_warnings"]) == (1, 1, 0)


def test_supply_folds_grade_every_arm_on_the_same_windows(writer, small_grids):
    history(writer)
    origins = [date(2026, 12, 7)]
    ledger = writer.load()
    (fold,) = folds.supply_folds(ledger, REFERENCE, date(2026, 11, 1), origins, END, HINTS)
    assert set(fold["arms"]) == {"interval", "tuned", "current_model", "frequency"}
    assert {arm["slots"] for arm in fold["arms"].values()} == {3 * 4}


def test_command_line_writes_private_reports(writer, tmp_path, small_grids, monkeypatch):
    history(writer)
    writer.con.commit()
    monkeypatch.setattr(folds, "weekly_origins", lambda *_: [date(2026, 12, 7)])
    reference = tmp_path / "reference.json"
    reference.write_text(json.dumps({"products": dict(REFERENCE.products), "calendar": []}))
    hints = tmp_path / "hints.json"
    hints.write_text(
        json.dumps(
            [
                {"name": k.name, "category": k.category, "group": h.group, "type": h.type}
                for k, h in HINTS.items()
            ],
        ),
    )
    report = tmp_path / "supplies.json"
    args = [
        "supplies",
        *("--snapshot", str(tmp_path / "ledger.db"), "--reference", str(reference)),
        *("--hints", str(hints), "--report", str(report)),
        *("--first", "2026-11-01", "--first-origin", "2026-12-07"),
        *("--last-origin", "2026-12-07", "--end", str(END)),
    ]
    monkeypatch.setattr("sys.argv", ["folds", *args])
    folds.main()
    text = report.with_suffix(".md").read_text()
    assert "llm/interval" in text
    assert "milk" not in text
    assert {path.stat().st_mode & 0o777 for path in (report, report.with_suffix(".md"))} == {0o600}
    with pytest.raises(FileExistsError):
        folds.main()
