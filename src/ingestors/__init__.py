"""
Ingestors package.
Route files to the correct ingestor by extension / content-sniff.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List

from src.models import CorporateActionRecord

logger = logging.getLogger(__name__)


def ingest_file(filepath: Path) -> List[CorporateActionRecord]:
    """Auto-detect the file format and delegate to the right ingestor."""
    suffix = filepath.suffix.lower()
    name = filepath.name.lower()

    if suffix == ".xml":
        from src.ingestors.iso20022 import parse_seev031_file
        return parse_seev031_file(filepath)

    if suffix in (".txt", ".mt564", ".mt"):
        from src.ingestors.iso15022 import parse_mt564_file
        return parse_mt564_file(filepath)

    if suffix in (".html", ".htm") or "edgar" in name or "8-k" in name or "8k" in name:
        from src.ingestors.edgar import parse_edgar_file
        return parse_edgar_file(filepath)

    # Content-sniff fallback
    try:
        head = filepath.read_text(encoding="utf-8", errors="replace")[:500]
    except OSError:
        logger.warning("Cannot read %s", filepath)
        return []

    if "<" in head and ">" in head:
        from src.ingestors.iso20022 import parse_seev031_file
        return parse_seev031_file(filepath)

    if ":16R:" in head or ":22F:" in head or ":20C:" in head:
        from src.ingestors.iso15022 import parse_mt564_file
        return parse_mt564_file(filepath)

    # Default to EDGAR text
    from src.ingestors.edgar import parse_edgar_file
    return parse_edgar_file(filepath)
