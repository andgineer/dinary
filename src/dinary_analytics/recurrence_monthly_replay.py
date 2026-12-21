"""Replay payment detection on imported monthly history, one forecast month at a time.

Imported rows are monthly totals per category and comment: they carry no day and no receipt
items. They test only the month-level part of payment detection: which patterns recur, the
amount ratio, the matched share, support months and missed-cycle limits. Each row becomes an
entry on a fixed day, so the day tolerance never decides a match.

Use `python -m dinary_analytics.recurrence_monthly_replay --help` for the command line.
"""

import argparse
import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal
from itertools import product
from pathlib import Path
from typing import Any

from dinary.recurrence.evidence import (
    Evidence,
    ProductGroup,
    RecurrenceType,
    group_evidence,
    normalize_description,
)
from dinary.recurrence.matching import day_in_month, month_index
from dinary.recurrence.payments import (
    DEFAULT_SETTINGS,
    Coverage,
    PaymentSettings,
    Tier,
    learn_patterns,
    reconcile,
)
from dinary_analytics.receipt_replay_run import _open_snapshot
from dinary_analytics.recurrence_replay import load_hints
from dinary_analytics.recurrence_replay_folds import (
    RULE,
    compare,
    distribution,
    pooled_payments,
    without_groups,
)
from dinary_analytics.recurrence_replay_payments import Hints
from dinary_analytics.recurrence_replay_run import _digest, _table, write_private
from dinary_analytics.recurrence_replay_validation import changes as setting_changes
from dinary_analytics.recurrence_replay_validation import jsonable, pick

ENTRY_DAY = 15
JUDGED_MONTHS = 12
REGULAR_NEIGHBOURS = 4
NEIGHBOUR_SPAN = 3
FALSE_WARNING_COST = 2

GRID: dict[str, tuple] = {
    "main_months": (2, 3, 4, 5, 6),
    "main_matched_share": (0.0, 0.5, 0.6, 0.75, 0.9),
    "max_amount_ratio": (Decimal("1.10"), Decimal("1.20"), Decimal("1.30"), Decimal("1.50")),
    # No missed cycle at all would make Worth checking impossible.
    "main_missed_cycles": (1, 2),
}

_IMPORTS = """
SELECT e.id, e.datetime, e.amount_original, e.currency_original, e.comment,
       COALESCE(c.code, c.name) AS category
  FROM expenses e
  JOIN categories c ON c.id = e.category_id
 WHERE e.client_expense_id IS NULL AND e.amount_original > 0
 ORDER BY e.id
"""

Regular = Mapping[tuple[str, str], Mapping[int, set[int]]]


def load_monthly(con: sqlite3.Connection) -> list[Evidence]:
    """Read imported rows as one entry each on a fixed day of their month."""
    entries = []
    for row in con.execute(_IMPORTS):
        moment = date.fromisoformat(str(row["datetime"])[:10])
        entries.append(
            Evidence(
                row["id"],
                moment.replace(day=ENTRY_DAY),
                Decimal(str(row["amount_original"])),
                row["currency_original"],
                row["category"],
                normalize_description(row["comment"]),
            ),
        )
    return entries


@dataclass(frozen=True)
class MonthForecast:
    month: int
    group: str
    tier: Tier
    calendar: bool
    outcome: str
    entry_id: int | None


def name_key(entry: Evidence) -> tuple[str, str]:
    return entry.category, entry.name


def warning_outcome(months: set[int], month: int, last_month: int) -> str:
    """Judge a warning within twelve months, so tuning never reads past its fold."""
    if any(month < later <= month + JUDGED_MONTHS for later in months):
        return "false_warning"
    return "ended" if month + JUDGED_MONTHS <= last_month else "unresolved"


def forecast_month(
    groups: Sequence[ProductGroup],
    month: int,
    settings: PaymentSettings,
    last_month: int,
) -> list[MonthForecast]:
    """Learn at the end of the previous month and check every pattern at the end of this one."""
    cutoff = day_in_month(month - 1, 31)
    month_end = day_in_month(month, 31)
    first = month - 1 - settings.lookback_months
    forecasts = []
    for group in groups:
        window = [e for e in group.evidence if first <= month_index(e.day) <= month]
        learned = [e for e in window if e.day <= cutoff]
        if len(learned) < settings.prefill_months:
            continue
        seen = {month_index(entry.day) for entry in group.evidence}
        for pattern in learn_patterns(learned, cutoff, group.type, settings):
            if any(match.occurrence.month == month for match in pattern.matches):
                continue
            (now,) = reconcile([pattern.target], window, month_end)
            if now.coverage is Coverage.RECORDED:
                outcome = "matched"
            elif now.coverage is Coverage.AMBIGUOUS:
                outcome = "review"
            else:
                outcome = warning_outcome(seen, month, last_month)
            forecasts.append(
                MonthForecast(
                    month,
                    group.key,
                    pattern.tier,
                    group.type is RecurrenceType.CALENDAR,
                    outcome,
                    now.entry.expense_id if now.entry else None,
                ),
            )
    return forecasts


