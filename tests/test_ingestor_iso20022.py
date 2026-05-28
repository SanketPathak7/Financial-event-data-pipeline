"""Tests for the ISO 20022 seev.031 ingestor."""

from pathlib import Path

import pytest

from src.ingestors.iso20022 import parse_seev031_file
from src.models import EventType, DataSource


DATA_DIR = Path(__file__).parent.parent / "data" / "raw" / "seev031"


def test_parse_aapl_split():
    records = parse_seev031_file(DATA_DIR / "aapl_split_2020.xml")
    assert len(records) == 1
    r = records[0]
    assert r.source == DataSource.ISO_20022
    assert r.event_type == EventType.STOCK_SPLIT
    assert r.isin == "US0378331005"
    assert r.ticker == "AAPL"
    assert str(r.ratio_to) == "4"
    assert str(r.ratio_from) == "1"


def test_parse_tsla_split():
    records = parse_seev031_file(DATA_DIR / "tsla_split_2022.xml")
    assert len(records) == 1
    r = records[0]
    assert r.isin == "US88160R1014"
    assert r.event_type == EventType.STOCK_SPLIT
    assert str(r.ratio_to) == "3"


def test_parse_msft_dividend():
    records = parse_seev031_file(DATA_DIR / "msft_dividend_2023.xml")
    assert len(records) == 1
    r = records[0]
    assert r.event_type == EventType.CASH_DIVIDEND
    assert r.currency == "USD"
    assert float(r.amount) == pytest.approx(0.75)


def test_parse_bad_event_code():
    from src.validator import validate
    records = parse_seev031_file(DATA_DIR / "googl_split_2022_bad_code.xml")
    assert len(records) == 1
    r = records[0]
    assert r.event_type_raw == "GSPL"
    # Validator rules engine should flag UNKNOWN event type
    validate(r)
    assert not r.is_valid()
    assert any(e.rule == "event_type_recognized" for e in r.validation_errors)


def test_parse_messy_no_isin():
    records = parse_seev031_file(DATA_DIR / "pxd_merger_2023_messy.xml")
    assert len(records) == 1
    r = records[0]
    assert r.isin is None
    assert r.ticker == "PXD"
