"""Tests for the deduplicator."""

from datetime import date
from decimal import Decimal

import pytest

from src.deduplicator import deduplicate
from src.models import (
    CorporateActionRecord,
    ConfidenceLevel,
    DataSource,
    EventType,
)


def _dividend(source: DataSource, payment_date: str, amount: str = "0.75") -> CorporateActionRecord:
    return CorporateActionRecord(
        source=source,
        event_type=EventType.CASH_DIVIDEND,
        isin="US5949181045",
        ticker="MSFT",
        ex_date=date(2023, 11, 15),
        record_date=date(2023, 11, 16),
        payment_date=date.fromisoformat(payment_date),
        amount=Decimal(amount),
        currency="USD",
    )


def test_no_duplicates_returns_all():
    r1 = CorporateActionRecord(
        source=DataSource.ISO_20022,
        event_type=EventType.STOCK_SPLIT,
        isin="US0378331005",
        ex_date=date(2020, 8, 24),
    )
    r2 = CorporateActionRecord(
        source=DataSource.ISO_20022,
        event_type=EventType.CASH_DIVIDEND,
        isin="US5949181045",
        ex_date=date(2023, 11, 15),
        amount=Decimal("0.75"),
        currency="USD",
    )
    merged, stats = deduplicate([r1, r2])
    assert len(merged) == 2
    assert stats["duplicates_collapsed"] == 0


def test_exact_duplicate_collapsed():
    r1 = _dividend(DataSource.ISO_20022, "2023-12-14")
    r2 = _dividend(DataSource.ISO_15022, "2023-12-14")
    merged, stats = deduplicate([r1, r2])
    assert len(merged) == 1
    assert stats["duplicates_collapsed"] == 1
    assert stats["conflicts_found"] == 0
    assert merged[0].confidence == ConfidenceLevel.HIGH


def test_conflict_detected():
    r1 = _dividend(DataSource.ISO_20022, "2023-12-14")  # correct payment date
    r2 = _dividend(DataSource.ISO_15022, "2023-12-15")  # slightly different
    merged, stats = deduplicate([r1, r2])
    assert len(merged) == 1
    assert stats["conflicts_found"] == 1
    assert merged[0].confidence == ConfidenceLevel.MEDIUM
    assert "payment_date" in merged[0].conflicting_fields


def test_high_priority_source_wins_conflict():
    r1 = _dividend(DataSource.ISO_20022, "2023-12-14", amount="0.75")   # priority 3
    r2 = _dividend(DataSource.EDGAR, "2023-12-14", amount="0.70")        # priority 0
    merged, stats = deduplicate([r1, r2])
    # ISO 20022 should win
    assert float(merged[0].amount) == pytest.approx(0.75)


def test_merged_from_sources_populated():
    r1 = _dividend(DataSource.ISO_20022, "2023-12-14")
    r2 = _dividend(DataSource.EDGAR, "2023-12-14")
    merged, _ = deduplicate([r1, r2])
    assert len(merged[0].merged_from_sources) == 2
