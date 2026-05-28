"""
ISO 15022 MT564 ingestor.
Parses tag-value flat-file messages and returns CorporateActionRecord instances.

MT564 structure (simplified):
  :16R:GENL
  :20C::CORP//<reference>
  :23G:<function>
  :22F::CAEV//<event-code>
  :16S:GENL
  :16R:USECU
  :35B:ISIN <isin>
  :16S:USECU
  :16R:CADETL
  :98A::XDTE//<YYYYMMDD>
  :98A::RDTE//<YYYYMMDD>
  :98A::PAYD//<YYYYMMDD>
  :92A::GRSS//<amount>
  :16S:CADETL
"""

from __future__ import annotations

import logging
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, List, Optional
from datetime import date

from src.models import CorporateActionRecord, DataSource
from src.normalizer import normalize_event_type

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ #
# Tag-value parsing                                                    #
# ------------------------------------------------------------------ #

# Match lines like  :20C::CORP//ABC123  or  :35B:ISIN US0378331005
TAG_RE = re.compile(r"^:(?P<tag>[0-9A-Z]+[A-Z]?)::?(?P<qualifier>[A-Z0-9/]*?)//(?P<value>.+)$|^:(?P<tag2>[0-9A-Z]+[A-Z]?):(?P<value2>.+)$")

YYYYMMDD_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")


def _parse_mt564_tags(text: str) -> Dict[str, List[str]]:
    """
    Parse MT564 text into a dict mapping tag identifiers to a list of values.
    Keys are formed as  'TAG:QUALIFIER'  or  'TAG'  when no qualifier.
    """
    tags: Dict[str, List[str]] = {}

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("-") or line.startswith("{"):
            continue
        m = TAG_RE.match(line)
        if not m:
            continue

        if m.group("tag"):
            qualifier = m.group("qualifier").strip("/")
            key = f"{m.group('tag')}:{qualifier}" if qualifier else m.group("tag")
            tags.setdefault(key, []).append(m.group("value").strip())
        elif m.group("tag2"):
            key = m.group("tag2")
            tags.setdefault(key, []).append(m.group("value2").strip())

    return tags


def _parse_date(text: Optional[str]) -> Optional[date]:
    if text is None:
        return None
    m = YYYYMMDD_RE.match(text.strip())
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    # ISO format fallback
    try:
        return date.fromisoformat(text.strip()[:10])
    except (ValueError, TypeError):
        logger.warning("Cannot parse MT564 date: %r", text)
        return None


def _parse_decimal(text: Optional[str]) -> Optional[Decimal]:
    if text is None:
        return None
    # MT564 uses comma as decimal separator in some variants
    cleaned = text.replace(",", ".").strip()
    # Remove trailing non-numeric characters like currency codes glued on
    cleaned = re.sub(r"[A-Z]+$", "", cleaned).strip()
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        logger.warning("Cannot parse MT564 decimal: %r", text)
        return None


def _get(tags: Dict[str, List[str]], *keys: str) -> Optional[str]:
    for key in keys:
        vals = tags.get(key)
        if vals:
            return vals[0]
    return None


def _parse_isin_from_35b(value: str) -> Optional[str]:
    """Extract ISIN from :35B: value like 'ISIN US0378331005 AAPL'."""
    m = re.match(r"ISIN\s+([A-Z]{2}[A-Z0-9]{9}[0-9])", value, re.I)
    return m.group(1) if m else None


def _parse_cusip_from_35b(value: str) -> Optional[str]:
    """Extract CUSIP from :35B: value like 'CUSIP 037833100'."""
    m = re.match(r"CUSIP\s+([0-9A-Z]{9})", value, re.I)
    return m.group(1) if m else None


def _parse_ticker_from_35b(value: str) -> Optional[str]:
    """Extract ticker symbol if present after ISIN/CUSIP in :35B:."""
    # e.g. 'ISIN US0378331005 AAPL' — last token is ticker
    parts = value.split()
    if len(parts) >= 3:
        return parts[-1]
    return None


