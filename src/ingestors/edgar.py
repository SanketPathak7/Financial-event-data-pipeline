"""
SEC EDGAR 8-K ingestor.
Downloads or reads local HTML 8-K filings and uses an LLM to extract
structured corporate action data from the free-text prose.

LLM backend: OpenAI (gpt-4o-mini by default) or Anthropic Claude.
Set OPENAI_API_KEY or ANTHROPIC_API_KEY in your environment.
If neither key is available, falls back to regex-based heuristic extraction.
"""

from __future__ import annotations

import json
import logging
import os
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import date

from src.models import CorporateActionRecord, DataSource
from src.normalizer import normalize_event_type

logger = logging.getLogger(__name__)

EXTRACTION_SCHEMA = {
    "event_type": "string — one of: cash_dividend, stock_split, reverse_split, merger, tender_offer, rights_issue, spin_off, earnings_announcement, unknown",
    "company_name": "string",
    "ticker": "string — stock ticker symbol",
    "isin": "string or null",
    "effective_date": "string YYYY-MM-DD or null",
    "ex_date": "string YYYY-MM-DD or null",
    "record_date": "string YYYY-MM-DD or null",
    "payment_date": "string YYYY-MM-DD or null",
    "announcement_date": "string YYYY-MM-DD or null",
    "amount": "number or null — cash amount per share",
    "currency": "string ISO 4217 3-letter code or null",
    "ratio_from": "number or null — old share count in split ratio",
    "ratio_to": "number or null — new share count in split ratio",
}

EXTRACTION_PROMPT_TEMPLATE = """
You are a financial data extraction engine. Extract corporate action details from the SEC 8-K filing text below.
Return ONLY a valid JSON object conforming exactly to the schema. Use null for missing fields.

Schema:
{schema}

Filing text:
{text}

JSON output:
""".strip()

# ------------------------------------------------------------------ #
# Text cleaning                                                        #
# ------------------------------------------------------------------ #

