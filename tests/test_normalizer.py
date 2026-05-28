"""Tests for the event type normalizer."""

import pytest

from src.models import EventType
from src.normalizer import normalize_event_type


@pytest.mark.parametrize("code,expected", [
    ("DVCA", EventType.CASH_DIVIDEND),
    ("SPLF", EventType.STOCK_SPLIT),
    ("SPLR", EventType.REVERSE_SPLIT),
    ("MRGR", EventType.MERGER),
    ("TEND", EventType.TENDER_OFFER),
    ("RHDI", EventType.RIGHTS_ISSUE),
    ("SPIN", EventType.SPIN_OFF),
    ("dvca", EventType.CASH_DIVIDEND),   # case-insensitive
])
def test_swift_codes(code, expected):
    assert normalize_event_type(code) == expected


@pytest.mark.parametrize("text,expected", [
    ("cash dividend payment", EventType.CASH_DIVIDEND),
    ("quarterly dividend", EventType.CASH_DIVIDEND),
    ("stock split 4-for-1", EventType.STOCK_SPLIT),
    ("3-for-1 forward split", EventType.STOCK_SPLIT),
    ("reverse stock split", EventType.REVERSE_SPLIT),
    ("merger agreement", EventType.MERGER),
    ("tender offer", EventType.TENDER_OFFER),
    ("rights offering", EventType.RIGHTS_ISSUE),
    ("spin-off distribution", EventType.SPIN_OFF),
    ("quarterly earnings results", EventType.EARNINGS_ANNOUNCEMENT),
])
def test_keyword_matching(text, expected):
    assert normalize_event_type(text) == expected


def test_unknown_code():
    assert normalize_event_type("GSPL") == EventType.UNKNOWN
    assert normalize_event_type("ZZZZ") == EventType.UNKNOWN


def test_none_returns_unknown():
    assert normalize_event_type(None) == EventType.UNKNOWN
