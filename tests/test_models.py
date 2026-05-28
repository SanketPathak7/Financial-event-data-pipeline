"""Tests for the canonical model and Pydantic validators."""

from decimal import Decimal
from datetime import date

import pytest

from src.models import (
    CorporateActionRecord,
    ConfidenceLevel,
    DataSource,
    EventType,
    ValidationError,
)


def _base(**kwargs) -> dict:
    defaults = {
        "source": DataSource.ISO_20022,
        "event_type": EventType.CASH_DIVIDEND,
        "ticker": "AAPL",
    }
    defaults.update(kwargs)
    return defaults


# ------------------------------------------------------------------ #
# ISIN validation                                                      #
# ------------------------------------------------------------------ #

def test_valid_isin():
    r = CorporateActionRecord(**_base(isin="US0378331005"))
    assert r.isin == "US0378331005"


def test_invalid_isin_raises():
    with pytest.raises(Exception):
        CorporateActionRecord(**_base(isin="BADISIN"))


# ------------------------------------------------------------------ #
# Currency validation                                                  #
# ------------------------------------------------------------------ #

def test_valid_currency():
    r = CorporateActionRecord(**_base(currency="USD"))
    assert r.currency == "USD"


def test_invalid_currency_raises():
    with pytest.raises(Exception):
        CorporateActionRecord(**_base(currency="dollars"))


# ------------------------------------------------------------------ #
# Date sequencing                                                      #
# ------------------------------------------------------------------ #

def test_valid_date_sequence():
    r = CorporateActionRecord(
        **_base(
            ex_date=date(2023, 11, 15),
            record_date=date(2023, 11, 16),
            payment_date=date(2023, 12, 14),
        )
    )
    assert r.is_valid()


def test_ex_date_after_record_date_adds_error():
    r = CorporateActionRecord(
        **_base(
            ex_date=date(2023, 11, 20),
            record_date=date(2023, 11, 15),
        )
    )
    assert not r.is_valid()
    assert any(e.rule == "date_sequence" for e in r.validation_errors)


def test_record_date_after_payment_date_adds_error():
    r = CorporateActionRecord(
        **_base(
            record_date=date(2023, 12, 20),
            payment_date=date(2023, 12, 14),
        )
    )
    assert not r.is_valid()


# ------------------------------------------------------------------ #
# Split ratio                                                          #
# ------------------------------------------------------------------ #

def test_valid_split_ratio():
    r = CorporateActionRecord(
        **_base(
            event_type=EventType.STOCK_SPLIT,
            ratio_from=Decimal("1"),
            ratio_to=Decimal("4"),
        )
    )
    assert r.is_valid()


def test_equal_split_ratio_adds_error():
    r = CorporateActionRecord(
        **_base(
            event_type=EventType.STOCK_SPLIT,
            ratio_from=Decimal("1"),
            ratio_to=Decimal("1"),
        )
    )
    assert any(e.rule == "ratio_differs" for e in r.validation_errors)


# ------------------------------------------------------------------ #
# Identifier requirement                                               #
# ------------------------------------------------------------------ #

def test_no_identifier_adds_error():
    r = CorporateActionRecord(
        source=DataSource.ISO_20022,
        event_type=EventType.CASH_DIVIDEND,
    )
    assert any(e.rule == "identifier_required" for e in r.validation_errors)


def test_cusip_only_is_valid():
    r = CorporateActionRecord(
        source=DataSource.ISO_15022,
        event_type=EventType.MERGER,
        cusip="723787107",
    )
    assert r.cusip == "723787107"