def _strip_html(html: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _truncate(text: str, max_chars: int = 8000) -> str:
    """Truncate text to avoid exceeding LLM context limits."""
    return text[:max_chars] if len(text) > max_chars else text


# ------------------------------------------------------------------ #
# LLM extraction                                                       #
# ------------------------------------------------------------------ #

def _extract_with_openai(text: str) -> Optional[Dict[str, Any]]:
    try:
        from openai import OpenAI  # type: ignore
    except ImportError:
        logger.debug("openai package not installed")
        return None

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None

    client = OpenAI(api_key=api_key)
    prompt = EXTRACTION_PROMPT_TEMPLATE.format(
        schema=json.dumps(EXTRACTION_SCHEMA, indent=2),
        text=_truncate(text),
    )
    try:
        response = client.chat.completions.create(
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            response_format={"type": "json_object"},
        )
        return json.loads(response.choices[0].message.content)
    except Exception as exc:  # noqa: BLE001
        logger.warning("OpenAI extraction failed: %s", exc)
        return None


def _extract_with_anthropic(text: str) -> Optional[Dict[str, Any]]:
    try:
        import anthropic  # type: ignore
    except ImportError:
        logger.debug("anthropic package not installed")
        return None

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    client = anthropic.Anthropic(api_key=api_key)
    prompt = EXTRACTION_PROMPT_TEMPLATE.format(
        schema=json.dumps(EXTRACTION_SCHEMA, indent=2),
        text=_truncate(text),
    )
    try:
        message = client.messages.create(
            model=os.environ.get("ANTHROPIC_MODEL", "claude-3-haiku-20240307"),
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = message.content[0].text.strip()
        # Extract JSON block if wrapped in markdown fences
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
        if m:
            raw = m.group(1)
        return json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Anthropic extraction failed: %s", exc)
        return None


# ------------------------------------------------------------------ #
# Regex heuristic fallback                                             #
# ------------------------------------------------------------------ #

_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\w+ \d{1,2},? \d{4})\b")
_RATIO_RE = re.compile(r"(\d+)-for-(\d+)|(\d+)\s*:\s*(\d+)\s*(?:stock\s+split|split)", re.I)
_AMOUNT_RE = re.compile(r"\$\s*(\d+\.?\d*)\s*(?:per\s+share)?", re.I)
_TICKER_RE = re.compile(r"\bNASDAQ\s*:\s*([A-Z]{1,5})\b|\bNYSE\s*:\s*([A-Z]{1,5})\b|\(([A-Z]{1,5})\)", re.I)


def _heuristic_extract(text: str) -> Dict[str, Any]:
    """Best-effort regex extraction when no LLM is available."""
    result: Dict[str, Any] = {k: None for k in EXTRACTION_SCHEMA}

    # Event type
    if re.search(r"stock\s+split|share\s+split", text, re.I):
        result["event_type"] = "stock_split"
    elif re.search(r"reverse\s+split", text, re.I):
        result["event_type"] = "reverse_split"
    elif re.search(r"cash\s+dividend|quarterly\s+dividend", text, re.I):
        result["event_type"] = "cash_dividend"
    elif re.search(r"merger|acquisition", text, re.I):
        result["event_type"] = "merger"
    elif re.search(r"tender\s+offer", text, re.I):
        result["event_type"] = "tender_offer"
    else:
        result["event_type"] = "unknown"

    # Amount
    m = _AMOUNT_RE.search(text)
    if m:
        try:
            result["amount"] = float(m.group(1))
            result["currency"] = "USD"
        except ValueError:
            pass

    # Ratio
    m = _RATIO_RE.search(text)
    if m:
        if m.group(1):
            result["ratio_to"] = int(m.group(1))
            result["ratio_from"] = int(m.group(2))
        elif m.group(3):
            result["ratio_to"] = int(m.group(3))
            result["ratio_from"] = int(m.group(4))

    # Ticker
    m = _TICKER_RE.search(text)
    if m:
        result["ticker"] = (m.group(1) or m.group(2) or m.group(3)).upper()

    return result


# ------------------------------------------------------------------ #
# Model building                                                       #
# ------------------------------------------------------------------ #

def _parse_date(value: Any) -> Optional[date]:
    if not value:
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except (ValueError, TypeError):
        pass
    # Try "Month DD, YYYY"
    for fmt in ("%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y"):
        try:
            from datetime import datetime
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    logger.warning("Cannot parse EDGAR date: %r", value)
    return None


def _parse_decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _build_record(
    extracted: Dict[str, Any], filepath: Path
) -> CorporateActionRecord:
    evt_raw = extracted.get("event_type") or "unknown"
    event_type = normalize_event_type(evt_raw)

    return CorporateActionRecord(
        source=DataSource.EDGAR,
        source_file=str(filepath),
        event_type=event_type,
        event_type_raw=evt_raw,
        isin=extracted.get("isin"),
        ticker=extracted.get("ticker"),
        company_name=extracted.get("company_name"),
        announcement_date=_parse_date(extracted.get("announcement_date")),
        ex_date=_parse_date(extracted.get("ex_date")),
        record_date=_parse_date(extracted.get("record_date")),
        payment_date=_parse_date(extracted.get("payment_date")),
        effective_date=_parse_date(extracted.get("effective_date")),
        amount=_parse_decimal(extracted.get("amount")),
        currency=extracted.get("currency"),
        ratio_from=_parse_decimal(extracted.get("ratio_from")),
        ratio_to=_parse_decimal(extracted.get("ratio_to")),
    )


# ------------------------------------------------------------------ #
# Public API                                                           #
# ------------------------------------------------------------------ #

def parse_edgar_file(filepath: Path) -> List[CorporateActionRecord]:
    """
    Parse a single EDGAR 8-K HTML (or plain text) filing.
    Returns a list with 0 or 1 CorporateActionRecord.
    """
    content = filepath.read_text(encoding="utf-8", errors="replace")

    # If HTML, strip tags
    if re.search(r"<html|<HTML|<!DOCTYPE", content[:500]):
        text = _strip_html(content)
    else:
        text = re.sub(r"\s+", " ", content).strip()

    # Try LLM extraction (OpenAI first, then Anthropic, then heuristic)
    extracted = _extract_with_openai(text) or _extract_with_anthropic(text)
    source_method = "llm"
    if extracted is None:
        logger.info("No LLM available for %s — using heuristic extraction", filepath.name)
        extracted = _heuristic_extract(text)
        source_method = "heuristic"

    logger.info(
        "Extracted from %s via %s: event_type=%r ticker=%r",
        filepath.name, source_method,
        extracted.get("event_type"), extracted.get("ticker"),
    )

    try:
        record = _build_record(extracted, filepath)
        return [record]
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to build record from %s: %s", filepath, exc)
        return []
