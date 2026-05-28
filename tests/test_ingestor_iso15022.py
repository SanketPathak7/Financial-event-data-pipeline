"""Tests for the ISO 15022 MT564 ingestor."""

from pathlib import Path

import pytest

from src.ingestors.iso15022 import parse_mt564_file
from src.models import EventType, DataSource


DATA_DIR = Path(__file__).parent.parent / "data" / "raw" / "mt564"


def test_parse_aapl_split():
    records = parse_mt564_file(DATA_DIR / "aapl_split_2020.txt")
    assert len(records) == 1
    r = records[0]
    assert r.source == DataSource.ISO_15022
    assert r.event_type == EventType.STOCK_SPLIT
    assert r.isin == "US0378331005"
    assert r.ticker == "AAPL"
    assert str(r.ratio_to) == "4"


def test_parse_msft_dividend():
    records = parse_mt564_file(DATA_DIR / "msft_dividend_2023.txt")
    assert len(records) == 1
    r = records[0]
    assert r.event_type == EventType.CASH_DIVIDEND
    assert r.currency == "USD"
    assert float(r.amount) == pytest.approx(0.75)


def test_parse_multi_message_file():
    records = parse_mt564_file(DATA_DIR / "tsla_split_and_msft_dupe.txt")
    assert len(records) == 2
    event_types = {r.event_type for r in records}
    assert EventType.STOCK_SPLIT in event_types
    assert EventType.CASH_DIVIDEND in event_types


def test_parse_merger_and_dividend():
    records = parse_mt564_file(DATA_DIR / "merger_and_aapl_dividend.txt")
    assert len(records) == 2
    tickers = {r.ticker for r in records}
    assert "AAPL" in tickers
