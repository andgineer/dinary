"""Run the feedback experiment on a private SQLite snapshot.

Use `python -m dinary_analytics.receipt_replay_run --help` for the command line.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from llmbroker import AsyncBroker, LLMRequestError
from llmbroker.direct import AsyncDirectClient

from dinary.background.classification import receipt_classifier
from dinary.config import settings
from dinary.db.storage import DB_PATH
from dinary_analytics import receipt_replay, receipt_replay_metrics
from dinary_analytics.receipt_replay import (
    STRATEGIES,
    Batch,
    Receipt,
    Window,
    build_variants,
    contrasting_examples,
    development_reach,
    load_corpus,
)
from dinary_analytics.receipt_replay_metrics import PASSES, Answer, summarize

_TYPE_PROMPT = (
    "Assign a product type independently to each abbreviated retail product name. "
    "Use only its name. Identify the whole product by purpose and form. Use a short singular "
    "English noun phrase, without brand, size, flavour, or promotional words. Use consistent "
    "granularity: an apple and a pear are fresh whole fruit; apple-flavoured yogurt is yogurt; "
    "a protein bar is a protein bar. A shared ingredient or brand is insufficient. "
    "Return null for any ambiguous or unreadable product. Return only a JSON array of strings "
    "or nulls in input order, with exactly one element per name."
)
_TYPE_BATCH_SIZE = 32
_REPLAY_OPERATION = receipt_classifier.CLASSIFICATION_OPERATION


@dataclass(frozen=True)
class Cost:
    calls: int = 0
    tokens: int = 0
    calls_with_token_counts: int = 0
    seconds: float = 0.0

    def __add__(self, other: "Cost") -> "Cost":
        return Cost(
            self.calls + other.calls,
            self.tokens + other.tokens,
            self.calls_with_token_counts + other.calls_with_token_counts,
            self.seconds + other.seconds,
        )


@dataclass(frozen=True)
class Protocol:
    development_start: str
    development_end: str
    validation_start: str
    validation_end: str
    type_model: str
    seed: int
    recipe: str

    def window(self, stage: str) -> Window:
        if stage == "development":
            return Window(_timestamp(self.development_start), _timestamp(self.development_end))
        return Window(_timestamp(self.validation_start), _timestamp(self.validation_end))


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Use a full ISO 8601 timestamp with a timezone offset")
    return parsed


def _recipe() -> str:
    digest = hashlib.sha256()
    for module in (receipt_replay, receipt_replay_metrics, receipt_classifier):
        digest.update(Path(module.__file__).read_bytes())
    digest.update(Path(__file__).read_bytes())
    return digest.hexdigest()


def _write_private(path: Path, data: dict) -> None:
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
        "w",
        encoding="utf-8",
    ) as output:
        json.dump(data, output, ensure_ascii=False, indent=2)
        output.write("\n")


def freeze(args: argparse.Namespace) -> None:
    protocol = Protocol(
        args.development_start,
        args.development_end,
        args.validation_start,
        args.validation_end,
        args.type_model,
        args.seed,
        _recipe(),
    )
    development = protocol.window("development")
    validation = protocol.window("validation")
    if not development.start < development.end <= validation.start < validation.end:
        raise ValueError("Choose two ordered, non-overlapping windows with positive durations")
    if datetime.now(UTC) >= validation.start:
        raise ValueError("Freeze the protocol before the validation window begins")
    _write_private(args.protocol, asdict(protocol))


def _decode_types(raw: str, expected: int) -> list[str | None]:
    values = json.loads(raw)
    if not isinstance(values, list) or len(values) != expected:
        raise ValueError("The type model must return one type per requested product name")
    if any(
        value is not None and (not isinstance(value, str) or not value.strip()) for value in values
    ):
        raise ValueError("The type model must return nonempty type names or null")
    return [" ".join(value.casefold().split()) if value is not None else None for value in values]


async def _request_types(
    model: AsyncDirectClient,
    names: list[str],
) -> tuple[list[str | None], Cost]:
    started = perf_counter()
    result = await model.chat(
        [
            {"role": "system", "content": _TYPE_PROMPT},
            {"role": "user", "content": json.dumps(names, ensure_ascii=False)},
        ],
    )
    tokens = result.usage.total_tokens if result.usage is not None else None
    return _decode_types(result.text, len(names)), Cost(
        1,
        tokens or 0,
        int(tokens is not None),
        perf_counter() - started,
    )


async def load_types(
    broker: AsyncBroker,
    cache_path: Path,
    model_name: str,
    names: set[str],
) -> tuple[dict[str, str | None], Cost]:
    cache_path.touch(mode=0o600, exist_ok=True)
    recipe = hashlib.sha256(
        f"{model_name}\n{_TYPE_PROMPT}\n{_TYPE_BATCH_SIZE}".encode(),
    ).hexdigest()
    with closing(sqlite3.connect(cache_path, isolation_level=None)) as cache:
        cache.execute(
            "CREATE TABLE IF NOT EXISTS types ("
            " recipe TEXT, name TEXT, label TEXT, PRIMARY KEY (recipe, name))",
        )
        labels = dict(cache.execute("SELECT name, label FROM types WHERE recipe = ?", [recipe]))
        missing = sorted(names - labels.keys())
        cost = Cost()
        if missing:
            model = await broker.direct(model_name)
            for offset in range(0, len(missing), _TYPE_BATCH_SIZE):
                chunk = missing[offset : offset + _TYPE_BATCH_SIZE]
                values, usage = await _request_types(model, chunk)
                cost += usage
                cache.executemany(
                    "INSERT OR IGNORE INTO types VALUES (?, ?, ?)",
                    [(recipe, name, value) for name, value in zip(chunk, values, strict=True)],
                )
            labels = dict(cache.execute("SELECT name, label FROM types WHERE recipe = ?", [recipe]))
    return {name: labels[name] for name in names}, cost


def _parse_answer(text: str, model: str, expected: int) -> Answer | None:
    try:
        parsed = receipt_classifier.parse_classifications(text, set())
    except (json.JSONDecodeError, ValueError, TypeError, KeyError):
        return None
    choices = tuple(item.category_id for item in parsed if item.category_id is not None)
    if len(parsed) != expected or len(choices) != expected:
        return None
    return Answer(model, choices, tuple(tuple(item.alternative_category_ids) for item in parsed))


async def _ask(
    broker: AsyncBroker,
    batch: Batch,
    messages: list[dict[str, str]],
) -> tuple[Answer | None, Cost]:
    trace_id = str(uuid4())
    started = perf_counter()
    answer = None
    attempts = max(1, min(3, await broker.count()))
    for _ in range(attempts):
        try:
            result = await broker.chat(
                messages,
                operation=_REPLAY_OPERATION,
                trace_id=trace_id,
                wait=settings.receipt_classification_llm_wait_sec,
            )
        except LLMRequestError:
            break
        answer = _parse_answer(result.text, result.llm_name, len(batch.item_names))
        if answer is not None:
            break
    elapsed = perf_counter() - started
    calls = await broker.calls(limit=10_000, trace_id=trace_id)
    token_counts = [
        call.usage.total_tokens
        for call in calls
        if call.usage is not None and call.usage.total_tokens is not None
    ]
    return answer, Cost(len(calls), sum(token_counts), len(token_counts), elapsed)


async def run_comparisons(
    receipts: list[Receipt],
    variants: dict[int, dict[str, list[dict[str, str]]]],
    ask: Callable[[Batch, list[dict[str, str]]], Awaitable[tuple[Answer | None, Cost]]],
    seed: int,
) -> tuple[dict[int, dict[str, list[Answer | None]]], dict]:
    rng = Random(seed)  # noqa: S311 - reproducible experiment
    answers = {r.batch.id: {arm: [] for arm in STRATEGIES} for r in receipts}
    unique_cost = Cost()
    arm_costs = dict.fromkeys(STRATEGIES, Cost())
    for _ in range(PASSES):
        ordered = list(receipts)
        rng.shuffle(ordered)
        for receipt in ordered:
            batch = receipt.batch
            order = list(STRATEGIES)
            rng.shuffle(order)
            shared = {}
            for arm in order:
                messages = variants[batch.id][arm]
                key = json.dumps(messages, sort_keys=True)
                if key not in shared:
                    shared[key] = await ask(batch, messages)
                    unique_cost += shared[key][1]
                answer, cost = shared[key]
                answers[batch.id][arm].append(answer)
                arm_costs[arm] += cost
    return answers, {
        "actual_shared_total": asdict(unique_cost),
        "by_arm_without_sharing": {arm: asdict(cost) for arm, cost in arm_costs.items()},
        "contrast_minus_spelling": {
            metric: value - asdict(arm_costs["spelling"])[metric]
            for metric, value in asdict(arm_costs["contrast"]).items()
        },
    }


def _open_snapshot(path: Path) -> sqlite3.Connection:
    if path.resolve() == DB_PATH.resolve() or (DB_PATH.exists() and path.samefile(DB_PATH)):
        raise ValueError("Use a separate SQLite snapshot of the ledger")
    con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


async def _experiment(
    args: argparse.Namespace,
    protocol: Protocol,
    broker: AsyncBroker,
    receipts: list[Receipt],
    reviews: list[receipt_replay.Review],
) -> dict:
    compared = [r for r in receipts if any(p.review is not None for p in r.products)]
    cutoff = max((receipt.batch.cutoff_id for receipt in compared), default=0)
    names = {name for r in compared for name in r.batch.item_names if name}
    names.update(
        r.product
        for r in reviews
        if r.id <= cutoff and r.target == "rule" and r.predicted is not None
    )
    types, type_cost = await load_types(broker, args.type_cache, protocol.type_model, names)
    pairs = {r.batch.id: contrasting_examples(r.batch, reviews, types) for r in receipts}
    report: dict = {"phase": args.stage, "product_typing_cost": asdict(type_cost)}
    if args.stage == "development":
        reach = development_reach(receipts, pairs)
        report["development_reach"] = reach
        if not args.compare or not reach["eligible_to_compare"]:
            return report

    variants = {r.batch.id: build_variants(r.batch, pairs[r.batch.id], types) for r in compared}

    async def ask(batch: Batch, messages: list[dict[str, str]]) -> tuple[Answer | None, Cost]:
        return await _ask(broker, batch, messages)

    answers, cost = await run_comparisons(compared, variants, ask, protocol.seed)
    report["classification_cost"] = cost
    report["metrics"] = summarize(
        receipts,
        {batch: set(hints) for batch, hints in pairs.items()},
        answers,
        protocol.seed,
    )
    report["answers"] = {
        batch: {
            arm: [asdict(answer) if answer is not None else None for answer in replies]
            for arm, replies in arms.items()
        }
        for batch, arms in answers.items()
    }
    return report


def _check_cache_path(cache: Path, snapshot: Path) -> None:
    for protected in (snapshot, DB_PATH):
        if cache.resolve() == protected.resolve() or (
            cache.exists() and protected.exists() and cache.samefile(protected)
        ):
            raise ValueError("Use a dedicated product type cache separate from ledger files")


async def run(args: argparse.Namespace) -> None:
    _check_cache_path(args.type_cache, args.snapshot)
    protocol = Protocol(**json.loads(args.protocol.read_text(encoding="utf-8")))
    if protocol.recipe != _recipe():
        raise ValueError("The current experiment code differs from the frozen protocol")
    window = protocol.window(args.stage)
    if datetime.now(UTC) < window.end:
        raise ValueError("Run the replay after the review window ends")
    if args.report.exists():
        raise FileExistsError(args.report)
    with TemporaryDirectory(prefix="dinary-replay-") as directory:
        broker_db = Path(directory) / "broker.db"
        with (
            closing(_open_snapshot(args.snapshot)) as snapshot,
            closing(sqlite3.connect(broker_db)) as copy,
        ):
            snapshot.backup(copy)
            copy.row_factory = sqlite3.Row
            receipts, reviews = load_corpus(copy, window)
        async with AsyncBroker(
            f"sqlite://{broker_db}",
            sync=None,
            sync_interval=None,
            direct=(protocol.type_model,),
        ) as broker:
            report = await _experiment(args, protocol, broker, receipts, reviews)
    _write_private(args.report, report)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    freeze_parser = commands.add_parser("freeze", help="Freeze the protocol before validation")
    freeze_parser.add_argument("--protocol", required=True, type=Path)
    for key in ("development-start", "development-end", "validation-start", "validation-end"):
        freeze_parser.add_argument(f"--{key}", required=True)
    freeze_parser.add_argument("--type-model", required=True, help="Fixed llmbroker direct alias")
    freeze_parser.add_argument("--seed", type=int, default=42)
    run_parser = commands.add_parser("run", help="Replay a private snapshot")
    for key in ("protocol", "snapshot", "type-cache", "report"):
        run_parser.add_argument(f"--{key}", required=True, type=Path)
    run_parser.add_argument("--stage", choices=("development", "validation"), required=True)
    run_parser.add_argument(
        "--compare",
        action="store_true",
        help="Compare on development if reach permits",
    )
    args = parser.parse_args()
    if args.action == "freeze":
        freeze(args)
    else:
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
