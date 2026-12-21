"""Grade recurrence settings over many rolling origins of the day-level ledger.

Every fold tunes only on history before its origin and is graded on the period that follows.
Use `python -m dinary_analytics.recurrence_replay_folds --help` for the command line.
"""

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, timedelta
from math import comb
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dinary.config import settings as app_settings
from dinary.recurrence import payments, supplies
from dinary.recurrence.evidence import DescriptionKey, ProductHint
from dinary.recurrence.matching import day_in_month, month_index
from dinary_analytics.receipt_replay_run import _open_snapshot
from dinary_analytics.recurrence_replay import Ledger, Reference, load_hints, load_ledger
from dinary_analytics.recurrence_replay import load_reference as read_reference
from dinary_analytics.recurrence_replay_payments import Hints
from dinary_analytics.recurrence_replay_run import _digest, _table, window_starts, write_private
from dinary_analytics.recurrence_replay_validation import (
    WindowScorer,
    current_supplies,
    jsonable,
    logistic,
    payment_candidates,
    pick,
    score_payments,
    score_supply_candidates,
    score_supply_choice,
    supply_candidate_from,
    supply_candidates,
    supply_windows,
    with_models,
)
from dinary_analytics.recurrence_replay_validation import changes as setting_changes
from dinary_analytics.recurrence_replay_validation import current_payments as payment_defaults
from dinary_analytics.recurrence_supply_model import frequency_score

MAJORITY = 2 / 3
SIGNIFICANCE = 0.05


def monthly_origins(first: date, last: date) -> list[date]:
    return [
        day_in_month(month, 1)
        for month in range(month_index(first), month_index(last) + 1)
        if first <= day_in_month(month, 1) <= last
    ]


