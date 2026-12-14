"""Load receipt feedback and construct the three experimental prompts."""

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

STRATEGIES = ("spelling", "type", "contrast")
MINIMUM_GAIN = 0.05


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    def includes(self, moment: datetime) -> bool:
        return self.start <= moment < self.end


@dataclass(frozen=True)
class Review:
    id: int
    batch_id: int | None
    product: str
    chain_id: int | None
    predicted: int | None
    previous: int
    chosen: int
    reviewed_at: datetime
    action: str
    target: str

    @property
    def individual(self) -> bool:
        return self.action != "bulk"


@dataclass(frozen=True)
class Batch:
    id: int
    receipt_id: int
    selected_at: datetime
    cutoff_id: int
    messages: list[dict[str, str]]
    categories: frozenset[int]
    item_names: tuple[str, ...]


@dataclass(frozen=True)
class Product:
    index: int
    name: str
    predicted: int
    source: str
    review: Review | None
    bulk_reviews: int
    later_reviews: int


@dataclass(frozen=True)
class Receipt:
    batch: Batch
    products: tuple[Product, ...]


def _load_reviews(con: sqlite3.Connection, end: datetime) -> list[Review]:
    rows = con.execute(
        """
        SELECT r.id, p.batch_id, r.product, r.chain_id,
               CASE WHEN p.source = 'inference' THEN p.category_id END,
               r.previous_category_id, r.chosen_category_id, r.reviewed_at, r.action, r.target
          FROM classification_reviews r
          LEFT JOIN classification_predictions p ON p.id = r.prediction_id
         ORDER BY r.id
        """,
    )
    reviews = [
        Review(
            row[0],
            row[1],
            row[2],
            row[3],
            row[4],
            row[5],
            row[6],
            datetime.fromisoformat(row[7]),
            row[8],
            row[9],
        )
        for row in rows
    ]
    return [r for r in reviews if r.reviewed_at < end]


def _load_batches(con: sqlite3.Connection, end: datetime) -> list[tuple[Batch, dict[int, int]]]:
    batches = []
    for row in con.execute("SELECT * FROM classification_batches"):
        selected_at = datetime.fromisoformat(row["selected_at"])
        if selected_at >= end:
            continue
        inputs = json.loads(row["inputs_json"])
        items = inputs["items"]
        batch = Batch(
            row["id"],
            row["receipt_id"],
            selected_at,
            row["review_cutoff_id"],
            inputs["messages"],
            frozenset(map(int, inputs["categories"])),
            tuple(name for _, name in items),
        )
        batches.append((batch, {item_id: index for index, (item_id, _) in enumerate(items)}))
    return sorted(batches, key=lambda entry: (entry[0].selected_at, entry[0].id))


def _first_products(
    rows: list[sqlite3.Row],
    indices: dict[int, int],
    seen: set[str],
    reviews: dict[str, list[Review]],
    window: Window,
) -> tuple[Product, ...]:
    products = []
    for row in rows:
        name = row["product"]
        if not name or name in seen:
            continue
        seen.add(name)
        if row["source"] == "exact":
            continue
        decisions = reviews.get(name, [])
        individual = [r for r in decisions if r.individual]
        first = individual[0] if individual and window.includes(individual[0].reviewed_at) else None
        products.append(
            Product(
                indices[row["classified_item_id"]],
                name,
                row["category_id"],
                row["source"],
                first,
                sum(not r.individual and window.includes(r.reviewed_at) for r in decisions),
                sum(window.includes(r.reviewed_at) for r in individual[1:]),
            ),
        )
    return tuple(products)


def load_corpus(con: sqlite3.Connection, window: Window) -> tuple[list[Receipt], list[Review]]:
    """Score first appearances in the recorded ledger, in prompt selection order."""
    reviews = _load_reviews(con, window.end)
    by_batch: dict[int | None, dict[str, list[Review]]] = defaultdict(lambda: defaultdict(list))
    for review in reviews:
        by_batch[review.batch_id][review.product].append(review)

    rows_by_batch: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for row in con.execute("SELECT * FROM classification_predictions ORDER BY id"):
        rows_by_batch[row["batch_id"]].append(row)

    seen: set[str] = set()
    receipts = []
    for batch, indices in _load_batches(con, window.end):
        rows = rows_by_batch[batch.id]
        products = _first_products(rows, indices, seen, by_batch[batch.id], window)
        if window.includes(batch.selected_at) and products:
            receipts.append(Receipt(batch, products))
    return receipts, reviews


