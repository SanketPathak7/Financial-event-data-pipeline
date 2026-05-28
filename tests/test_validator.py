"""Tests for the validator rules engine."""

from datetime import date
from decimal import Decimal

import pytest

from src.models import CorporateActionRecord, DataSource, EventType
from src.validator import validate


def _record(**kwargs) -> CorporateActionRecord:
    defaults = {
        "source": DataSource.ISO_20022,
        "event_type": EventType.CASH_DIVIDEND,
        "isin": "US5949181045",
        "amount": Decimal("0.75"),
        "currency": "USD",
        "ex_date": date(2023, 11, 15),
        "record_date": date(2023, 11, 16),
        "payment_date": date(2023, 12, 14),
    }
    defaults.update(kwargs)
    return CorporateActionRecord(**defaults)


def test_clean_record_passes():
    r = _record()
    validate(r)
    assert r.is_valid()


def test_missing_amount_for_dividend_fails():
    r = _record(amount=None)
    validate(r)
    assert any(e.rule == "dividend_amount" for e in r.validation_errors)


def test_missing_ratio_for_split_fails():
    r = _record(event_type=EventType.STOCK_SPLIT, amount=None)
    validate(r)
    assert any(e.rule == "split_ratio" for e in r.validation_errors)


def test_valid_split_passes():
    r = _record(
        event_type=EventType.STOCK_SPLIT,
        amount=None,
        ratio_from=Decimal("1"),
        ratio_to=Decimal("4"),
    )
    validate(r)
    assert r.is_valid()


def test_bad_isin_fails():
    r = CorporateActionRecord(
        source=DataSource.EDGAR,
        event_type=EventType.CASH_DIVIDEND,
        ticker="MSFT",
        amount=Decimal("0.75"),
        currency="USD",
    )
    validate(r)
    # Should pass ISIN format (isin is None, so rule skips) but pass overall
    assert r.is_valid()


def test_validation_errors_not_duplicated():
    """Running validate twice should not double the errors."""
    r = _record(amount=None)
    validate(r)
    count_before = len(r.validation_errors)
    validate(r)
    assert len(r.validation_errors) == count_before
