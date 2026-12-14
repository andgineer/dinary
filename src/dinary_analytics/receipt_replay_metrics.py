"""Paired receipt-cluster analysis for repeated classification experiments."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from random import Random

from dinary_analytics.receipt_replay import MINIMUM_GAIN, STRATEGIES, Product, Receipt

PASSES = 2


@dataclass(frozen=True)
class Answer:
    model: str
    choices: tuple[int, ...]
    alternatives: tuple[tuple[int, ...], ...]


@dataclass(frozen=True)
class ScoredProduct:
    receipt_id: int
    product: Product
    targeted: bool
    answers: dict[str, list[Answer]]


def _paired_interval(groups: list[tuple[int, float]], seed: int) -> list[float] | None:
    if len(groups) < 2:
        return None
    rng = Random(seed)  # noqa: S311 - reproducible experiment
    estimates = []
    for _ in range(20_000):
        sample = rng.choices(groups, k=len(groups))
        estimates.append(sum(value for _, value in sample) / sum(count for count, _ in sample))
    estimates.sort()
    return [estimates[499], estimates[19_499]]


def _compare_product(
    row: ScoredProduct,
    candidate: str,
    baseline: str,
) -> tuple[list[int], Counter]:
    product = row.product
    assert product.review is not None
    truth = product.review.chosen
    index = product.index
    changes: Counter = Counter()
    deltas = []
    for base, trial in zip(row.answers[baseline], row.answers[candidate], strict=True):
        before = base.choices[index]
        after = trial.choices[index]
        delta = int(after == truth) - int(before == truth)
        deltas.append(delta)
        changes.update(
            {
                "baseline_correct": int(before == truth),
                "candidate_correct": int(after == truth),
                "errors_fixed": int(delta == 1),
                "errors_introduced": int(delta == -1),
                "changed_choices": int(before != after),
                "baseline_alternative_coverage": int(truth in base.alternatives[index]),
                "candidate_alternative_coverage": int(truth in trial.alternatives[index]),
                "baseline_suggestion_coverage": int(
                    before == truth or truth in base.alternatives[index],
                ),
                "candidate_suggestion_coverage": int(
                    after == truth or truth in trial.alternatives[index],
                ),
            },
        )
    return deltas, changes


def _comparison(
    rows: list[ScoredProduct],
    candidate: str,
    baseline: str,
    seed: int,
    *,
    interval: bool = False,
) -> dict:
    totals: Counter = Counter()
    groups: dict[int, list[float]] = defaultdict(list)
    pass_deltas = [0] * PASSES
    for row in rows:
        deltas, changes = _compare_product(row, candidate, baseline)
        totals.update(changes)
        groups[row.receipt_id].append(sum(deltas) / PASSES)
        for index, delta in enumerate(deltas):
            pass_deltas[index] += delta
    return {
        "products": len(rows),
        "receipts": len(groups),
        "average_counts": {key: value / PASSES for key, value in totals.items()},
        "gain": sum(pass_deltas) / (PASSES * len(rows)) if rows else None,
        "correct_count_delta_by_pass": pass_deltas,
        "paired_95_interval": (
            _paired_interval([(len(values), sum(values)) for values in groups.values()], seed)
            if interval
            else None
        ),
    }


def _review_is_edit(product: Product) -> bool:
    review = product.review
    return review is not None and review.chosen != review.previous


def _summarize(rows: list[ScoredProduct], common_category: int | None, seed: int) -> dict:
    segments = {
        "overall": rows,
        "edits": [r for r in rows if _review_is_edit(r.product)],
        "outside_common_category": [
            r for r in rows if r.product.review and r.product.review.chosen != common_category
        ],
    }
    return {
        f"{candidate}_vs_{baseline}": {
            segment: _comparison(
                group,
                candidate,
                baseline,
                seed,
                interval=segment == "overall",
            )
            for segment, group in segments.items()
        }
        for candidate, baseline in (
            ("type", "spelling"),
            ("contrast", "spelling"),
            ("contrast", "type"),
        )
    }


def _same_model(answers: dict[str, list[Answer]]) -> bool:
    return all(
        len({answer.model for answer in replies}) == 1
        for replies in zip(*answers.values(), strict=True)
    )


def _decision(comparisons: dict, missing: bool) -> dict[str, bool]:
    against_spelling = comparisons["contrast_vs_spelling"]
    overall = against_spelling["overall"]
    against_type = comparisons["contrast_vs_type"]["overall"]
    interval = overall["paired_95_interval"]
    type_interval = against_type["paired_95_interval"]
    return {
        "meets_production_threshold": (
            not missing
            and overall["gain"] is not None
            and overall["gain"] >= MINIMUM_GAIN
            and interval is not None
            and interval[0] > 0
            and (against_spelling["outside_common_category"]["gain"] or 0.0) > 0
        ),
        "repeatable_advantage_over_type": (
            not missing
            and type_interval is not None
            and type_interval[0] > 0
            and all(delta > 0 for delta in against_type["correct_count_delta_by_pass"])
        ),
    }


def summarize(
    receipts: list[Receipt],
    targeted: dict[int, set[str]],
    answers: dict[int, dict[str, list[Answer | None]]],
    seed: int,
) -> dict:
    """Use complete paired comparisons across both passes and report missing results."""
    reviewed = [p for receipt in receipts for p in receipt.products if p.review is not None]
    category_counts = Counter(p.review.chosen for p in reviewed if p.review is not None)
    common_category = min(
        category_counts,
        key=lambda cat: (-category_counts[cat], cat),
        default=None,
    )
    rows = []
    same_model_rows = []
    missing_arms: Counter = Counter(dict.fromkeys(STRATEGIES, 0))
    missing_receipts = set()
    for receipt in receipts:
        batch_id = receipt.batch.id
        products = [product for product in receipt.products if product.review is not None]
        if not products:
            continue
        complete = _complete_answers(answers.get(batch_id, {}), missing_arms)
        if complete is None:
            missing_receipts.add(receipt.batch.receipt_id)
            continue
        found = [
            ScoredProduct(
                receipt.batch.receipt_id,
                product,
                product.name in targeted[batch_id],
                complete,
            )
            for product in products
        ]
        rows.extend(found)
        if _same_model(complete):
            same_model_rows.extend(found)

    full = _summarize(rows, common_category, seed)
    # The other-items segment describes spillover only on affected receipts.
    affected_receipts = {
        receipt.batch.receipt_id for receipt in receipts if targeted[receipt.batch.id]
    }
    same_model = _summarize(same_model_rows, common_category, seed)
    _add_spillover(full, rows, affected_receipts, seed)
    _add_spillover(same_model, same_model_rows, affected_receipts, seed)

    product_count = sum(len(receipt.products) for receipt in receipts)
    return {
        "first_seen_products": product_count,
        "individually_reviewed": len(reviewed),
        "review_rate": len(reviewed) / product_count if product_count else None,
        "bulk_confirmations": sum(p.bulk_reviews for r in receipts for p in r.products),
        "later_individual_revisions": sum(p.later_reviews for r in receipts for p in r.products),
        "missing_receipts": len(missing_receipts),
        "missing_products": len(reviewed) - len(rows),
        "missing_batch_passes": dict(missing_arms),
        "most_common_category": common_category,
        "free_pool": full,
        "same_model": same_model,
        "decision": _decision(full, bool(missing_receipts)),
    }


def _complete_answers(
    replies: dict[str, list[Answer | None]],
    missing: Counter,
) -> dict[str, list[Answer]] | None:
    complete = {}
    for arm in STRATEGIES:
        available = [reply for reply in replies.get(arm, []) if reply is not None]
        missing[arm] += PASSES - len(available)
        complete[arm] = available
    return complete if all(len(available) == PASSES for available in complete.values()) else None


def _add_spillover(
    report: dict,
    rows: list[ScoredProduct],
    affected: set[int],
    seed: int,
) -> None:
    other = [r for r in rows if r.receipt_id in affected and not r.targeted]
    for label, metrics in report.items():
        candidate, baseline = label.split("_vs_")
        metrics["other_items_on_affected_receipts"] = _comparison(other, candidate, baseline, seed)
