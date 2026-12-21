import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from _recurrence_replay_ledger import END

from dinary.recurrence import payments, supplies
from dinary_analytics import recurrence_replay_validation as validation
from dinary_analytics.recurrence_replay import Reference
from dinary_analytics.recurrence_supply_model import MODEL_SETTINGS, REGULARISATION

REFERENCE = Reference({"milk a": "milk", "milk b": "milk"}, frozenset({"category:internet"}))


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


def history(writer, last=END, first=date(2026, 4, 1)):
    for month in range(4, 13):
        if first <= date(2026, month, 10) <= last:
            writer.spend(f"2026-{month:02}-10T10:00:00+02:00")
    day = max(first, date(2026, 5, 1))
    while day <= last:
        writer.scan(f"{day}T10:00:00+02:00", "Milk A" if day.toordinal() % 2 else "Milk B")
        day += timedelta(days=3)


def test_grids_cover_every_combination():
    assert len(validation.payment_candidates()) == 24
    candidates = validation.supply_candidates()
    assert len(candidates) == 108
    assert {c.regularisation for c in candidates} == {0.1, 1.0, 10.0}
    assert {c.settings.min_score for c in candidates} == {0.35, 0.45, 0.55, 0.65}


def test_objectives_need_enough_volume():
    score = {"forecast_months": 2, "forecasts": 4, "matched": 3, "false_warnings": 1}
    assert validation.payment_objective(score) == 0.25
    assert validation.payment_objective(score | {"forecasts": 1}) is None
    assert validation.supply_objective({"filled": 4, "slots": 12, "hits": 3}) == 0.75
    assert validation.supply_objective({"filled": 3, "slots": 12, "hits": 3}) is None


def test_pick_prefers_the_objective_then_volume_then_fewer_changes():
    current = {"a": 1, "b": 1}
    rows = [
        {"settings": {"a": 2, "b": 2}, "objective": 0.5, "hits": 4},
        {"settings": {"a": 1, "b": 2}, "objective": 0.5, "hits": 4},
        {"settings": {"a": 1, "b": 1}, "objective": 0.5, "hits": 3},
        {"settings": {"a": 3, "b": 3}, "objective": None, "hits": 9},
    ]
    assert validation.pick(rows, current, "hits")["settings"] == {"a": 1, "b": 2}
    with pytest.raises(ValueError, match="eligible"):
        validation.pick(rows[3:], current, "hits")


def test_frozen_settings_round_trip():
    settings = validation.payment_candidates()[-1]
    restored = validation.payment_settings_from(validation.jsonable(settings.__dict__))
    assert restored == settings
    candidate = validation.supply_candidates()[-1]
    assert validation.supply_candidate_from(candidate.describe()) == candidate


def test_forecast_months_include_a_partial_last_month():
    months = validation.forecast_month_starts(date(2026, 10, 1), END)
    assert months == [date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)]


def test_tuning_never_reads_after_the_split(writer, small_grids):
    history(writer, date(2026, 9, 30))
    history_end = date(2026, 9, 30)
    before = validation.tune(writer.load(), REFERENCE, date(2026, 7, 1), date(2026, 10, 1))
    # Later entries, also ones dated inside the tuning period, must not change the choice.
    writer.spend("2026-09-29T10:00:00+02:00", 999, category="wellness")
    receipt = writer.receipt("2026-10-02T10:00:00+02:00")
    writer.spend("2026-09-28T10:00:00+02:00", 500, receipt_id=receipt)
    history(writer, first=history_end + timedelta(days=1))
    after = validation.tune(writer.load(), REFERENCE, date(2026, 7, 1), date(2026, 10, 1))
    assert before == after
    assert after["period"]["last"] == date(2026, 9, 30)
    assert len(after["payments"]["rows"]) == 2
    assert len(after["supplies"]["rows"]) == 2


