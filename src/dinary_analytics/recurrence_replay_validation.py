"""Choose recurrence settings on earlier history and measure them once on later history.

Use `python -m dinary_analytics.recurrence_replay_validation --help` for the command line.
"""

import argparse
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import product
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dinary.config import settings as app_settings
from dinary.recurrence import payments, supplies
from dinary.recurrence.matching import day_in_month, month_index
from dinary_analytics.receipt_replay_run import _open_snapshot
from dinary_analytics.recurrence_replay import (
    Ledger,
    Reference,
    load_hints,
    load_ledger,
    load_reference,
)
from dinary_analytics.recurrence_replay_payments import Hints, forecast_months, replay_warnings
from dinary_analytics.recurrence_replay_run import _digest, _table, window_starts, write_private
from dinary_analytics.recurrence_replay_supplies import (
    Tally,
    Window,
    prepare_windows,
    purchases_by_day,
)
from dinary_analytics.recurrence_supply_model import (
    MODEL_SETTINGS,
    REGULARISATION,
    fit,
    frequency_score,
    model_score,
)

PAYMENT_GRID: dict[str, tuple] = {
    "main_months": (2, 3, 4),
    "main_matched_share": (0.6, 0.75),
    # With no missed cycle allowed, a learned payment leaves the main list the day it is overdue,
    # so Worth checking could never fire.
    "main_missed_cycles": (1,),
    "tolerance_days": (5, 7),
    "max_amount_ratio": (Decimal("1.20"), Decimal("1.30")),
}
SUPPLY_GRID: dict[str, tuple] = {
    "min_purchase_days": (4, 5, 6),
    "max_idle_days": (30, 45, 60),
    "regularisation": (0.1, 1.0, 10.0),
    "min_score": (0.35, 0.45, 0.55, 0.65),
}
FALSE_WARNING_COST = 2
MIN_FILLED_SHARE = 1 / 3

OBJECTIVES = {
    "payments": (
        f"(matched forecasts - {FALSE_WARNING_COST} x false Worth checking warnings) / resolved "
        "forecasts, over the forecast months and days of the period. A warning is false unless "
        "the entry it asked about was dated before the warning and recorded later; warnings "
        "still open at the end are not counted. Settings with fewer resolved forecasts than "
        "forecast months are not eligible. Ties go to more matches, then to fewer changes "
        "from the current defaults."
    ),
    "supplies": (
        "Hits per filled Next shopping slot over the non-overlapping three-day windows of the "
        f"period. Settings that fill fewer than {MIN_FILLED_SHARE:.2f} of the slots are not "
        "eligible. Ties go to more hits, then to fewer changes from the current defaults."
    ),
}

_BASELINE_PAYMENTS = replace(
    payments.DEFAULT_SETTINGS,
    main_months=2,
    main_matched_share=0.0,
    main_missed_cycles=99,
)


@dataclass(frozen=True)
class SupplyCandidate:
    settings: supplies.SupplySettings
    regularisation: float

    def describe(self) -> dict:
        return {**asdict(self.settings), "regularisation": self.regularisation}


def current_supplies() -> SupplyCandidate:
    return SupplyCandidate(MODEL_SETTINGS, REGULARISATION)


def current_payments() -> dict:
    return jsonable(asdict(payments.DEFAULT_SETTINGS))


def payment_candidates() -> list[payments.PaymentSettings]:
    return [
        replace(payments.DEFAULT_SETTINGS, **dict(zip(PAYMENT_GRID, values, strict=True)))
        for values in product(*PAYMENT_GRID.values())
    ]


def supply_candidates() -> list[SupplyCandidate]:
    candidates = []
    for values in product(*SUPPLY_GRID.values()):
        chosen = dict(zip(SUPPLY_GRID, values, strict=True))
        regularisation = chosen.pop("regularisation")
        candidates.append(
            SupplyCandidate(replace(MODEL_SETTINGS, **chosen), regularisation),
        )
    return candidates


def changes(chosen: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in chosen.items() if value != current[name]}


def _restore(current: Any, values: Mapping[str, Any]) -> Any:
    """Rebuild frozen settings from a JSON report, keeping the type of each field."""
    return replace(
        current,
        **{name: type(getattr(current, name))(value) for name, value in values.items()},
    )