def weekly_origins(first: date, last: date) -> list[date]:
    return [first + timedelta(weeks=n) for n in range((last - first).days // 7 + 1)]


def fold_ends(origins: Sequence[date], end: date) -> list[date]:
    return [
        origins[number + 1] - timedelta(days=1) if number + 1 < len(origins) else end
        for number in range(len(origins))
    ]


def sign_test(wins: int, losses: int) -> float:
    """Return the one-sided probability of at least this many wins if both arms were equal."""
    trials = wins + losses
    if not trials:
        return 1.0
    return sum(comb(trials, k) for k in range(wins, trials + 1)) / 2**trials


def without_groups(hints: Hints) -> dict[DescriptionKey, ProductHint]:
    """Keep the model's types and group by name, as when no product group is known."""
    return {key: replace(hint, group=None) for key, hint in hints.items()}


Pooled = Callable[[Sequence[Mapping[str, Any]]], float | None]


def pooled_payments(scores: Sequence[Mapping[str, Any]]) -> float | None:
    forecasts = sum(score["forecasts"] for score in scores)
    if not forecasts:
        return None
    net = sum(score["matched"] - 2 * score["false_warnings"] for score in scores)
    return round(net / forecasts, 4)


def pooled_supplies(scores: Sequence[Mapping[str, Any]]) -> float | None:
    filled = sum(score["filled"] for score in scores)
    return round(sum(score["hits"] for score in scores) / filled, 4) if filled else None


def compare(
    challenger: Sequence[Mapping[str, Any]],
    default: Sequence[Mapping[str, Any]],
    pooled: Pooled,
) -> dict:
    """Apply the declared rule: a clear majority of folds, a sign test and the pooled result."""
    pairs = [
        (x, d)
        for x, d in zip(challenger, default, strict=True)
        if x["objective"] is not None and d["objective"] is not None
    ]
    wins = sum(x["objective"] > d["objective"] for x, d in pairs)
    losses = sum(x["objective"] < d["objective"] for x, d in pairs)
    p_value = sign_test(wins, losses)
    pooled_x = pooled([x for x, _ in pairs])
    pooled_d = pooled([d for _, d in pairs])
    differ = wins + losses
    replaces = (
        differ > 0
        and wins >= MAJORITY * differ
        and p_value <= SIGNIFICANCE
        and pooled_x is not None
        and pooled_d is not None
        and pooled_x > pooled_d
    )
    return {
        "eligible_folds": len(pairs),
        "wins": wins,
        "losses": losses,
        "ties": len(pairs) - differ,
        "p_value": round(p_value, 4),
        "pooled": pooled_x,
        "pooled_default": pooled_d,
        "replaces_default": replaces,
    }


def distribution(scores: Sequence[Mapping[str, Any]]) -> dict:
    values = sorted(score["objective"] for score in scores if score["objective"] is not None)
    if not values:
        return {"eligible": 0}
    middle = len(values) // 2
    median = values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2
    return {
        "eligible": len(values),
        "median": round(median, 4),
        "worst": values[0],
        "best": values[-1],
    }


def payment_folds(
    ledger: Ledger,
    reference: Reference,
    first: date,
    origins: Sequence[date],
    end: date,
    hints: Hints | None,
) -> list[dict]:
    folds = []
    for origin, last in zip(origins, fold_ends(origins, end), strict=True):
        known = ledger.until(origin - timedelta(days=1))
        rows = [
            {"settings": jsonable(asdict(candidate))}
            | score_payments(known, reference, first, candidate, hints)
            for candidate in payment_candidates()
        ]
        chosen = pick(rows, payment_defaults(), "matched")
        tuned = replace(
            payments.DEFAULT_SETTINGS,
            **{
                name: type(getattr(payments.DEFAULT_SETTINGS, name))(value)
                for name, value in chosen["settings"].items()
            },
        )
        graded = ledger.until(last)
        folds.append(
            {
                "origin": origin,
                "last": last,
                "chosen": setting_changes(chosen["settings"], payment_defaults()),
                "arms": {
                    "current": score_payments(
                        graded,
                        reference,
                        origin,
                        payments.DEFAULT_SETTINGS,
                        hints,
                    ),
                    "tuned": score_payments(graded, reference, origin, tuned, hints),
                },
            },
        )
    return folds


def _graded_windows(
    ledger: Ledger,
    reference: Reference,
    origin: date,
    last: date,
    hints: Hints | None,
):
    graded = ledger.until(last)
    windows, purchases = supply_windows(graded, reference, origin, hints)
    return [w for w in windows if w.start in window_starts(origin, last)], purchases


def supply_folds(
    ledger: Ledger,
    reference: Reference,
    first: date,
    origins: Sequence[date],
    end: date,
    hints: Hints | None,
) -> list[dict]:
    folds = []
    for origin, last in zip(origins, fold_ends(origins, end), strict=True):
        known = ledger.until(origin - timedelta(days=1))
        rows = score_supply_candidates(known, reference, first, supply_candidates(), hints)
        chosen = pick(rows, current_supplies().describe(), "hits")
        tuned = supply_candidate_from(chosen["settings"])
        windows, purchases = _graded_windows(ledger, reference, origin, last, hints)
        production = supplies.DEFAULT_SETTINGS
        model = current_supplies()
        arms: dict[str, tuple[list, WindowScorer, supplies.SupplySettings]] = {
            "interval": (windows, lambda _: supplies.interval_score, production),
            "tuned": (with_models(windows, tuned), logistic, tuned.settings),
            "current_model": (with_models(windows, model), logistic, model.settings),
            "frequency": (windows, lambda _: frequency_score, production),
        }
        folds.append(
            {
                "origin": origin,
                "last": last,
                "chosen": setting_changes(chosen["settings"], model.describe()),
                "arms": {
                    name: score_supply_choice(arm_windows, purchases, scorer, chosen_settings)
                    for name, (arm_windows, scorer, chosen_settings) in arms.items()
                },
            },
        )
    return folds


def arm_scores(folds: Sequence[Mapping[str, Any]], arm: str) -> list[dict]:
    return [fold["arms"][arm] for fold in folds]


def summarize(
    runs: Mapping[str, Sequence[Mapping[str, Any]]],
    comparisons: Sequence[tuple[str, str, str, str]],
    pooled: Pooled,
) -> dict:
    """Describe every arm over the folds and apply the rule to each declared comparison.

    A comparison names the challenger's run and arm, then the default's run and arm.
    """
    arms = {
        f"{run}/{arm}": distribution(arm_scores(folds, arm))
        for run, folds in runs.items()
        for arm in folds[0]["arms"]
    }
    return {
        "arms": arms,
        "comparisons": [
            {"challenger": f"{x_run}/{x_arm}", "default": f"{d_run}/{d_arm}"}
            | compare(arm_scores(runs[x_run], x_arm), arm_scores(runs[d_run], d_arm), pooled)
            for x_run, x_arm, d_run, d_arm in comparisons
        ],
    }


def render(report: Mapping[str, Any]) -> str:
    """Counts and rates only; product names never reach a report."""
    summary = report["summary"]
    lines = [f"# Recurrence {report['kind']} over rolling origins", ""]
    lines += [f"Folds: {len(next(iter(report['runs'].values())))}. Rule: {report['rule']}", ""]
    lines += _table(
        ["Run/arm", "Eligible folds", "Median", "Worst", "Best"],
        [
            [name, d["eligible"], d.get("median"), d.get("worst"), d.get("best")]
            for name, d in summary["arms"].items()
        ],
    )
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
            [
                c["challenger"],
                c["default"],
                c["wins"],
                c["losses"],
                c["ties"],
                c["p_value"],
                c["pooled"],
                c["pooled_default"],
                c["replaces_default"],
            ]
            for c in summary["comparisons"]
        ],
    )
    for run, folds in report["runs"].items():
        lines += [f"## {run}", ""]
        header = ["Origin", *(arm for arm in folds[0]["arms"]), "Chosen"]
        lines += _table(header, [_fold_row(fold) for fold in folds])
    return "\n".join(lines)


