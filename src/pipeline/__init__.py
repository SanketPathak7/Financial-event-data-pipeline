"""
Pipeline orchestrator.
Chains: ingest → normalise (implicit in ingestors) → deduplicate → validate → write outputs.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

from src.deduplicator import deduplicate
from src.ingestors import ingest_file
from src.models import CorporateActionRecord
from src.validator import validate

logger = logging.getLogger(__name__)

RAW_DIR = Path("data/raw")
PROCESSED_DIR = Path("data/processed")
EXCEPTIONS_DIR = Path("data/exceptions")


# ------------------------------------------------------------------ #
# JSON serialisation helper                                            #
# ------------------------------------------------------------------ #

class _Encoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, (date,)):
            return obj.isoformat()
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)


def _to_dict(record: CorporateActionRecord) -> Dict[str, Any]:
    return json.loads(record.model_dump_json())


# ------------------------------------------------------------------ #
# Core pipeline steps                                                  #
# ------------------------------------------------------------------ #

def _collect_raw_files(raw_dir: Path) -> List[Path]:
    """Recursively glob all files under raw_dir."""
    extensions = {"*.xml", "*.txt", "*.mt564", "*.mt", "*.html", "*.htm"}
    files: List[Path] = []
    for pattern in extensions:
        files.extend(raw_dir.rglob(pattern))
    return sorted(set(files))


def _ingest_all(files: List[Path]) -> List[CorporateActionRecord]:
    records: List[CorporateActionRecord] = []
    for f in files:
        try:
            batch = ingest_file(f)
            records.extend(batch)
            logger.info("  ✓ %s → %d record(s)", f.relative_to(RAW_DIR), len(batch))
        except Exception as exc:  # noqa: BLE001
            logger.error("  ✗ %s — %s", f, exc)
    return records


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, cls=_Encoder, indent=2)


def _print_summary(
    raw_count: int,
    dedup_stats: Dict[str, int],
    valid_count: int,
    exception_count: int,
) -> None:
    sep = "=" * 60
    print(sep)
    print("  FINANCIAL EVENT PIPELINE — QUALITY SUMMARY")
    print(sep)
    print(f"  Raw records ingested      : {raw_count}")
    print(f"  Unique events after dedup : {dedup_stats['unique_events']}")
    print(f"  Duplicates collapsed      : {dedup_stats['duplicates_collapsed']}")
    print(f"  Field-level conflicts     : {dedup_stats['conflicts_found']}")
    print(f"  Clean records (no errors) : {valid_count}")
    print(f"  Records with exceptions   : {exception_count}")
    print(f"  Validation pass rate      : {valid_count / max(dedup_stats['unique_events'], 1) * 100:.1f}%")
    print(sep)


# ------------------------------------------------------------------ #
# Public entry point                                                   #
# ------------------------------------------------------------------ #

def run(raw_dir: Path = RAW_DIR) -> None:
    """Execute the full pipeline."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    logger.info("=== Pipeline start ===")

    # 1. Collect files
    files = _collect_raw_files(raw_dir)
    logger.info("Found %d raw file(s) under %s", len(files), raw_dir)

    if not files:
        logger.warning("No raw files found.  Place source files under %s/", raw_dir)
        return

    # 2. Ingest
    logger.info("--- Ingesting ---")
    raw_records = _ingest_all(files)
    logger.info("Ingested %d total record(s)", len(raw_records))

    # 3. Deduplicate & reconcile
    logger.info("--- Deduplicating ---")
    merged_records, dedup_stats = deduplicate(raw_records)

    # 4. Validate
    logger.info("--- Validating ---")
    for record in merged_records:
        validate(record)

    # 5. Partition into clean vs exceptions
    clean = [r for r in merged_records if r.is_valid()]
    exceptions = [r for r in merged_records if not r.is_valid()]

    # 6. Write outputs
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    EXCEPTIONS_DIR.mkdir(parents=True, exist_ok=True)

    _write_json(PROCESSED_DIR / "corporate_actions.json", [_to_dict(r) for r in clean])
    logger.info("Wrote %d clean record(s) → %s", len(clean), PROCESSED_DIR / "corporate_actions.json")

    _write_json(EXCEPTIONS_DIR / "exceptions.json", [_to_dict(r) for r in exceptions])
    logger.info("Wrote %d exception(s) → %s", len(exceptions), EXCEPTIONS_DIR / "exceptions.json")

    # 7. Print summary
    _print_summary(len(raw_records), dedup_stats, len(clean), len(exceptions))


if __name__ == "__main__":
    raw_path = Path(sys.argv[1]) if len(sys.argv) > 1 else RAW_DIR
    run(raw_path)