def test_evaluation_scores_tuned_current_and_baselines(writer, small_grids):
    history(writer)
    ledger = writer.load()
    tuning = validation.tune(ledger, REFERENCE, date(2026, 7, 1), date(2026, 10, 1))
    result = validation.evaluate(
        ledger,
        REFERENCE,
        date(2026, 10, 1),
        END,
        validation.frozen_choice(tuning),
    )
    assert set(result["payments"]) == {"tuned", "current", "any_two_months"}
    assert set(result["supplies"]) == {"tuned", "current", "interval", "frequency"}
    current = result["payments"]["current"]
    assert (current["forecast_months"], current["matched"], current["false_warnings"]) == (3, 3, 0)
    interval = result["supplies"]["interval"]
    assert interval["slots"] == 3 * len(validation.window_starts(date(2026, 10, 1), END))
    # The rule arm is graded exactly as the server ranks: usual-gap score, default settings.
    windows, purchases = validation.supply_windows(ledger, REFERENCE, date(2026, 10, 1), None)
    production = validation.score_supply_choice(
        windows,
        purchases,
        lambda _: supplies.interval_score,
        supplies.DEFAULT_SETTINGS,
    )
    assert interval == production


def test_rolling_tunes_each_fold_on_its_past(writer, small_grids, monkeypatch):
    history(writer)
    seen = []
    tune = validation.tune

    def spy(ledger, reference, first, split, hints=None):
        seen.append(split)
        return tune(ledger, reference, first, split, hints)

    monkeypatch.setattr(validation, "tune", spy)
    origins = [date(2026, 10, 1), date(2026, 11, 1)]
    folds = validation.rolling(writer.load(), REFERENCE, date(2026, 7, 1), origins, END)
    assert seen == origins
    periods = [(f["result"]["period"]["first"], f["result"]["period"]["last"]) for f in folds]
    assert periods == [(date(2026, 10, 1), date(2026, 10, 31)), (date(2026, 11, 1), END)]


def test_command_line_writes_private_reports_and_keeps_the_split(writer, tmp_path, small_grids):
    history(writer)
    writer.con.commit()
    reference = tmp_path / "reference.json"
    reference.write_text(
        json.dumps({"products": dict(REFERENCE.products), "calendar": ["category:internet"]}),
    )
    common = ["--snapshot", str(tmp_path / "ledger.db"), "--reference", str(reference)]
    tuning = tmp_path / "tuning.json"
    args = validation.parser().parse_args(
        [
            "tune",
            *common,
            "--report",
            str(tuning),
            "--first",
            "2026-07-01",
            "--split",
            "2026-10-01",
        ],
    )
    validation.run_tune(args)
    assert "Tuning period 2026-07-01 to 2026-09-30" in tuning.with_suffix(".md").read_text()
    with pytest.raises(FileExistsError):
        validation.run_tune(args)
    held_out = ["--tuning", str(tuning), "--end", str(END)]
    wrong = validation.parser().parse_args(
        [
            "evaluate",
            *common,
            "--report",
            str(tmp_path / "x.json"),
            "--split",
            "2026-11-01",
            *held_out,
        ],
    )
    with pytest.raises(ValueError, match="tuning period ended"):
        validation.run_evaluate(wrong)
    report = tmp_path / "held-out.json"
    args = validation.parser().parse_args(
        ["evaluate", *common, "--report", str(report), "--split", "2026-10-01", *held_out],
    )
    validation.run_evaluate(args)
    text = report.with_suffix(".md").read_text()
    assert "Held-out period 2026-10-01 to 2026-12-19" in text
    assert "milk" not in text
    assert {path.stat().st_mode & 0o777 for path in (report, report.with_suffix(".md"))} == {0o600}
    assert json.loads(report.read_text())["evaluation"]["payments"]["tuned"]["forecast_months"] == 3


def test_current_settings_are_the_code_defaults():
    model = validation.current_supplies()
    assert (model.settings, model.regularisation) == (MODEL_SETTINGS, REGULARISATION)
    assert validation.current_payments()["main_months"] == payments.DEFAULT_SETTINGS.main_months