# ------------------------------------------------------------------ #
# Single-message parser                                                #
# ------------------------------------------------------------------ #

def _parse_single_message(
    text: str, filepath: Path, msg_index: int
) -> Optional[CorporateActionRecord]:
    tags = _parse_mt564_tags(text)

    if not tags:
        return None

    # Message reference
    msg_id = _get(tags, "20C:CORP", "20C:SEME", "20C")

    # Event type  :22F::CAEV//<code>
    evt_raw = _get(tags, "22F:CAEV", "22F")

    # Security identifier  :35B:
    sec_raw = _get(tags, "35B")
    isin = _parse_isin_from_35b(sec_raw) if sec_raw else None
    cusip = _parse_cusip_from_35b(sec_raw) if sec_raw else None
    ticker = _parse_ticker_from_35b(sec_raw) if sec_raw else None

    # Company name  :36B: or :13A: — often absent; use :20C:ISSU
    company_name = _get(tags, "20C:ISSU")

    # Dates  :98A::<qualifier>//YYYYMMDD
    ex_date = _parse_date(_get(tags, "98A:XDTE", "98A:EXDT"))
    record_date = _parse_date(_get(tags, "98A:RDTE", "98A:RECO"))
    payment_date = _parse_date(_get(tags, "98A:PAYD", "98A:VALU"))
    announcement_date = _parse_date(_get(tags, "98A:ANOU", "98A:ANNO"))
    effective_date = _parse_date(_get(tags, "98A:EFFD"))

    # Cash amount  :92A::GRSS//  or  :92A::NETT//
    amt_raw = _get(tags, "92A:GRSS", "92A:NETT", "92A")
    amount = _parse_decimal(amt_raw)

    # Currency  :11A::PACU//  or  :11A::DENO//
    currency = _get(tags, "11A:PACU", "11A:DENO", "11A")
    if currency:
        currency = currency[:3].upper()

    # Ratio  :92F::NEWO//  (new / old)  or  :92A::ADEX
    ratio_to_raw = _get(tags, "92F:NEWO", "92A:NEWO")
    ratio_from_raw = _get(tags, "92F:UNDO", "92A:UNDO")
    ratio_to = _parse_decimal(ratio_to_raw)
    ratio_from = _parse_decimal(ratio_from_raw)

    event_type = normalize_event_type(evt_raw)

    return CorporateActionRecord(
        source=DataSource.ISO_15022,
        source_file=str(filepath),
        source_message_id=msg_id or f"msg_{msg_index}",
        event_type=event_type,
        event_type_raw=evt_raw,
        isin=isin,
        cusip=cusip,
        ticker=ticker,
        company_name=company_name,
        announcement_date=announcement_date,
        ex_date=ex_date,
        record_date=record_date,
        payment_date=payment_date,
        effective_date=effective_date,
        amount=amount,
        currency=currency,
        ratio_from=ratio_from,
        ratio_to=ratio_to,
    )


# ------------------------------------------------------------------ #
# Public API                                                           #
# ------------------------------------------------------------------ #

def parse_mt564_file(filepath: Path) -> List[CorporateActionRecord]:
    """
    Parse a file containing one or more MT564 messages.
    Messages are separated by lines starting with '{1:' (SWIFT header block)
    or by '----' separator lines.
    """
    records: List[CorporateActionRecord] = []
    content = filepath.read_text(encoding="utf-8", errors="replace")

    # Split on SWIFT header blocks or separator lines
    message_blocks = re.split(r"(?=\{1:)|(?:^-{3,}$)", content, flags=re.MULTILINE)

    for idx, block in enumerate(message_blocks):
        block = block.strip()
        if len(block) < 10:
            continue
        try:
            record = _parse_single_message(block, filepath, idx)
            if record is not None:
                records.append(record)
        except Exception as exc:  # noqa: BLE001
            logger.error("Error parsing MT564 block %d in %s: %s", idx, filepath, exc)

    logger.info("Parsed %d record(s) from %s", len(records), filepath.name)
    return records
