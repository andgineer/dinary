"""Replay recurring payments and supplies on a private SQLite snapshot.

Use `python -m dinary_analytics.recurrence_replay_run --help` for the command line.
"""

import argparse
import hashlib
import json
import os
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dinary.config import settings
from dinary.recurrence import payments, supplies
from dinary.recurrence.matching import day_in_month, month_index
from dinary_analytics.receipt_replay_run import _open_snapshot
from dinary_analytics.recurrence_replay import (
    Ledger,
    Reference,
    load_hints,
    load_ledger,
    load_reference,
    reference_hints,
    uncertainty,
)
from dinary_analytics.recurrence_replay_payments import (
    Hints,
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
from dinary_analytics.recurrence_supply_model import MODEL_SETTINGS, REGULARISATION

_CAVEATS = (
    "This period was already explored while the method was planned. The results are "
    "development evidence, not independent validation.",
    "A match means that a compatible entry appeared near a forecast. An unmatched forecast "
    "does not show that a bill went unpaid.",
    "Products for scoring were assigned by hand from names alone. The grouping under test "
    "never uses them, except in the arm called reference_products, which only bounds what "
    "better grouping could add.",
    "The ledger stores no creation time for expenses. Visibility is estimated from the "
    "receipts recorded before and after each entry.",
)


def write_private(path: Path, text: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(text)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def window_starts(first: date, last: date) -> list[date]:
    """Return the starts of complete non-overlapping windows between two dates."""
    count = ((last - first).days + 1) // supplies.HORIZON_DAYS
    return [first + timedelta(days=n * supplies.HORIZON_DAYS) for n in range(count)]


def month_starts(first: date, last: date) -> list[date]:
    """Return the first day of each complete month between two dates."""
    return [
        day_in_month(month, 1)
        for month in range(month_index(first), month_index(last) + 1)
        if first <= day_in_month(month, 1) and day_in_month(month, 31) <= last
    ]


def _replay_payments(args: argparse.Namespace, ledger: Ledger, reference: Reference, hints: Hints):
    months = month_starts(args.payments_from, args.end)
    return {
        "support_sweep": sweep_support(ledger, reference, months, hints),
        "daily_warnings": [
            replay_warnings(
                ledger,
                months[0],
                args.end,
                hints,
                replace(payments.DEFAULT_SETTINGS, main_months=support),
            )
            for support in (3, 4)
        ],
        "mid_month": second_look(ledger, args.mid_month, args.end, hints),
    }


def _replay_supplies(args: argparse.Namespace, ledger: Ledger, reference: Reference, hints: Hints):
    starts = window_starts(args.shopping_from, args.end)
    windows = prepare_windows(ledger, reference, starts, hints)
    purchases = purchases_by_day(ledger.outcomes, reference)
    staples = frequent_staples(purchases, starts[0])
    return {
        "most_frequent_staples": staples,
        "approaches": compare_approaches(windows, purchases, staples),
        "selection": summarize_selection(windows, purchases),
        "unusual_gaps": follow_gaps(windows, purchases, args.end),
        "slower_supplies": score_slow_supplies(windows, purchases, args.end),
    }


def replay(args: argparse.Namespace) -> dict:
    timezone = ZoneInfo(settings.user_timezone)
    reference = load_reference(args.reference)
    with closing(_open_snapshot(args.snapshot)) as con:
        ledger = load_ledger(con, timezone, args.end)
    arms: dict[str, Hints] = {"local_names": {}}
    if args.hints:
        arms["cached_hints"] = load_hints(args.hints)
    arms["reference_products"] = reference_hints(ledger, reference)
    cutoffs = {
        start - timedelta(days=1)
        for start in (
            *month_starts(args.payments_from, args.end),
            *window_starts(args.shopping_from, args.end),
        )
    } | {args.mid_month, args.end}
    return {
        "caveats": _CAVEATS,
        "protocol": {
            "snapshot_sha256": _digest(args.snapshot),
            "reference_sha256": _digest(args.reference),
            "hints_sha256": _digest(args.hints) if args.hints else None,
            "payments_from": args.payments_from,
            "shopping_from": args.shopping_from,
            "mid_month": args.mid_month,
            "end": args.end,
            "payment_settings": asdict(payments.DEFAULT_SETTINGS),
            "supply_settings": asdict(supplies.DEFAULT_SETTINGS),
            "model_settings": asdict(MODEL_SETTINGS),
            "regularisation": REGULARISATION,
        },
        "evidence": {
            "purchases": len(ledger.records),
            "excluded": ledger.excluded,
            "entered_on_a_later_day": sum(record.backfilled for record in ledger.records),
            "cutoffs": uncertainty(ledger, [ledger.end_of(day) for day in sorted(cutoffs)]),
        },
        "arms": {
            name: {
                "payments": _replay_payments(args, ledger, reference, hints),
                "supplies": _replay_supplies(args, ledger, reference, hints),
            }
            for name, hints in arms.items()
        },
    }


def _table(header: list[str], rows: list[list]) -> list[str]:
    lines = [header, ["---"] * len(header), *rows]
    return ["| " + " | ".join(map(str, line)) + " |" for line in lines] + [""]


def _payment_lines(result: dict) -> list[str]:
    sweep = [
        [
            row["min_matched_share"],
            row["support_months"],
            "any" if row["max_missed_cycles"] is None else row["max_missed_cycles"],
            *(
                f"{row[scope]['matched']}/{row[scope]['forecasts']}"
                for scope in ("all", "reference_calendar_payments")
            ),
            row["all"]["calendar_entries_without_forecast"],
            row["reference_calendar_payments"]["mean_date_error_days"],
            ", ".join(
                f"{month[:7]}: {score['matched']}/{score['forecasts']}"
                for month, score in row["by_month"].items()
            ),
        ]
        for row in result["support_sweep"]
    ]
    mid_month = result["mid_month"]
    warnings = [
        [
            row["support_months"],
            row["days"],
            row["days_with_main_patterns"],
            row["quiet_days"],
            row["days_with_ambiguous_coverage"],
            row["warnings"],
            ", ".join(f"{name}: {count}" for name, count in row["outcomes"].items()) or "none",
        ]
        for row in result["daily_warnings"]
    ]
    return [
        *_table(
            [
                "Min matched share",
                "Support months",
                "Missed cycles allowed",
                "Matched",
                "Matched, calendar payments",
                "Calendar entries without a forecast",
                "Mean date error, days",
                "By month, all",
            ],
            sweep,
        ),
        *_table(
            [
                "Support months",
                "Days checked",
                "Days with a main pattern",
                "Quiet days",
                "Days with ambiguous coverage",
                "Warnings",
                "Outcomes",
            ],
            warnings,
        ),
        f"{mid_month['day']}: {mid_month['main_patterns_learned_before_this_month']} main "
        f"patterns from earlier months, {mid_month['main_patterns']} including this month. "
        f"Coverage {mid_month['coverage']}, with entries recorded later for the same days "
        f"{mid_month['coverage_with_late_records']}, on {mid_month['second_look']} "
        f"{mid_month['coverage_at_second_look']}.",
        "",
    ]


def _supply_lines(result: dict) -> list[str]:
    rows = [
        [
            name,
            *(
                f"{score[scope]['hits']}/{score[scope]['filled']}"
                for scope in ("all", "without_two_most_frequent_staples")
            ),
            score["all"]["slots"],
            score["all"]["quiet_windows"],
            score["all"]["distinct_products"],
            score["without_two_most_frequent_staples"]["distinct_products"],
            score["all"]["duplicate_suggestions"],
        ]
        for name, score in result["approaches"].items()
    ]
    selection, gaps = result["selection"], result["unusual_gaps"]
    extra, slow = selection["also_consider"], result["slower_supplies"]
    return [
        *_table(
            [
                "Approach",
                "Hits/filled",
                "Without two staples",
                "Slots",
                "Quiet windows",
                "Products",
                "Products without staples",
                "Duplicates",
            ],
            rows,
        ),
        f"Candidates: {selection['candidate_products']} products, "
        f"{selection['products_never_suggested']} never earned a place. "
        f"Also consider matched {extra['hits']}/{extra['filled']}.",
        "",
        f"Unusual gaps: {gaps['episodes']} shown, {gaps['restocked_within_14_days']} of "
        f"{gaps['followed_for_14_days']} followed for 14 days were restocked, and one was "
        f"shown in at most {gaps['most_windows_shown']} windows.",
        "",
        f"Slower supplies: {slow['matched']}/{slow['forecasts']} bought within 14 days of "
        "the expected date.",
        "",
    ]


def render(report: dict) -> str:
    """Summarize counts only. Product names stay in the JSON report."""
    evidence = report["evidence"]
    lines = ["# Recurrence replay", "", *(f"- {caveat}" for caveat in report["caveats"]), ""]
    lines += [
        f"Evidence: {evidence['purchases']} purchases. Excluded: {evidence['excluded']}. "
        f"Entered on a later day: {evidence['entered_on_a_later_day']}.",
        "",
        *_table(
            ["Cutoff", "Visible", "Uncertain visibility", "Uncertain category"],
            [list(row.values()) for row in evidence["cutoffs"]],
        ),
    ]
    for name, arm in report["arms"].items():
        lines += [f"## {name}", "", "### Payments", "", *_payment_lines(arm["payments"])]
        lines += ["### Supplies", "", *_supply_lines(arm["supplies"])]
    return "\n".join(lines)


def run(args: argparse.Namespace) -> None:
    for output in (args.report, args.report.with_suffix(".md")):
        if output.exists():
            raise FileExistsError(output)
    report = replay(args)
    text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    write_private(args.report, text + "\n")
    write_private(args.report.with_suffix(".md"), render(report))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("snapshot", "reference", "report"):
        parser.add_argument(f"--{key}", required=True, type=Path)
    parser.add_argument("--hints", type=Path, help="Cached product groups and types")
    for key in ("payments-from", "shopping-from", "mid-month", "end"):
        parser.add_argument(f"--{key}", required=True, type=date.fromisoformat)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
