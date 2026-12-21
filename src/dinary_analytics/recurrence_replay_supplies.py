"""Score shopping suggestions on non-overlapping windows against later purchases."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

from dinary.recurrence.evidence import DescriptionKey, Evidence, ProductHint, group_evidence
from dinary.recurrence.overview import review_groups
from dinary.recurrence.supplies import (
    DEFAULT_SETTINGS,
    HORIZON_DAYS,
    Scorer,
    Stability,
    Suggestion,
    SupplyHistory,
    SupplyRanking,
    SupplySettings,
    interval_score,
    rank_supplies,
    score_supplies,
)
from dinary_analytics.recurrence_replay import Ledger, Reference
from dinary_analytics.recurrence_supply_model import (
    MODEL_SETTINGS,
    SupplyModel,
    fit,
    frequency_score,
    model_score,
)

Hints = Mapping[DescriptionKey, ProductHint]
Fit = Callable[[list[SupplyHistory], date], SupplyModel | None]

_GAP_FOLLOW_UP_DAYS = 14


@dataclass(frozen=True)
class Window:
    start: date
    histories: tuple[SupplyHistory, ...]
    products: dict[str, str]
    model: SupplyModel | None


@dataclass
class Tally:
    """Count suggestions. A second suggestion for one product never counts as another hit."""

    windows: int = 0
    slots: int = 0
    quiet_windows: int = 0
    filled: int = 0
    hits: int = 0
    duplicates: int = 0
    products: set[str] = field(default_factory=set)
    details: list[dict] = field(default_factory=list)

    def add(self, start: date, suggested: list[str], bought: set[str], slots: int) -> None:
        distinct = set(suggested)
        self.windows += 1
        self.slots += slots
        self.quiet_windows += not suggested
        self.filled += len(suggested)
        self.hits += len(distinct & bought)
        self.duplicates += len(suggested) - len(distinct)
        self.products |= distinct
        self.details.append(
            {"start": start, "suggested": suggested, "hits": sorted(distinct & bought)},
        )

    def summary(self) -> dict:
        return {
            "windows": self.windows,
            "quiet_windows": self.quiet_windows,
            "slots": self.slots,
            "filled": self.filled,
            "hits": self.hits,
            "hit_rate": round(self.hits / self.filled, 3) if self.filled else None,
            "duplicate_suggestions": self.duplicates,
            "distinct_products": len(self.products),
            "details": self.details,
        }


def prepare_windows(
    ledger: Ledger,
    reference: Reference,
    starts: Iterable[date],
    hints: Hints | None = None,
    fit_model: Fit = fit,
) -> list[Window]:
    """Freeze, for each window, the histories and the model known when it started."""
    windows = []
    for start in starts:
        known_day = start - timedelta(days=1)
        groups = group_evidence(ledger.evidence_at(ledger.end_of(known_day)), hints)
        histories = review_groups(groups, known_day).supplies
        latest = {group.key: reference.product(group.evidence[-1]) for group in groups}
        windows.append(Window(start, histories, latest, fit_model(list(histories), start)))
    return windows


def _bought(purchases: dict[date, set[str]], start: date, days: int) -> set[str]:
    return set().union(*(purchases[start + timedelta(days=n)] for n in range(days)))


def purchases_by_day(outcomes: Iterable[Evidence], reference: Reference) -> dict[date, set[str]]:
    purchases: dict[date, set[str]] = defaultdict(set)
    for entry in outcomes:
        purchases[entry.day].add(reference.product(entry))
    return purchases


def frequent_staples(purchases: dict[date, set[str]], before: date, count: int = 2) -> list[str]:
    """Pick the products bought on most days before the replay starts."""
    days = Counter(
        name
        for day, names in purchases.items()
        if day < before
        for name in names
        if not name.startswith("category:")
    )
    return [name for name, _ in days.most_common(count)]


Choice = Callable[[Window], list[Suggestion]]


def _ranked(
    scorer: Callable[[Window], Scorer],
    settings: SupplySettings = DEFAULT_SETTINGS,
) -> Choice:
    def choose(window: Window) -> list[Suggestion]:
        ranking = rank_supplies(window.histories, scorer(window), window.start, settings)
        return list(ranking.primary)

    return choose


def _staples_only(window: Window) -> list[Suggestion]:
    chosen = _ranked(_logistic, MODEL_SETTINGS)(window)
    return [s for s in chosen if s.stability is Stability.STAPLE]


def _by_score_alone(
    scorer: Callable[[Window], Scorer],
    settings: SupplySettings = DEFAULT_SETTINGS,
    min_score: float | None = None,
) -> Choice:
    if min_score is None:
        min_score = settings.min_score

    def choose(window: Window) -> list[Suggestion]:
        scored = score_supplies(window.histories, scorer(window), window.start, settings)
        likely = [s for s in scored if s.score >= min_score]
        return likely[: DEFAULT_SETTINGS.primary_slots]

    return choose


def _logistic(window: Window) -> Scorer:
    return model_score(window.model)


APPROACHES: dict[str, Choice] = {
    "logistic": _ranked(_logistic, MODEL_SETTINGS),
    "frequency": _ranked(lambda _: frequency_score),
    "interval": _ranked(lambda _: interval_score),
    "logistic_staples_only": _staples_only,
    "logistic_by_score_alone": _by_score_alone(_logistic, MODEL_SETTINGS),
    "frequency_by_score_alone": _by_score_alone(lambda _: frequency_score),
    "interval_by_score_alone": _by_score_alone(lambda _: interval_score),
    "logistic_filling_every_slot": _by_score_alone(_logistic, MODEL_SETTINGS, 0),
    "frequency_filling_every_slot": _by_score_alone(lambda _: frequency_score, min_score=0),
}


def compare_approaches(
    windows: list[Window],
    purchases: dict[date, set[str]],
    staples: Iterable[str],
) -> dict:
    """Score every approach on the same windows, candidates and later purchases."""
    excluded = set(staples)
    slots = DEFAULT_SETTINGS.primary_slots
    results = {}
    for name, choose in APPROACHES.items():
        overall, without_staples = Tally(), Tally()
        for window in windows:
            suggested = [window.products[s.history.key] for s in choose(window)]
            bought = _bought(purchases, window.start, HORIZON_DAYS)
            overall.add(window.start, suggested, bought, slots)
            others = [product for product in suggested if product not in excluded]
            free = slots - (len(suggested) - len(others))
            without_staples.add(window.start, others, bought, free)
        results[name] = {
            "all": overall.summary(),
            "without_two_most_frequent_staples": without_staples.summary(),
        }
    return results


def _rankings(windows: list[Window]) -> list[tuple[Window, SupplyRanking]]:
    return [
        (window, rank_supplies(window.histories, interval_score, window.start))
        for window in windows
    ]


def summarize_selection(windows: list[Window], purchases: dict[date, set[str]]) -> dict:
    """Count candidates that never earned a slot and score the secondary suggestions."""
    candidates, primary, secondary = set(), set(), set()
    tally = Tally()
    for window, ranking in _rankings(windows):
        scored = score_supplies(window.histories, interval_score, window.start)
        candidates |= {window.products[s.history.key] for s in scored}
        primary |= {window.products[s.history.key] for s in ranking.primary}
        suggested = [window.products[s.history.key] for s in ranking.secondary]
        secondary |= set(suggested)
        tally.add(
            window.start,
            suggested,
            _bought(purchases, window.start, HORIZON_DAYS),
            DEFAULT_SETTINGS.secondary_slots,
        )
    return {
        "candidate_products": len(candidates),
        "products_in_next_shopping": len(primary),
        "products_in_also_consider": len(secondary),
        "products_never_suggested": len(candidates - primary - secondary),
        "also_consider": tally.summary(),
    }


def follow_gaps(windows: list[Window], purchases: dict[date, set[str]], end: date) -> dict:
    """Follow each unusually long gap to a restock or to its disappearance."""
    runs: dict[tuple[str, date], list[tuple[date, bool]]] = defaultdict(list)
    for window, ranking in _rankings(windows):
        for gap in ranking.unusual_gaps:
            key = window.products[gap.history.key], gap.history.last.day
            runs[key].append((window.start, gap.prominent))
    episodes = []
    for (product, last_bought), sightings in sorted(runs.items()):
        first = sightings[0][0]
        known_days = min(_GAP_FOLLOW_UP_DAYS, (end - first).days + 1)
        restocked = product in _bought(purchases, first, known_days)
        episodes.append(
            {
                "product": product,
                "last_bought": last_bought,
                "first_shown": first,
                "windows_shown": len(sightings),
                "windows_prominent": sum(prominent for _, prominent in sightings),
                "followed_days": known_days,
                "restocked": restocked,
            },
        )
    complete = [e for e in episodes if e["followed_days"] == _GAP_FOLLOW_UP_DAYS]
    return {
        "episodes": len(episodes),
        "followed_for_14_days": len(complete),
        "restocked_within_14_days": sum(bool(e["restocked"]) for e in complete),
        "most_windows_shown": max((e["windows_shown"] for e in episodes), default=0),
        "details": episodes,
    }


def score_slow_supplies(
    windows: list[Window],
    purchases: dict[date, set[str]],
    end: date,
) -> dict:
    """Check whether slower supplies were bought within 14 days of their expected date."""
    horizon = DEFAULT_SETTINGS.slow_horizon_days
    checked: dict[tuple[str, date], dict] = {}
    for window, ranking in _rankings(windows):
        for slow in ranking.slower:
            closes = slow.expected + timedelta(days=horizon)
            key = window.products[slow.history.key], slow.history.last.day
            if closes > end or key in checked:
                continue
            opens = max(window.start, slow.expected - timedelta(days=horizon))
            days = (closes - opens).days + 1
            checked[key] = {
                "product": key[0],
                "expected": slow.expected,
                "bought": key[0] in _bought(purchases, opens, days),
            }
    return {
        "forecasts": len(checked),
        "matched": sum(row["bought"] for row in checked.values()),
        "details": list(checked.values()),
    }