def payment_settings_from(values: Mapping[str, Any]) -> payments.PaymentSettings:
    return _restore(payments.DEFAULT_SETTINGS, values)


def supply_candidate_from(values: Mapping[str, Any]) -> SupplyCandidate:
    rest = dict(values)
    regularisation = float(rest.pop("regularisation"))
    return SupplyCandidate(_restore(MODEL_SETTINGS, rest), regularisation)


def forecast_month_starts(first: date, last: date) -> list[date]:
    """Return the first day of every month that starts within the period."""
    return [
        day_in_month(month, 1)
        for month in range(month_index(first), month_index(last) + 1)
        if first <= day_in_month(month, 1) <= last
    ]


def payment_objective(score: Mapping[str, int]) -> float | None:
    if score["forecasts"] < max(score["forecast_months"], 1):
        return None
    net = score["matched"] - FALSE_WARNING_COST * score["false_warnings"]
    return round(net / score["forecasts"], 4)


def score_payments(
    ledger: Ledger,
    reference: Reference,
    first: date,
    settings: payments.PaymentSettings,
    hints: Hints | None = None,
) -> dict:
    """Score forecasts and daily warnings from a day to the end of the ledger."""
    months = forecast_month_starts(first, ledger.last_day)
    by_month = forecast_months(ledger, reference, months, settings, hints)
    every = [forecast for forecasts, _ in by_month.values() for forecast in forecasts]
    resolved = [forecast for forecast in every if forecast.resolved]
    warnings = replay_warnings(ledger, first, ledger.last_day, hints, settings)
    score = {
        "forecast_months": len(months),
        "forecasts": len(resolved),
        "matched": sum(forecast.days_off is not None for forecast in resolved),
        "unresolved_forecasts": len(every) - len(resolved),
        "calendar_entries_without_forecast": sum(len(left) for _, left in by_month.values()),
        "warning_days": warnings["days"],
        "warnings": warnings["warnings"],
        "false_warnings": warnings["false_warnings"],
        "still_open": warnings["outcomes"].get("still_open", 0),
    }
    return score | {"objective": payment_objective(score)}


WindowScorer = Callable[[Window], supplies.Scorer]


def with_models(windows: Sequence[Window], candidate: SupplyCandidate) -> list[Window]:
    """Fit each window's model on what was known before it, as the server would."""
    return [
        replace(
            window,
            model=fit(
                list(window.histories),
                window.start,
                candidate.settings,
                candidate.regularisation,
            ),
        )
        for window in windows
    ]


def logistic(window: Window) -> supplies.Scorer:
    return model_score(window.model)


def supply_objective(summary: Mapping[str, int]) -> float | None:
    if not summary["filled"] or summary["filled"] < MIN_FILLED_SHARE * summary["slots"]:
        return None
    return round(summary["hits"] / summary["filled"], 4)


def score_supply_choice(
    windows: Iterable[Window],
    purchases: Mapping[date, set[str]],
    scorer: WindowScorer,
    settings: supplies.SupplySettings,
) -> dict:
    tally = Tally()
    for window in windows:
        ranking = supplies.rank_supplies(window.histories, scorer(window), window.start, settings)
        days = (window.start + timedelta(days=n) for n in range(supplies.HORIZON_DAYS))
        bought = set().union(*(purchases.get(day, set()) for day in days))
        suggested = [window.products[s.history.key] for s in ranking.primary]
        tally.add(window.start, suggested, bought, settings.primary_slots)
    summary = {key: value for key, value in tally.summary().items() if key != "details"}
    coverage = summary["filled"] / summary["slots"] if summary["slots"] else 0.0
    return summary | {"coverage": round(coverage, 3), "objective": supply_objective(summary)}


def supply_windows(
    ledger: Ledger,
    reference: Reference,
    first: date,
    hints: Hints | None,
) -> tuple[list[Window], dict[date, set[str]]]:
    starts = window_starts(first, ledger.last_day)
    windows = prepare_windows(ledger, reference, starts, hints, fit_model=lambda *_: None)
    return windows, purchases_by_day(ledger.outcomes, reference)