def contrasting_examples(
    batch: Batch,
    reviews: list[Review],
    types: dict[str, str | None],
) -> dict[str, tuple[Review, Review]]:
    """Pair the latest eligible correction with a confirmation across product names."""
    latest: dict[tuple[str, int | None], Review] = {}
    for review in reviews:
        if (
            review.target == "rule"
            and review.id <= batch.cutoff_id
            and review.reviewed_at <= batch.selected_at
        ):
            latest[review.product, review.chain_id] = review

    by_product: dict[str, list[Review]] = defaultdict(list)
    for review in latest.values():
        by_product[review.product].append(review)

    by_type: dict[str, list[Review]] = defaultdict(list)
    for product, decisions in by_product.items():
        product_type = types.get(product)
        if product_type and len({r.chosen for r in decisions}) == 1:
            latest_review = max(decisions, key=lambda r: r.id)
            if (
                latest_review.individual
                and latest_review.predicted in batch.categories
                and latest_review.chosen in batch.categories
            ):
                by_type[product_type].append(latest_review)

    result = {}
    for name in batch.item_names:
        pairs = _pick_pair(name, by_type.get(types.get(name) or "", []))
        if pairs is not None:
            result[name] = pairs
    return result


def _pick_pair(name: str, candidates: list[Review]) -> tuple[Review, Review] | None:
    # A reversal back to the prediction is a revision. It cannot serve as a confirmation.
    other = [r for r in candidates if r.product != name]
    correction = max(
        (r for r in other if r.chosen not in {r.predicted, r.previous}),
        key=lambda r: r.id,
        default=None,
    )
    if correction is None:
        return None
    confirmation = max(
        (
            r
            for r in other
            if r.product != correction.product
            and r.chosen == r.previous == r.predicted == correction.predicted
        ),
        key=lambda r: r.id,
        default=None,
    )
    return (correction, confirmation) if confirmation is not None else None


def build_variants(
    batch: Batch,
    pairs: dict[str, tuple[Review, Review]],
    types: dict[str, str | None],
) -> dict[str, list[dict[str, str]]]:
    if not pairs:
        return dict.fromkeys(STRATEGIES, batch.messages)

    hints = []
    for name, (correction, confirmation) in pairs.items():
        hints.append(
            {
                "item": name,
                "product_type": types[name],
                "examples": [
                    {"item": r.product, "prediction": r.predicted, "user_choice": r.chosen}
                    for r in (correction, confirmation)
                ],
            },
        )
    type_hints = [{"item": hint["item"], "product_type": hint["product_type"]} for hint in hints]
    return {
        "spelling": batch.messages,
        "type": _with_hints(batch.messages, type_hints, "Product types for selected items"),
        "contrast": _with_hints(
            batch.messages,
            hints,
            "Product types and earlier category decisions for comparable products. "
            "Consider why the products may fall on different sides of a category boundary. "
            "Base each decision on the whole product.",
        ),
    }


def _with_hints(
    messages: list[dict[str, str]],
    hints: list[dict],
    guidance: str,
) -> list[dict[str, str]]:
    details = json.dumps(hints, ensure_ascii=False)
    user_message = messages[-1] | {
        "content": f"{messages[-1]['content']}\n\n{guidance}\n{details}",
    }
    return [*messages[:-1], user_message]


def development_reach(
    receipts: list[Receipt],
    pairs_by_batch: dict[int, dict[str, tuple[Review, Review]]],
) -> dict:
    reviewed = [
        (receipt.batch.id, product)
        for receipt in receipts
        for product in receipt.products
        if product.review is not None and product.source == "inference"
    ]
    errors = [
        (batch_id, product)
        for batch_id, product in reviewed
        if product.review is not None and product.predicted != product.review.chosen
    ]
    reachable = sum(p.name in pairs_by_batch[batch_id] for batch_id, p in errors)
    gain = reachable / len(reviewed) if reviewed else 0.0
    return {
        "reviewed_inferences": len(reviewed),
        "errors": len(errors),
        "targeted_errors": reachable,
        "maximum_gain": gain,
        "shortfall": max(0.0, MINIMUM_GAIN - gain),
        "eligible_to_compare": bool(reviewed) and gain >= MINIMUM_GAIN,
    }