def _fold_row(fold: Mapping[str, Any]) -> list:
    cells = []
    for score in fold["arms"].values():
        if "hits" in score:
            cells.append(f"{score['hits']}/{score['filled']} ({score['objective']})")
        else:
            cells.append(
                f"{score['matched']}/{score['forecasts']}, false {score['false_warnings']}"
                f" ({score['objective']})",
            )
    return [fold["origin"], *cells, fold.get("chosen", "")]


RULE = (
    "the challenger replaces the default only if it wins at least two thirds of the folds where "
    "the two differ, a one-sided sign test over them gives p <= 0.05, and the pooled objective "
    "also favours it."
)


def _hint_runs(args: argparse.Namespace) -> dict[str, Hints | None]:
    hints = load_hints(args.hints)
    return {"llm": hints, "names": without_groups(hints)}


def run_payments(args: argparse.Namespace, ledger: Ledger, reference: Reference) -> dict:
    origins = monthly_origins(args.first_origin, args.last_origin)
    runs = {
        name: payment_folds(ledger, reference, args.first, origins, args.end, hints)
        for name, hints in _hint_runs(args).items()
    }
    comparisons = [
        ("llm", "tuned", "llm", "current"),
        ("names", "tuned", "names", "current"),
        ("names", "current", "llm", "current"),
    ]
    return {"runs": runs, "summary": summarize(runs, comparisons, pooled_payments)}


def run_supplies(args: argparse.Namespace, ledger: Ledger, reference: Reference) -> dict:
    origins = weekly_origins(args.first_origin, args.last_origin)
    hint_runs = _hint_runs(args)
    runs = {
        "llm": supply_folds(ledger, reference, args.first, origins, args.end, hint_runs["llm"]),
        "names": supply_folds(ledger, reference, args.first, origins, args.end, hint_runs["names"]),
    }
    comparisons = [
        ("llm", arm, "llm", "interval") for arm in ("tuned", "current_model", "frequency")
    ]
    comparisons += [
        ("names", arm, "names", "interval") for arm in ("tuned", "current_model", "frequency")
    ]
    comparisons += [("names", "interval", "llm", "interval")]
    return {"runs": runs, "summary": summarize(runs, comparisons, pooled_supplies)}


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("kind", choices=("payments", "supplies"))
    for key in ("snapshot", "reference", "hints", "report"):
        result.add_argument(f"--{key}", required=True, type=Path)
    for key in ("first", "first-origin", "last-origin", "end"):
        result.add_argument(f"--{key}", required=True, type=date.fromisoformat)
    return result


def main() -> None:
    args = parser().parse_args()
    for output in (args.report, args.report.with_suffix(".md")):
        if output.exists():
            raise FileExistsError(output)
    reference = read_reference(args.reference)
    with closing(_open_snapshot(args.snapshot)) as con:
        ledger = load_ledger(con, ZoneInfo(app_settings.user_timezone), args.end)
    run = run_payments if args.kind == "payments" else run_supplies
    report = {
        "kind": args.kind,
        "rule": RULE,
        "protocol": {
            "snapshot_sha256": _digest(args.snapshot),
            "reference_sha256": _digest(args.reference),
            "hints_sha256": _digest(args.hints),
            "first": args.first,
            "end": args.end,
        },
        **run(args, ledger, reference),
    }
    write_private(args.report, json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
    write_private(args.report.with_suffix(".md"), render(report))


if __name__ == "__main__":
    main()