def score_supply_candidates(
    ledger: Ledger,
    reference: Reference,
    first: date,
    candidates: Sequence[SupplyCandidate],
    hints: Hints | None = None,
) -> list[dict]:
    """Score candidates on every complete window, fitting once per training setting."""
    windows, purchases = supply_windows(ledger, reference, first, hints)
    fitted: dict[tuple, list[Window]] = {}
    rows = []
    for candidate in candidates:
        training = (
            candidate.settings.min_purchase_days,
            candidate.settings.max_idle_days,
            candidate.settings.history_days,
            candidate.regularisation,
        )
        if training not in fitted:
            fitted[training] = with_models(windows, candidate)
        score = score_supply_choice(fitted[training], purchases, logistic, candidate.settings)
        rows.append({"settings": candidate.describe(), **score})
    return rows


def pick(rows: Sequence[dict], current: Mapping[str, Any], volume: str) -> dict:
    """Take the best eligible row by the declared objective and its tie-breaks."""
    eligible = [row for row in rows if row["objective"] is not None]
    if not eligible:
        raise ValueError("No setting is eligible on the tuning period")
    return max(
        eligible,
        key=lambda row: (row["objective"], row[volume], -len(changes(row["settings"], current))),
    )


def jsonable(values: Mapping[str, Any]) -> dict:
    return {
        name: str(value) if isinstance(value, Decimal) else value for name, value in values.items()
    }


def tune(
    ledger: Ledger,
    reference: Reference,
    first: date,
    split: date,
    hints: Hints | None = None,
) -> dict:
    """Choose settings from the period before the split, never reading anything after it."""
    known = ledger.until(split - timedelta(days=1))
    payment_rows = [
        {"settings": jsonable(asdict(candidate))}
        | score_payments(known, reference, first, candidate, hints)
        for candidate in payment_candidates()
    ]
    supply_rows = score_supply_candidates(known, reference, first, supply_candidates(), hints)
    chosen_payments = pick(payment_rows, current_payments(), "matched")
    chosen_supplies = pick(supply_rows, current_supplies().describe(), "hits")
    return {
        "period": {"first": first, "last": known.last_day},
        "payments": {
            "chosen": chosen_payments["settings"],
            "changes": changes(chosen_payments["settings"], current_payments()),
            "rows": payment_rows,
        },
        "supplies": {
            "chosen": chosen_supplies["settings"],
            "changes": changes(chosen_supplies["settings"], current_supplies().describe()),
            "rows": supply_rows,
        },
    }


def frozen_choice(tuning: Mapping[str, Any]) -> tuple[payments.PaymentSettings, SupplyCandidate]:
    return (
        payment_settings_from(tuning["payments"]["chosen"]),
        supply_candidate_from(tuning["supplies"]["chosen"]),
    )


def evaluate(
    ledger: Ledger,
    reference: Reference,
    first: date,
    last: date,
    tuned: tuple[payments.PaymentSettings, SupplyCandidate],
    hints: Hints | None = None,
) -> dict:
    """Score frozen settings, the current defaults and simple baselines on one period."""
    known = ledger.until(last)
    tuned_payments, tuned_supplies = tuned
    payment_arms = {
        "tuned": tuned_payments,
        "current": payments.DEFAULT_SETTINGS,
        "any_two_months": _BASELINE_PAYMENTS,
    }
    windows, purchases = supply_windows(known, reference, first, hints)
    production = supplies.DEFAULT_SETTINGS
    model = current_supplies()
    supply_arms: dict[str, tuple[list[Window], WindowScorer, supplies.SupplySettings]] = {
        "tuned": (with_models(windows, tuned_supplies), logistic, tuned_supplies.settings),
        "current": (with_models(windows, model), logistic, model.settings),
        "interval": (windows, lambda _: supplies.interval_score, production),
        "frequency": (windows, lambda _: frequency_score, production),
    }
    return {
        "period": {"first": first, "last": known.last_day},
        "payments": {
            name: score_payments(known, reference, first, chosen, hints)
            for name, chosen in payment_arms.items()
        },
        "supplies": {
            name: score_supply_choice(arm_windows, purchases, scorer, chosen)
            for name, (arm_windows, scorer, chosen) in supply_arms.items()
        },
    }


