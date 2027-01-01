"""Tests for comparing stored receipt items with the printed receipt total."""

from decimal import Decimal

import allure
import pytest

from dinary.background.classification.journal import JournalReconciliation, reconcile_journal


@allure.epic("Receipts")
@allure.feature("Background tasks")
class TestReconcileJournal:
    @pytest.mark.parametrize(
        ("receipt_total", "items_total", "expected"),
        [
            pytest.param(120.0, 120.0, JournalReconciliation(), id="equal"),
            pytest.param(120.0, 100.5, JournalReconciliation(Decimal("19.50")), id="short"),
            pytest.param(120.0, 0, JournalReconciliation(Decimal("120.00")), id="no-items"),
            pytest.param(
                120.0,
                130.0,
                JournalReconciliation(Decimal("120.00"), discard_items=True),
                id="excess",
            ),
            pytest.param(0.3, 0.1 + 0.2, JournalReconciliation(), id="float-noise"),
            pytest.param(10.0, 9.996, JournalReconciliation(), id="rounds-up-to-equal"),
            pytest.param(10.0, 10.004, JournalReconciliation(), id="rounds-down-to-equal"),
            pytest.param(
                10.0, 9.994, JournalReconciliation(Decimal("0.01")), id="rounds-down-to-short"
            ),
            pytest.param(
                10.0,
                10.006,
                JournalReconciliation(Decimal("10.00"), discard_items=True),
                id="rounds-up-to-excess",
            ),
        ],
    )
    def test_totals_are_compared_to_the_cent(self, receipt_total, items_total, expected):
        assert reconcile_journal(receipt_total, items_total) == expected
