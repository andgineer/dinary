import warnings
from datetime import date, timedelta
from decimal import Decimal

import pytest

from dinary.recurrence.evidence import Measure
from dinary.recurrence.supplies import Purchase, SupplyHistory
from dinary_analytics.recurrence_supply_model import (
    FEATURES,
    MODEL_SETTINGS,
    SupplyModel,
    fit,
    frequency_score,
    model_score,
    relative_quantity,
    supply_features,
    training_rows,
)


def history(start, gaps, key="milk", quantities=None):
    days = [date.fromisoformat(start)]
    for gap in gaps:
        days.append(days[-1] + timedelta(days=gap))
    measures = [Measure(Decimal(str(q)), "kg") for q in quantities] if quantities else None
    return SupplyHistory(
        key,
        tuple(
            Purchase(day, (), measures[n] if measures else None, ()) for n, day in enumerate(days)
        ),
    )


def after(supply, days):
    return supply.last.day + timedelta(days=days)


def test_relative_quantity_uses_the_median_of_earlier_purchases():
    supply = history("2026-01-01", [1, 1, 1], quantities=(1, 2, 9, 4))
    assert relative_quantity(supply.purchases) == 2
    assert relative_quantity(history("2026-01-01", [1]).purchases) == 1


def test_features_describe_the_day():
    supply = history("2026-01-01", [4, 4, 4, 8])
    features = dict(zip(FEATURES, supply_features(supply, after(supply, 4)), strict=True))
    assert features["elapsed_to_typical_gap"] == 1
    assert features["elapsed_to_recent_gap"] == 1
    assert features["recent_frequency"] == pytest.approx(5 / 28)
    assert sum(value for name, value in features.items() if name.startswith("starts_on")) == 1


def test_training_uses_only_windows_that_already_ended():
    supply = history("2026-01-01", [4] * 5)
    today = after(supply, 5)
    rows, outcomes = training_rows([supply], today)
    # Known after the fifth purchase: four days up to the sixth, then two with a whole window.
    assert len(rows) == 6
    assert outcomes == [0, 1, 1, 1, 0, 0]
    assert training_rows([supply], after(supply, 3))[0] == rows[:4]


def test_training_stops_when_a_product_goes_idle():
    supply = history("2026-01-01", [4] * 4)
    rows, outcomes = training_rows([supply], after(supply, 300))
    assert (len(rows), sum(outcomes)) == (MODEL_SETTINGS.max_idle_days, 0)


def test_training_history_is_bounded():
    supply = history("2016-01-01", [4] * 900)
    rows, _ = training_rows([supply], after(supply, 4))
    assert len(rows) < 730


def test_frequency_score_uses_the_last_four_weeks():
    supply = history("2026-01-01", [4] * 6)
    assert frequency_score(supply, after(supply, 1)) == pytest.approx(1 - 0.75**3)
    assert frequency_score(supply, after(supply, 60)) == 0


def test_fit_learns_a_regular_rhythm_without_warnings():
    supplies = [history("2026-01-01", [4] * 40, key=str(n)) for n in range(3)]
    today = after(supplies[0], 1)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        model = fit(supplies, today)
    assert model is not None
    assert model.trained_before == today
    assert model.score(supplies[0], after(supplies[0], 3)) > model.score(
        supplies[0],
        after(supplies[0], 1),
    )


def test_sparse_history_gives_no_model_and_the_rate_fallback():
    assert fit([history("2026-01-01", [4] * 5)], date(2026, 2, 1)) is None
    assert fit([], date(2026, 2, 1)) is None
    assert model_score(None) is frequency_score


def test_model_score_stays_finite_for_extreme_logits():
    size = len(FEATURES)
    zeros, ones = (0.0,) * size, (1.0,) * size
    supply = history("2026-01-01", [4] * 6)
    huge = SupplyModel(zeros, ones, zeros, 1000.0, 1, 1, date(2026, 1, 1))
    tiny = SupplyModel(zeros, ones, zeros, -1000.0, 1, 1, date(2026, 1, 1))
    assert model_score(huge)(supply, after(supply, 2)) == 1
    assert model_score(tiny)(supply, after(supply, 2)) == 0