def rolling(
    ledger: Ledger,
    reference: Reference,
    first: date,
    origins: Sequence[date],
    end: date,
    hints: Hints | None = None,
) -> list[dict]:
    """Tune before each origin and score the period up to the next one."""
    folds = []
    for number, origin in enumerate(origins):
        last = origins[number + 1] - timedelta(days=1) if number + 1 < len(origins) else end
        tuning = tune(ledger, reference, first, origin, hints)
        folds.append(
            {
                "origin": origin,
                "chosen": {
                    "payments": tuning["payments"]["changes"],
                    "supplies": tuning["supplies"]["changes"],
                },
                "result": evaluate(ledger, reference, origin, last, frozen_choice(tuning), hints),
            },
        )
    return folds


_PAYMENT_HEADER = [
    "Arm",
    "Matched/forecasts",
    "Unresolved",
    "Calendar entries without forecast",
    "False/all warnings",
    "Warnings still open",
    "Objective",
]
_SUPPLY_HEADER = [
    "Arm",
    "Hits/filled",
    "Slots",
    "Coverage",
    "Quiet windows",
    "Products",
    "Objective",
]


def _payment_row(name: str, score: Mapping[str, Any]) -> list:
    return [
        name,
        f"{score['matched']}/{score['forecasts']}",
        score["unresolved_forecasts"],
        score["calendar_entries_without_forecast"],
        f"{score['false_warnings']}/{score['warnings']}",
        score["still_open"],
        score["objective"],
    ]


def _supply_row(name: str, score: Mapping[str, Any]) -> list:
    return [
        name,
        f"{score['hits']}/{score['filled']}",
        score["slots"],
        score["coverage"],
        score["quiet_windows"],
        score["distinct_products"],
        score["objective"],
    ]


def _protocol_lines(protocol: Mapping[str, Any]) -> list[str]:
    hints = protocol["hints_sha256"]
    return [
        f"Snapshot {protocol['snapshot_sha256'][:12]}, reference "
        f"{protocol['reference_sha256'][:12]}, hints {hints[:12] if hints else 'none'}.",
        "",
        *(f"- Objective, {name}: {text}" for name, text in protocol["objectives"].items()),
        "",
    ]


def _ranked_lines(
    rows: Sequence[dict],
    current: Mapping[str, Any],
    header: list[str],
    row: Callable[[str, Mapping[str, Any]], list],
) -> list[str]:
    ranked = sorted(rows, key=lambda r: (r["objective"] is not None, r["objective"] or 0))
    return _table(
        ["Changes from current", *header[1:]],
        [row(str(changes(r["settings"], current)), r) for r in reversed(ranked)],
    )


def render_tuning(report: Mapping[str, Any]) -> str:
    """Summarize counts and settings only; product names stay in no report."""
    tuning = report["tuning"]
    period = tuning["period"]
    return "\n".join(
        [
            "# Recurrence settings: tuning period",
            "",
            *_protocol_lines(report["protocol"]),
            f"Tuning period {period['first']} to {period['last']}.",
            "",
            "## Payments",
            "",
            f"Chosen changes: {tuning['payments']['changes'] or 'none'}.",
            "",
            *_ranked_lines(
                tuning["payments"]["rows"],
                current_payments(),
                _PAYMENT_HEADER,
                _payment_row,
            ),
            "## Supplies",
            "",
            f"Chosen changes: {tuning['supplies']['changes'] or 'none'}.",
            "",
            *_ranked_lines(
                tuning["supplies"]["rows"],
                current_supplies().describe(),
                _SUPPLY_HEADER,
                _supply_row,
            ),
        ],
    )


def _result_lines(result: Mapping[str, Any]) -> list[str]:
    return [
        *_table(_PAYMENT_HEADER, [_payment_row(n, s) for n, s in result["payments"].items()]),
        *_table(_SUPPLY_HEADER, [_supply_row(n, s) for n, s in result["supplies"].items()]),
    ]


def render_evaluation(report: Mapping[str, Any]) -> str:
    result = report["evaluation"]
    period = result["period"]
    return "\n".join(
        [
            "# Recurrence settings: held-out period",
            "",
            *_protocol_lines(report["protocol"]),
            f"Held-out period {period['first']} to {period['last']}. "
            f"Frozen changes: {report['frozen']}.",
            "",
            *_result_lines(result),
        ],
    )


