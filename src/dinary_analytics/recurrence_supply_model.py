"""A learned replenishment model, kept only to be graded against the usual-gap rule."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from statistics import fmean, median, pstdev

from sklearn.linear_model import LogisticRegression

from dinary.recurrence.supplies import (
    DEFAULT_SETTINGS,
    HORIZON_DAYS,
    Purchase,
    Scorer,
    SupplyHistory,
    SupplySettings,
    purchase_gaps,
)

REGULARISATION = 0.1
MODEL_SETTINGS = replace(DEFAULT_SETTINGS, max_idle_days=30, min_score=0.65)
FEATURES = (
    "log_elapsed",
    "elapsed_to_typical_gap",
    "elapsed_to_recent_gap",
    "gap_variability",
    "recent_frequency",
    "weekday_share",
    "log_relative_quantity",
    *(f"starts_on_weekday_{weekday}" for weekday in range(7)),
)
_MIN_EXAMPLES_PER_OUTCOME = 20


def relative_quantity(purchases: Sequence[Purchase]) -> float:
    """Compare the last quantity with earlier ones in the same unit, or return 1 if unknown."""
    last = purchases[-1].measure
    if last is None:
        return 1.0
    earlier = [
        purchase.measure.value
        for purchase in purchases[:-1]
        if purchase.measure is not None and purchase.measure.unit == last.unit
    ]
    return float(last.value / median(earlier)) if earlier else 1.0


def _recent_rate(days: Sequence[date], today: date, period: int = 28) -> float:
    start = today - timedelta(days=period)
    return sum(start <= day < today for day in days) / period


def supply_features(history: SupplyHistory, today: date) -> list[float]:
    """Describe a history that ends before today, in the order given by FEATURES."""
    days = history.days
    gaps = purchase_gaps(days)
    elapsed = (today - days[-1]).days
    typical = median(gaps)
    window = {(today + timedelta(days=offset)).weekday() for offset in range(HORIZON_DAYS)}
    return [
        math.log(elapsed),
        elapsed / typical,
        elapsed / median(gaps[-3:]),
        pstdev(gaps) / typical,
        _recent_rate(days, today),
        sum(day.weekday() in window for day in days) / len(days),
        math.log(relative_quantity(history.purchases)),
        *(float(today.weekday() == weekday) for weekday in range(7)),
    ]


def frequency_score(history: SupplyHistory, today: date) -> float:
    """Assume purchases fall independently at the rate of the last four weeks."""
    return 1 - (1 - _recent_rate(history.days, today)) ** HORIZON_DAYS


def training_rows(
    histories: Iterable[SupplyHistory],
    today: date,
    settings: SupplySettings = MODEL_SETTINGS,
) -> tuple[list[list[float]], list[int]]:
    """Build one example per product and day, using only windows that ended before today."""
    rows, outcomes = [], []
    last_start = today - timedelta(days=HORIZON_DAYS)
    oldest = today - timedelta(days=settings.history_days)
    for complete in histories:
        recent = tuple(p for p in complete.purchases if p.day >= oldest)
        history = SupplyHistory(complete.key, recent)
        days = history.days
        bought = set(days)
        for count in range(settings.min_purchase_days, len(days) + 1):
            known = SupplyHistory(history.key, history.purchases[:count])
            following = days[count] if count < len(days) else last_start
            stop = min(following, last_start, days[count - 1] + timedelta(settings.max_idle_days))
            start = days[count - 1] + timedelta(days=1)
            for offset in range((stop - start).days + 1):
                day = start + timedelta(days=offset)
                rows.append(supply_features(known, day))
                outcomes.append(
                    int(any(day + timedelta(days=n) in bought for n in range(HORIZON_DAYS))),
                )
    return rows, outcomes


@dataclass(frozen=True)
class SupplyModel:
    means: tuple[float, ...]
    scales: tuple[float, ...]
    coefficients: tuple[float, ...]
    intercept: float
    examples: int
    purchases: int
    trained_before: date

    def score(self, history: SupplyHistory, today: date) -> float:
        values = supply_features(history, today)
        logit = self.intercept + sum(
            weight * (value - mean) / scale
            for weight, value, mean, scale in zip(
                self.coefficients,
                values,
                self.means,
                self.scales,
                strict=True,
            )
        )
        # Both forms are equal; each avoids overflow on its own side of zero.
        if logit >= 0:
            return 1 / (1 + math.exp(-logit))
        return math.exp(logit) / (1 + math.exp(logit))


def fit(
    histories: list[SupplyHistory],
    today: date,
    settings: SupplySettings = MODEL_SETTINGS,
    regularisation: float = REGULARISATION,
) -> SupplyModel | None:
    """Fit on windows that ended before today, or return None when evidence is too sparse."""
    rows, outcomes = training_rows(histories, today, settings)
    bought = sum(outcomes)
    if min(bought, len(outcomes) - bought) < _MIN_EXAMPLES_PER_OUTCOME:
        return None
    columns = list(zip(*rows, strict=True))
    means = [fmean(column) for column in columns]
    scales = [pstdev(column) or 1.0 for column in columns]
    scaled = [
        [(value - mean) / scale for value, mean, scale in zip(row, means, scales, strict=True)]
        for row in rows
    ]
    # The stubs bundled with pyrefly predate `alpha`, which scikit-learn 1.10 uses instead of C.
    model = LogisticRegression(alpha=1 / regularisation, max_iter=1000)  # pyrefly: ignore[unexpected-keyword]
    model.fit(scaled, outcomes)
    return SupplyModel(
        means=tuple(means),
        scales=tuple(scales),
        coefficients=tuple(model.coef_[0].tolist()),
        intercept=float(model.intercept_[0]),
        examples=len(rows),
        purchases=bought,
        trained_before=today,
    )


def model_score(model: SupplyModel | None) -> Scorer:
    """Score with the model, or with the recent purchase rate when it could not be fitted."""
    return model.score if model else frequency_score
