"""
Validator rules engine.
Takes a CorporateActionRecord and runs business-rule checks against it.
Each rule returns (passed: bool, field: str, rule_name: str, message: str).
"""

from __future__ import annotations

import logging
import re
from datetime import date
from decimal import Decimal
from typing import Callable, List, Tuple

from src.models import CorporateActionRecord, EventType, ValidationError

logger = logging.getLogger(__name__)

RuleResult = Tuple[bool, str, str, str]  # passed, field, rule, message
Rule = Callable[[CorporateActionRecord], RuleResult]


# ------------------------------------------------------------------ #
# Individual rules                                                     #
# ------------------------------------------------------------------ #

def rule_has_identifier(record: CorporateActionRecord) -> RuleResult:
    passed = any([record.isin, record.cusip, record.ticker])
    return passed, "isin/cusip/ticker", "identifier_required", \
        "At least one security identifier must be present"


def rule_isin_format(record: CorporateActionRecord) -> RuleResult:
    if record.isin is None:
        return True, "isin", "isin_format", "No ISIN to validate"
    passed = bool(re.match(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$", record.isin))
    return passed, "isin", "isin_format", f"ISIN must match ^[A-Z]{{2}}[A-Z0-9]{{9}}[0-9]$, got {record.isin!r}"


def rule_currency_format(record: CorporateActionRecord) -> RuleResult:
    if record.currency is None:
        return True, "currency", "currency_format", "No currency to validate"
    passed = bool(re.match(r"^[A-Z]{3}$", record.currency))
    return passed, "currency", "currency_format", \
        f"Currency must be a 3-letter ISO 4217 code, got {record.currency!r}"


def rule_dividend_has_amount(record: CorporateActionRecord) -> RuleResult:
    if record.event_type != EventType.CASH_DIVIDEND:
        return True, "amount", "dividend_amount", "N/A"
    passed = record.amount is not None and record.amount > Decimal("0")
    return passed, "amount", "dividend_amount", \
        "Cash dividend events must have a positive amount"


def rule_split_has_ratio(record: CorporateActionRecord) -> RuleResult:
    if record.event_type not in (EventType.STOCK_SPLIT, EventType.REVERSE_SPLIT):
        return True, "ratio", "split_ratio", "N/A"
    passed = (
        record.ratio_from is not None
        and record.ratio_to is not None
        and record.ratio_from > 0
        and record.ratio_to > 0
        and record.ratio_from != record.ratio_to
    )
    return passed, "ratio", "split_ratio", \
        "Stock split events must have positive, distinct ratio_from and ratio_to"


def rule_date_sequence(record: CorporateActionRecord) -> RuleResult:
    """ex_date <= record_date <= payment_date"""
    pairs = [
        (record.ex_date, record.record_date, "ex_date", "record_date"),
        (record.record_date, record.payment_date, "record_date", "payment_date"),
    ]
    for earlier, later, earlier_name, later_name in pairs:
        if earlier and later and earlier > later:
            return False, earlier_name, "date_sequence", \
                f"{earlier_name} ({earlier}) must not be after {later_name} ({later})"
    return True, "dates", "date_sequence", "Date sequence valid"


def rule_event_type_not_unknown(record: CorporateActionRecord) -> RuleResult:
    passed = record.event_type != EventType.UNKNOWN
    return passed, "event_type", "event_type_recognized", \
        f"Event type could not be mapped from raw value {record.event_type_raw!r}"


def rule_payment_date_not_in_past_for_announcement(record: CorporateActionRecord) -> RuleResult:
    """
    Soft sanity check: if we have an announcement_date and payment_date,
    payment should be on or after announcement.
    """
    if record.announcement_date and record.payment_date:
        passed = record.payment_date >= record.announcement_date
        return passed, "payment_date", "payment_after_announcement", \
            f"payment_date ({record.payment_date}) should not be before announcement_date ({record.announcement_date})"
    return True, "payment_date", "payment_after_announcement", "N/A"


# Ordered list of all rules to run
ALL_RULES: List[Rule] = [
    rule_has_identifier,
    rule_isin_format,
    rule_currency_format,
    rule_dividend_has_amount,
    rule_split_has_ratio,
    rule_date_sequence,
    rule_event_type_not_unknown,
    rule_payment_date_not_in_past_for_announcement,
]


# ------------------------------------------------------------------ #
# Public API                                                           #
# ------------------------------------------------------------------ #

def validate(record: CorporateActionRecord) -> CorporateActionRecord:
    """
    Run all business rules against *record* in-place.
    Appends failures to record.validation_errors.
    Returns the same record (mutated) for chaining.
    """
    # Reset errors accumulated during this pass (Pydantic model_validators
    # may have already added some; we keep those and add new ones from the
    # rules engine without duplicating).
    existing_rules = {(e.field, e.rule) for e in record.validation_errors}

    for rule in ALL_RULES:
        passed, field, rule_name, message = rule(record)
        if not passed and (field, rule_name) not in existing_rules:
            record.validation_errors.append(
                ValidationError(field=field, rule=rule_name, message=message)
            )
            existing_rules.add((field, rule_name))
            logger.debug("Validation failure [%s/%s]: %s", field, rule_name, message)

    return record