def render_rolling(report: Mapping[str, Any]) -> str:
    lines = ["# Recurrence settings: rolling origin", "", *_protocol_lines(report["protocol"])]
    for fold in report["folds"]:
        lines += [
            f"## From {fold['origin']} to {fold['result']['period']['last']}",
            "",
            f"Chosen before the origin: {fold['chosen']}.",
            "",
            *_result_lines(fold["result"]),
        ]
    return "\n".join(lines)


def _load(args: argparse.Namespace, last_day: date) -> tuple[Ledger, Reference, Hints | None]:
    reference = load_reference(args.reference)
    with closing(_open_snapshot(args.snapshot)) as con:
        ledger = load_ledger(con, ZoneInfo(app_settings.user_timezone), last_day)
    return ledger, reference, load_hints(args.hints) if args.hints else None


def _protocol(args: argparse.Namespace) -> dict:
    return {
        "snapshot_sha256": _digest(args.snapshot),
        "reference_sha256": _digest(args.reference),
        "hints_sha256": _digest(args.hints) if args.hints else None,
        "objectives": OBJECTIVES,
        "payment_grid": {name: [str(v) for v in values] for name, values in PAYMENT_GRID.items()},
        "supply_grid": {name: list(values) for name, values in SUPPLY_GRID.items()},
        "current_payments": current_payments(),
        "current_supplies": current_supplies().describe(),
        "production_supplies": asdict(supplies.DEFAULT_SETTINGS),
    }


def _write(path: Path, report: dict, render: Callable[[dict], str]) -> None:
    for output in (path, path.with_suffix(".md")):
        if output.exists():
            raise FileExistsError(output)
    write_private(path, json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n")
    write_private(path.with_suffix(".md"), render(report))


def run_tune(args: argparse.Namespace) -> None:
    ledger, reference, hints = _load(args, args.split - timedelta(days=1))
    report = {
        "protocol": _protocol(args) | {"first": args.first, "split": args.split},
        "tuning": tune(ledger, reference, args.first, args.split, hints),
    }
    _write(args.report, report, render_tuning)


def run_evaluate(args: argparse.Namespace) -> None:
    tuning = json.loads(args.tuning.read_text(encoding="utf-8"))
    if date.fromisoformat(tuning["protocol"]["split"]) != args.split:
        raise ValueError("The held-out period must start where the tuning period ended")
    ledger, reference, hints = _load(args, args.end)
    chosen = tuning["tuning"]
    report = {
        "protocol": _protocol(args) | {"split": args.split, "end": args.end},
        "frozen": {kind: chosen[kind]["changes"] for kind in ("payments", "supplies")},
        "evaluation": evaluate(
            ledger,
            reference,
            args.split,
            args.end,
            frozen_choice(chosen),
            hints,
        ),
    }
    _write(args.report, report, render_evaluation)


def run_rolling(args: argparse.Namespace) -> None:
    ledger, reference, hints = _load(args, args.end)
    report = {
        "protocol": _protocol(args) | {"first": args.first, "origins": args.origins},
        "folds": rolling(ledger, reference, args.first, args.origins, args.end, hints),
    }
    _write(args.report, report, render_rolling)


def parse_dates(text: str) -> list[date]:
    return [date.fromisoformat(part) for part in text.split(",")]


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    tuning = commands.add_parser("tune", help="Choose settings before the split")
    evaluation = commands.add_parser("evaluate", help="Score frozen settings after the split")
    origin = commands.add_parser("rolling", help="Tune and score at successive origins")
    for command in (tuning, evaluation, origin):
        for key in ("snapshot", "reference", "report"):
            command.add_argument(f"--{key}", required=True, type=Path)
        command.add_argument("--hints", type=Path, help="Cached product groups and types")
    for command in (tuning, origin):
        command.add_argument("--first", required=True, type=date.fromisoformat)
    for command in (tuning, evaluation):
        command.add_argument("--split", required=True, type=date.fromisoformat)
    for command in (evaluation, origin):
        command.add_argument("--end", required=True, type=date.fromisoformat)
    evaluation.add_argument("--tuning", required=True, type=Path, help="The tuning report")
    origin.add_argument("--origins", required=True, type=parse_dates)
    return result


def main() -> None:
    args = parser().parse_args()
    {"tune": run_tune, "evaluate": run_evaluate, "rolling": run_rolling}[args.command](args)


if __name__ == "__main__":
    main()
