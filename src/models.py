"""
Canonical data models for the Financial Event Data Pipeline.
All ingestors map their source formats to these Pydantic models.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class EventType(str, Enum):
    CASH_DIVIDEND = "CASH_DIVIDEND"
    STOCK_SPLIT = "STOCK_SPLIT"
    REVERSE_SPLIT = "REVERSE_SPLIT"
    MERGER = "MERGER"
    TENDER_OFFER = "TENDER_OFFER"
    RIGHTS_ISSUE = "RIGHTS_ISSUE"
    SPIN_OFF = "SPIN_OFF"
    EARNINGS_ANNOUNCEMENT = "EARNINGS_ANNOUNCEMENT"
    UNKNOWN = "UNKNOWN"


class ConfidenceLevel(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class DataSource(str, Enum):
    ISO_15022 = "ISO_15022"
    ISO_20022 = "ISO_20022"
    EDGAR = "EDGAR"
    ALPHA_VANTAGE = "ALPHA_VANTAGE"
    MANUAL = "MANUAL"


class ValidationError(BaseModel):
    field: str
    rule: str
    message: str


class CorporateActionRecord(BaseModel):
    """
    Canonical representation of a corporate action event.
    All source formats (MT564, seev.031, EDGAR 8-K) normalise into this model.
    """

    # Identifiers
    record_id: Optional[str] = None
    source: DataSource
    source_file: Optional[str] = None
    source_message_id: Optional[str] = None

    # Security identification
    isin: Optional[str] = None
    cusip: Optional[str] = None
    ticker: Optional[str] = None
    company_name: Optional[str] = None

    # Event classification
    event_type: EventType
    event_type_raw: Optional[str] = None  # original code before normalisation

    # Key dates
    announcement_date: Optional[date] = None
    ex_date: Optional[date] = None
    record_date: Optional[date] = None
    payment_date: Optional[date] = None
    effective_date: Optional[date] = None

    # Financial details
    amount: Optional[Decimal] = None
    currency: Optional[str] = None
    ratio_from: Optional[Decimal] = None  # e.g. 1 (old share)
    ratio_to: Optional[Decimal] = None    # e.g. 4 (new shares per old)

    # Earnings-specific
    eps_actual: Optional[Decimal] = None
    eps_estimate: Optional[Decimal] = None

    # Quality & provenance
    confidence: ConfidenceLevel = ConfidenceLevel.HIGH
    validation_errors: List[ValidationError] = Field(default_factory=list)
    conflicting_fields: List[str] = Field(default_factory=list)
    merged_from_sources: List[str] = Field(default_factory=list)

    # ------------------------------------------------------------------ #
    # Validators                                                           #
    # ------------------------------------------------------------------ #

    @field_validator("isin")
    @classmethod
    def validate_isin(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        pattern = r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$"
        if not re.match(pattern, v):
            raise ValueError(f"Invalid ISIN format: {v!r}")
        return v

    @field_validator("cusip")
    @classmethod
    def validate_cusip(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if not re.match(r"^[0-9A-Z]{9}$", v):
            raise ValueError(f"Invalid CUSIP format: {v!r}")
        return v

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if not re.match(r"^[A-Z]{3}$", v):
            raise ValueError(f"Currency must be a 3-letter ISO code, got: {v!r}")
        return v

    @model_validator(mode="after")
    def validate_date_sequencing(self) -> "CorporateActionRecord":
        dates = {
            "ex_date": self.ex_date,
            "record_date": self.record_date,
            "payment_date": self.payment_date,
        }
        if dates["ex_date"] and dates["record_date"]:
            if dates["ex_date"] > dates["record_date"]:
                self.validation_errors.append(
                    ValidationError(
                        field="ex_date",
                        rule="date_sequence",
                        message=f"ex_date ({self.ex_date}) must not be after record_date ({self.record_date})",
                    )
                )
        if dates["record_date"] and dates["payment_date"]:
            if dates["record_date"] > dates["payment_date"]:
                self.validation_errors.append(
                    ValidationError(
                        field="record_date",
                        rule="date_sequence",
                        message=f"record_date ({self.record_date}) must not be after payment_date ({self.payment_date})",
                    )
                )
        return self

    @model_validator(mode="after")
    def validate_split_ratio(self) -> "CorporateActionRecord":
        if self.event_type in (EventType.STOCK_SPLIT, EventType.REVERSE_SPLIT):
            if self.ratio_from is not None and self.ratio_to is not None:
                if self.ratio_from <= 0 or self.ratio_to <= 0:
                    self.validation_errors.append(
                        ValidationError(
                            field="ratio",
                            rule="ratio_positive",
                            message="ratio_from and ratio_to must both be positive",
                        )
                    )
                if self.ratio_from == self.ratio_to:
                    self.validation_errors.append(
                        ValidationError(
                            field="ratio",
                            rule="ratio_differs",
                            message="ratio_from and ratio_to must differ for a split event",
                        )
                    )
        return self

    @model_validator(mode="after")
    def validate_security_identifier(self) -> "CorporateActionRecord":
        if self.isin is None and self.cusip is None and self.ticker is None:
            self.validation_errors.append(
                ValidationError(
                    field="isin/cusip/ticker",
                    rule="identifier_required",
                    message="At least one security identifier (ISIN, CUSIP, or ticker) is required",
                )
            )
        return self

    def is_valid(self) -> bool:
        return len(self.validation_errors) == 0

    def add_validation_error(self, field: str, rule: str, message: str) -> None:
        self.validation_errors.append(
            ValidationError(field=field, rule=rule, message=message)
        )
