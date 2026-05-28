"""
Event type normalizer.
Maps raw event-type codes from all sources to the canonical EventType enum.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from src.models import EventType

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ #
# Lookup tables                                                        #
# ------------------------------------------------------------------ #

# SWIFT MT564 / ISO 20022 CAEV (Corporate Action Event) codes
SWIFT_CODE_MAP: dict[str, EventType] = {
    # Cash dividend
    "DVCA": EventType.CASH_DIVIDEND,
    "DVOP": EventType.CASH_DIVIDEND,   # dividend option
    "INTR": EventType.CASH_DIVIDEND,   # interest payment
    # Stock events
    "SPLF": EventType.STOCK_SPLIT,     # stock split (forward)
    "SPLR": EventType.REVERSE_SPLIT,   # reverse split
    "BONU": EventType.STOCK_SPLIT,     # bonus issue / scrip
    # Corporate restructuring
    "MRGR": EventType.MERGER,
    "TEND": EventType.TENDER_OFFER,
    "RHDI": EventType.RIGHTS_ISSUE,    # rights issue
    "DRIP": EventType.CASH_DIVIDEND,   # dividend reinvestment
    "SPIN": EventType.SPIN_OFF,
    # Earnings
    "EARN": EventType.EARNINGS_ANNOUNCEMENT,
}

# Free-text keywords for LLM / EDGAR output
KEYWORD_MAP: list[tuple[re.Pattern, EventType]] = [
    (re.compile(r"cash\s+dividend|dividend\s+payment|quarterly\s+dividend", re.I), EventType.CASH_DIVIDEND),
    (re.compile(r"reverse\s+(stock\s+)?split", re.I), EventType.REVERSE_SPLIT),   # must precede stock split
    (re.compile(r"stock\s+split|share\s+split|forward\s+split", re.I), EventType.STOCK_SPLIT),
    (re.compile(r"merger|acquisition|acqui[rs]", re.I), EventType.MERGER),
    (re.compile(r"tender\s+offer", re.I), EventType.TENDER_OFFER),
    (re.compile(r"rights\s+(issue|offer|offering)", re.I), EventType.RIGHTS_ISSUE),
    (re.compile(r"spin.?off|spinoff", re.I), EventType.SPIN_OFF),
    (re.compile(r"earnings|eps|quarterly\s+results", re.I), EventType.EARNINGS_ANNOUNCEMENT),
]


def normalize_event_type(raw: Optional[str]) -> EventType:
    """
    Normalise a raw event-type string from any source into a canonical EventType.

    Priority:
      1. Exact match against SWIFT_CODE_MAP (upper-cased)
      2. Keyword regex scan against KEYWORD_MAP
      3. Fall back to EventType.UNKNOWN
    """
    if raw is None:
        return EventType.UNKNOWN

    upper = raw.strip().upper()

    # 1. Exact SWIFT / CAEV code lookup
    if upper in SWIFT_CODE_MAP:
        return SWIFT_CODE_MAP[upper]

    # 2. Keyword regex scan (use original casing for regex)
    for pattern, event_type in KEYWORD_MAP:
        if pattern.search(raw):
            return event_type

    logger.warning("Unrecognised event type code: %r — mapping to UNKNOWN", raw)
    return EventType.UNKNOWN
