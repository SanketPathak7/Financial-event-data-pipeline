"""
ISO 20022 seev.031 (CorporateActionNotificationV09) ingestor.
Parses XML files and returns CorporateActionRecord instances.
"""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import List, Optional
from datetime import date

from lxml import etree

from src.models import CorporateActionRecord, DataSource
from src.normalizer import normalize_event_type

logger = logging.getLogger(__name__)

# Namespace used in seev.031 documents (may vary — we strip it for robustness)
CAEV_NS = "{urn:iso:std:iso:20022:tech:xsd:seev.031.001.09}"

def _strip_ns(tag: str) -> str:
    """Remove XML namespace prefix from a tag name."""
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def _find_text(element: etree._Element, *paths: str) -> Optional[str]:
    """Try each XPath path in order and return the first non-empty text found."""
    for path in paths:
        found = element.find(path)
        if found is not None and found.text:
            return found.text.strip()
    return None


def _parse_date(text: Optional[str]) -> Optional[date]:
    if text is None:
        return None
    try:
        # ISO 8601: YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS
        return date.fromisoformat(text[:10])
    except (ValueError, TypeError):
        logger.warning("Cannot parse date: %r", text)
        return None


def _parse_decimal(text: Optional[str]) -> Optional[Decimal]:
    if text is None:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        logger.warning("Cannot parse decimal: %r", text)
        return None


def _build_xpath(tag: str) -> str:
    """Build an XPath that matches both namespaced and non-namespaced versions."""
    return f".//{tag}"


def parse_seev031_file(filepath: Path) -> List[CorporateActionRecord]:
    """
    Parse a single seev.031 XML file.
    One file may contain multiple CrprtActnNtfctn elements.
    """
    records: List[CorporateActionRecord] = []

    try:
        tree = etree.parse(str(filepath))
    except etree.XMLSyntaxError as exc:
        logger.error("XML parse error in %s: %s", filepath, exc)
        return records

    root = tree.getroot()

    # Support both namespaced and non-namespaced documents
    notifications = root.findall(".//{*}CrprtActnNtfctn")
    if not notifications:
        notifications = [root]  # treat whole doc as one notification

    for notif in notifications:
        try:
            record = _parse_notification(notif, filepath)
            records.append(record)
        except Exception as exc:  # noqa: BLE001
            logger.error("Error parsing notification in %s: %s", filepath, exc)

    logger.info("Parsed %d record(s) from %s", len(records), filepath.name)
    return records


def _parse_notification(
    notif: etree._Element, filepath: Path
) -> CorporateActionRecord:
    """Extract fields from one CrprtActnNtfctn element."""

    # Message reference
    msg_id = _find_text(notif, ".//{*}MsgId", ".//MsgId")

    # Event type
    evt_raw = (
        _find_text(notif, ".//{*}EvtTp/{*}Cd", ".//EvtTp/Cd")
        or _find_text(notif, ".//{*}EvtTp", ".//EvtTp")
    )

    # Security identifiers
    isin = _find_text(notif, ".//{*}ISIN", ".//ISIN")
    cusip = None  # seev.031 doesn't typically carry CUSIP
    ticker = _find_text(notif, ".//{*}TckrSymb", ".//TckrSymb")
    company_name = _find_text(notif, ".//{*}Nm", ".//Nm")

    # Dates — seev.031 uses DtDt/Dt children
    ex_date_text = (
        _find_text(notif, ".//{*}XDvddDt/{*}Dt", ".//XDvddDt/Dt")
        or _find_text(notif, ".//{*}ExDvddDt/{*}Dt", ".//ExDvddDt/Dt")
    )
    record_date_text = (
        _find_text(notif, ".//{*}RcrdDt/{*}Dt", ".//RcrdDt/Dt")
    )
    payment_date_text = (
        _find_text(notif, ".//{*}PmtDt/{*}Dt", ".//PmtDt/Dt")
    )
    announcement_date_text = (
        _find_text(notif, ".//{*}AnncmntDt/{*}Dt", ".//AnncmntDt/Dt")
    )
    effective_date_text = (
        _find_text(notif, ".//{*}EfctvDt/{*}Dt", ".//EfctvDt/Dt")
    )

    # Cash amount
    amt_element = notif.find(".//{*}GrssCshAmtPerShr/{*}Amt")
    if amt_element is None:
        amt_element = notif.find(".//GrssCshAmtPerShr/Amt")
    if amt_element is None:
        amt_element = notif.find(".//{*}CshAmtPerShr/{*}Amt")
    if amt_element is None:
        amt_element = notif.find(".//CshAmtPerShr/Amt")
    amt_text = amt_element.text.strip() if amt_element is not None and amt_element.text else None
    currency = None
    if amt_element is not None:
        # Ccy may appear as bare attr or namespaced
        currency = amt_element.get("Ccy") or amt_element.get("{urn:iso:std:iso:20022:tech:xsd:seev.031.001.09}Ccy")

    # Split ratio
    ratio_new = _find_text(notif, ".//{*}NewDnmtn", ".//NewDnmtn")  # new denomination / ratio_to
    ratio_old = _find_text(notif, ".//{*}PrvsDnmtn", ".//PrvsDnmtn")  # old denomination / ratio_from

    event_type = normalize_event_type(evt_raw)

    return CorporateActionRecord(
        source=DataSource.ISO_20022,
        source_file=str(filepath),
        source_message_id=msg_id,
        event_type=event_type,
        event_type_raw=evt_raw,
        isin=isin,
        cusip=cusip,
        ticker=ticker,
        company_name=company_name,
        announcement_date=_parse_date(announcement_date_text),
        ex_date=_parse_date(ex_date_text),
        record_date=_parse_date(record_date_text),
        payment_date=_parse_date(payment_date_text),
        effective_date=_parse_date(effective_date_text),
        amount=_parse_decimal(amt_text),
        currency=currency,
        ratio_from=_parse_decimal(ratio_old),
        ratio_to=_parse_decimal(ratio_new),
    )