def regular_months(entries: Iterable[Evidence]) -> dict[tuple[str, str], dict[int, set[int]]]:
    """Find name-months whose neighbours mostly have an entry too, with their expense ids."""
    by_name: dict[tuple[str, str], dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for entry in entries:
        by_name[name_key(entry)][month_index(entry.day)].add(entry.expense_id)
    regular: dict[tuple[str, str], dict[int, set[int]]] = {}
    for key, months in by_name.items():
        found = {
            month: ids
            for month, ids in months.items()
            if sum(
                month + offset in months
                for offset in range(-NEIGHBOUR_SPAN, NEIGHBOUR_SPAN + 1)
                if offset
            )
            >= REGULAR_NEIGHBOURS
        }
        if found:
            regular[key] = found
    return regular


def objective(score: Mapping[str, int]) -> float | None:
    if score["forecasts"] < max(score["forecast_months"], 1):
        return None
    net = score["matched"] - FALSE_WARNING_COST * score["false_warnings"]
    return round(net / score["forecasts"], 4)


def score_months(
    forecasts: Sequence[MonthForecast],
    months: Sequence[int],
    regular: Regular | None = None,
    *,
    tier: Tier = Tier.MAIN,
    calendar_only: bool = False,
) -> dict:
    """Score one tier's forecasts over some months by the declared objective."""
    wanted = set(months)
    chosen = [
        f
        for f in forecasts
        if f.month in wanted and f.tier is tier and (f.calendar or not calendar_only)
    ]
    outcomes: dict[str, int] = defaultdict(int)
    for forecast in chosen:
        outcomes[forecast.outcome] += 1
    score = {
        "forecast_months": len(wanted),
        "forecasts": len(chosen) - outcomes["unresolved"],
        "matched": outcomes["matched"],
        "review": outcomes["review"],
        "false_warnings": outcomes["false_warning"],
        "ended": outcomes["ended"],
        "unresolved": outcomes["unresolved"],
    }
    if regular is not None:
        taken = {f.entry_id for f in chosen if f.outcome == "matched"}
        due = [ids for by_month in regular.values() for m, ids in by_month.items() if m in wanted]
        score["regular_months"] = len(due)
        score["missed_months"] = sum(ids.isdisjoint(taken) for ids in due)
    return score | {"objective": objective(score)}


def candidates() -> list[PaymentSettings]:
    return [
        replace(DEFAULT_SETTINGS, **dict(zip(GRID, values, strict=True)))
        for values in product(*GRID.values())
    ]


def one_at_a_time() -> dict[str, PaymentSettings]:
    """Name each single change from the defaults that the grid contains."""
    named = {}
    for name, values in GRID.items():
        for value in values:
            if value != getattr(DEFAULT_SETTINGS, name):
                named[f"{name}={value}"] = replace(DEFAULT_SETTINGS, **{name: value})
    return named


def forecasts_by_setting(
    groups: Sequence[ProductGroup],
    months: Sequence[int],
    settings: Iterable[PaymentSettings],
    last_month: int,
) -> dict[PaymentSettings, list[MonthForecast]]:
    return {
        chosen: [f for month in months for f in forecast_month(groups, month, chosen, last_month)]
        for chosen in settings
    }


def tuning_months(months: Sequence[int], fold_year: int) -> list[int]:
    """Keep months whose warnings were judged before the fold year began."""
    return [m for m in months if m + JUDGED_MONTHS < fold_year * 12]


def _tuned(
    results: Mapping[PaymentSettings, Sequence[MonthForecast]],
    months: Sequence[int],
) -> tuple[PaymentSettings, dict]:
    current = jsonable(asdict(DEFAULT_SETTINGS))
    rows = [
        {"settings": jsonable(asdict(chosen)), "chosen": chosen} | score_months(forecasts, months)
        for chosen, forecasts in results.items()
    ]
    if all(row["objective"] is None for row in rows):
        return DEFAULT_SETTINGS, {"no_judged_months": True}
    best = pick(rows, current, "matched")
    return best["chosen"], setting_changes(best["settings"], current)


def rolling_years(
    results: Mapping[PaymentSettings, Sequence[MonthForecast]],
    months: Sequence[int],
    years: Sequence[int],
    regular: Regular,
) -> list[dict]:
    """Tune on the judged months before each year and grade the year itself."""
    folds = []
    for year in years:
        tuned, chosen = _tuned(results, tuning_months(months, year))
        graded = [m for m in months if m // 12 == year]
        arms = {
            "current": score_months(results[DEFAULT_SETTINGS], graded, regular),
            "tuned": score_months(results[tuned], graded, regular),
        }
        arms |= {
            name: score_months(results[setting], graded, regular)
            for name, setting in one_at_a_time().items()
            if setting in results
        }
        folds.append(
            {
                "origin": f"{year}-01-01",
                "chosen": chosen,
                "arms": arms,
                "calendar": score_months(results[DEFAULT_SETTINGS], graded, calendar_only=True),
                "tiers": {
                    tier.name.lower(): score_months(results[DEFAULT_SETTINGS], graded, tier=tier)
                    for tier in (Tier.DISCOVER, Tier.PREFILL)
                },
            },
        )
    return folds


def split_result(
    results: Mapping[PaymentSettings, Sequence[MonthForecast]],
    months: Sequence[int],
    split_year: int,
    regular: Regular,
) -> dict:
    """Tune once on the early years and grade the later years as one block."""
    tuned, chosen = _tuned(results, tuning_months(months, split_year))
    graded = [m for m in months if m >= split_year * 12]
    return {
        "chosen": chosen,
        "current": score_months(results[DEFAULT_SETTINGS], graded, regular),
        "tuned": score_months(results[tuned], graded, regular),
    }


def resumptions(
    entries: Iterable[Evidence],
    forecasts: Sequence[MonthForecast],
    min_gap: int = 2,
) -> dict:
    """Follow covered names that stopped for a while and came back, until covered again."""
    by_name: dict[tuple[str, str], set[int]] = defaultdict(set)
    owner: dict[int, tuple[str, str]] = {}
    for entry in entries:
        by_name[name_key(entry)].add(month_index(entry.day))
        owner[entry.expense_id] = name_key(entry)
    covered: dict[tuple[str, str], set[int]] = defaultdict(set)
    for forecast in forecasts:
        if forecast.tier is Tier.MAIN and forecast.outcome == "matched" and forecast.entry_id:
            covered[owner[forecast.entry_id]].add(forecast.month)
    delays, never = [], 0
    for name, months in by_name.items():
        ordered = sorted(months)
        for before, after in zip(ordered, ordered[1:], strict=False):
            if after - before - 1 < min_gap or before not in covered[name]:
                continue
            later = [m for m in sorted(covered[name]) if m >= after]
            if later:
                delays.append(later[0] - after)
            else:
                never += 1
    delays.sort()
    return {
        "resumed_after_a_covered_month": len(delays) + never,
        "covered_again": len(delays),
        "never_covered_again": never,
        "median_months_to_cover": delays[len(delays) // 2] if delays else None,
    }


def replay_arm(
    entries: Sequence[Evidence],
    hints: Hints | None,
    months: Sequence[int],
    years: Sequence[int],
    split_year: int,
    settings: Iterable[PaymentSettings],
) -> dict:
    groups = group_evidence(entries, hints)
    last_month = max(month_index(entry.day) for entry in entries)
    regular = regular_months(entries)
    results = forecasts_by_setting(groups, months, settings, last_month)
    return {
        "groups": len(groups),
        "calendar_groups": sum(g.type is RecurrenceType.CALENDAR for g in groups),
        "folds": rolling_years(results, months, years, regular),
        "split": split_result(results, months, split_year, regular),
        "resumptions": resumptions(entries, results[DEFAULT_SETTINGS]),
    }


CROSS_ARMS = (("names", "llm"),)


def summarize(arms: Mapping[str, Mapping[str, Any]]) -> dict:
    """Apply the declared rule to every alternative of each arm and between arms."""

    def scores(arm_name: str, name: str) -> list[dict]:
        return [fold["arms"][name] for fold in arms[arm_name]["folds"]]

    rows = [
        {"challenger": f"{arm_name}/{name}", "default": f"{arm_name}/current"}
        | compare(scores(arm_name, name), scores(arm_name, "current"), pooled_payments)
        for arm_name, result in arms.items()
        for name in result["folds"][0]["arms"]
        if name != "current"
    ]
    rows += [
        {"challenger": f"{x}/current", "default": f"{d}/current"}
        | compare(scores(x, "current"), scores(d, "current"), pooled_payments)
        for x, d in CROSS_ARMS
        if x in arms and d in arms
    ]
    spread = {
        f"{arm_name}/{name}": distribution(scores(arm_name, name))
        for arm_name in arms
        for name in ("current", "tuned")
    }
    return {"arms": spread, "comparisons": rows}


def _cells(score: Mapping[str, Any]) -> str:
    return (
        f"{score['matched']}/{score['forecasts']} f{score['false_warnings']} ({score['objective']})"
    )


def render(report: Mapping[str, Any]) -> str:
    """Counts and rates only; no name, comment or amount reaches a report."""
    lines = ["# Payments on imported monthly history", "", f"Rule: {RULE}", ""]
    lines += [f"- {line}" for line in report["limits"]] + [""]
    keys = ("challenger", "default", "wins", "losses", "ties", "p_value", "pooled")
    lines += _table(
        [
            "Challenger",
            "Default",
            "Wins",
            "Losses",
            "Ties",
            "p",
            "Pooled",
            "Pooled default",
            "Replaces",
        ],
        [
            [*(c[k] for k in keys), c["pooled_default"], c["replaces_default"]]
            for c in report["summary"]["comparisons"]
        ],
    )
    lines += _table(
        ["Arm", "Eligible", "Median", "Worst", "Best"],
        [
            [name, d["eligible"], d.get("median"), d.get("worst"), d.get("best")]
            for name, d in report["summary"]["arms"].items()
        ],
    )
    head = ["Matched/forecasts", "False", "Ended", "Review", "Missed/regular", "Objective"]
    for name, result in report["arms"].items():
        split = result["split"]
        lines += [
            f"## {name}",
            "",
            f"Groups {result['groups']}, calendar {result['calendar_groups']}. "
            f"Split before {report['split_year']} chose {split['chosen']}.",
            "",
        ]
        lines += _table(
            ["Arm", *head],
            [
                [
                    arm_name,
                    f"{s['matched']}/{s['forecasts']}",
                    s["false_warnings"],
                    s["ended"],
                    s["review"],
                    f"{s['missed_months']}/{s['regular_months']}",
                    s["objective"],
                ]
                for arm_name, s in ((k, split[k]) for k in ("current", "tuned"))
            ],
        )
        lines += [f"Resumptions: {result['resumptions']}", ""]
        lines += _table(
            [
                "Year",
                "Chosen",
                "Current",
                "Tuned",
                "Calendar only",
                "Discover tier",
                "Prefill tier",
            ],
            [
                [
                    fold["origin"][:4],
                    fold["chosen"],
                    _cells(fold["arms"]["current"]),
                    _cells(fold["arms"]["tuned"]),
                    _cells(fold["calendar"]),
                    _cells(fold["tiers"]["discover"]),
                    _cells(fold["tiers"]["prefill"]),
                ]
                for fold in result["folds"]
            ],
        )
    return "\n".join(lines)


LIMITS = (
    "Imported rows are monthly totals per category and comment, dated the first of the month. "
    "They cannot test the day tolerance, due dates, grace periods, warning timing within a "
    "month, recording delays or supplies.",
    "Each row is placed on the 15th, so the day tolerance never decides a match.",
    "There is no ground truth for a real recurring payment. A forecast is right when the "
    "production matching finds an entry of the group in the forecast month. A warning is false "
    "when the group has an entry within the next twelve months and true when it has none.",
)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    for key in ("snapshot", "report"):
        result.add_argument(f"--{key}", required=True, type=Path)
    result.add_argument("--hints", type=Path, help="Cached product groups and types")
    result.add_argument("--first-month", required=True, type=date.fromisoformat)
    result.add_argument("--last-month", required=True, type=date.fromisoformat)
    result.add_argument("--first-year", required=True, type=int)
    result.add_argument("--split-year", required=True, type=int)
    result.add_argument("--joint-grid", action="store_true", help="Tune over the whole grid")
    return result


def main() -> None:
    args = parser().parse_args()
    for output in (args.report, args.report.with_suffix(".md")):
        if output.exists():
            raise FileExistsError(output)
    with closing(_open_snapshot(args.snapshot)) as con:
        entries = load_monthly(con)
    months = list(range(month_index(args.first_month), month_index(args.last_month) + 1))
    years = list(range(args.first_year, args.last_month.year + 1))
    settings = [DEFAULT_SETTINGS, *one_at_a_time().values()]
    if args.joint_grid:
        settings = list(dict.fromkeys([*settings, *candidates()]))
    arm_hints: dict[str, Hints | None] = {"names": None}
    if args.hints:
        hints = load_hints(args.hints)
        arm_hints = {"names": without_groups(hints), "llm": hints}
    arms = {
        name: replay_arm(entries, hints, months, years, args.split_year, settings)
        for name, hints in arm_hints.items()
    }
    report = {
        "limits": LIMITS,
        "split_year": args.split_year,
        "protocol": {
            "snapshot_sha256": _digest(args.snapshot),
            "hints_sha256": _digest(args.hints) if args.hints else None,
            "entries": len(entries),
            "months": [args.first_month, args.last_month],
            "grid": {name: [str(v) for v in values] for name, values in GRID.items()},
            "joint_grid": args.joint_grid,
        },
        "arms": arms,
        "summary": summarize(arms),
    }
    write_private(args.report, json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
    write_private(args.report.with_suffix(".md"), render(report))


if __name__ == "__main__":
    main()
