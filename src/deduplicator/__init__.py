"""
Deduplicator / reconciler.
Groups records that describe the same real-world event and merges them
into a single consensus CorporateActionRecord.

Matching key: (isin or cusip or ticker) + event_type + ex_date proximity (≤2 business days)
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from src.models import (
    ConfidenceLevel,
    CorporateActionRecord,
    DataSource,
    EventType,
    ValidationError,
)

logger = logging.getLogger(__name__)

# Source trustworthiness ranking (higher = more trusted)
SOURCE_PRIORITY: Dict[DataSource, int] = {
    DataSource.ISO_20022: 3,
    DataSource.ISO_15022: 2,
    DataSource.ALPHA_VANTAGE: 1,
    DataSource.EDGAR: 0,
    DataSource.MANUAL: -1,
}

BUSINESS_DAY_TOLERANCE = 2  # days


def _date_proximity(d1: Optional[date], d2: Optional[date]) -> bool:
    """Return True if two dates are within BUSINESS_DAY_TOLERANCE calendar days."""
    if d1 is None or d2 is None:
        return True  # can't rule out a match on missing data
    return abs((d1 - d2).days) <= BUSINESS_DAY_TOLERANCE


def _security_key(record: CorporateActionRecord) -> Optional[str]:
    """Return a normalised security identifier for grouping."""
    if record.isin:
        return f"isin:{record.isin}"
    if record.cusip:
        return f"cusip:{record.cusip}"
    if record.ticker:
        return f"ticker:{record.ticker.upper()}"
    return None


def _group_records(
    records: List[CorporateActionRecord],
) -> List[List[CorporateActionRecord]]:
    """
    Cluster records that appear to describe the same event.
    Uses a simple single-pass greedy approach: for each record, find the first
    existing group whose representative matches on security key, event type, and
    date proximity.  If none found, start a new group.
    """
    groups: List[List[CorporateActionRecord]] = []

    for record in records:
        sec_key = _security_key(record)
        matched = False
        for group in groups:
            rep = group[0]
            if rep.event_type != record.event_type:
                continue
            if sec_key and _security_key(rep) and sec_key != _security_key(rep):
                continue
            if not _date_proximity(rep.ex_date, record.ex_date):
                continue
            if not _date_proximity(rep.effective_date, record.effective_date):
                continue
            group.append(record)
            matched = True
            break
        if not matched:
            groups.append([record])

    return groups


def _pick_value(field: str, records: List[CorporateActionRecord]):
    """
    For a given field, return the value from the highest-priority source.
    Also return whether any conflict was detected across sources.
    """
    values_by_priority: List[Tuple[int, object]] = []
    for rec in records:
        val = getattr(rec, field, None)
        if val is not None:
            priority = SOURCE_PRIORITY.get(rec.source, -1)
            values_by_priority.append((priority, val))

    if not values_by_priority:
        return None, False

    # Sort descending by priority
    values_by_priority.sort(key=lambda t: t[0], reverse=True)
    best_value = values_by_priority[0][1]

    # Detect conflict: any non-None value that differs from the best
    distinct_values = {str(v) for _, v in values_by_priority}
    conflict = len(distinct_values) > 1

    return best_value, conflict


def _merge_group(group: List[CorporateActionRecord]) -> CorporateActionRecord:
    """Merge a group of records describing the same event into one consensus record."""
    if len(group) == 1:
        r = group[0]
        r.record_id = r.record_id or str(uuid.uuid4())
        return r

    # Sort by source priority descending so the first record is the most trusted
    group_sorted = sorted(
        group,
        key=lambda r: SOURCE_PRIORITY.get(r.source, -1),
        reverse=True,
    )
    primary = group_sorted[0]

    scalar_fields = [
        "isin", "cusip", "ticker", "company_name",
        "announcement_date", "ex_date", "record_date", "payment_date", "effective_date",
        "amount", "currency", "ratio_from", "ratio_to",
        "eps_actual", "eps_estimate",
    ]

    conflicting: List[str] = []
    merged_values: Dict[str, object] = {}

    for field in scalar_fields:
        best_val, conflict = _pick_value(field, group_sorted)
        merged_values[field] = best_val
        if conflict:
            conflicting.append(field)
            logger.info(
                "Field conflict on %r for event %s/%s — using value from %s",
                field,
                primary.event_type,
                merged_values.get("isin") or merged_values.get("ticker"),
                primary.source,
            )

    confidence = (
        ConfidenceLevel.HIGH if not conflicting
        else ConfidenceLevel.MEDIUM
    )

    merged = CorporateActionRecord(
        record_id=str(uuid.uuid4()),
        source=primary.source,
        source_file=primary.source_file,
        source_message_id=primary.source_message_id,
        event_type=primary.event_type,
        event_type_raw=primary.event_type_raw,
        confidence=confidence,
        conflicting_fields=conflicting,
        merged_from_sources=[r.source_file or r.source.value for r in group],
        **merged_values,  # type: ignore[arg-type]
    )

    # Merge validation errors from all sources
    seen = set()
    for rec in group:
        for err in rec.validation_errors:
            key = (err.field, err.rule)
            if key not in seen:
                merged.validation_errors.append(err)
                seen.add(key)

    return merged


def deduplicate(
    records: List[CorporateActionRecord],
) -> Tuple[List[CorporateActionRecord], Dict[str, int]]:
    """
    Deduplicate and reconcile a list of canonical records.

    Returns:
        merged_records: one record per unique real-world event
        stats: summary statistics dict
    """
    groups = _group_records(records)
    merged: List[CorporateActionRecord] = []
    stats = {
        "input_records": len(records),
        "unique_events": len(groups),
        "duplicates_collapsed": len(records) - len(groups),
        "conflicts_found": 0,
    }

    for group in groups:
        consensus = _merge_group(group)
        merged.append(consensus)
        if consensus.conflicting_fields:
            stats["conflicts_found"] += 1

    logger.info(
        "Deduplication: %d records → %d unique events (%d duplicates, %d with conflicts)",
        stats["input_records"],
        stats["unique_events"],
        stats["duplicates_collapsed"],
        stats["conflicts_found"],
    )
    return merged, stats
