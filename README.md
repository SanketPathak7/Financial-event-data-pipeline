# Financial Event Data Pipeline

A production-grade multi-source financial event ingestion pipeline that parses **ISO 15022 MT564**, **ISO 20022 seev.031**, and **SEC EDGAR 8-K** corporate action messages into a single canonical data model, reconciles duplicates across sources, validates business rules, and outputs clean JSON.

---

## Architecture

```
data/raw/
  mt564/      ← ISO 15022 MT564 flat-file messages
  seev031/    ← ISO 20022 seev.031 XML notifications
  edgar/      ← SEC EDGAR 8-K HTML filings

          ┌─────────────────────────────────────────────┐
          │              Pipeline Orchestrator           │
          └────────────────┬────────────────────────────┘
                           │  auto-routes by file type
         ┌─────────────────┼──────────────────┐
         │                 │                  │
    ISO 15022          ISO 20022           EDGAR
    MT564 parser       seev.031 parser     8-K parser
    (tag-value regex)  (lxml XPath)        (LLM / heuristic)
         │                 │                  │
         └────────┬────────┘                  │
                  │   CorporateActionRecord    │
                  │   (Pydantic canonical model)
                  ▼
          ┌───────────────┐
          │  Normalizer   │  SWIFT CAEV codes + keyword regex → EventType enum
          └───────┬───────┘
                  ▼
          ┌───────────────┐
          │ Deduplicator  │  group by (ISIN + EventType + date proximity)
          │               │  merge by source priority, flag conflicts
          └───────┬───────┘
                  ▼
          ┌───────────────┐
          │  Validator    │  business rules engine (date sequence, ratios,
          │               │  mandatory fields, ISIN/currency format, …)
          └───────┬───────┘
                  ▼
    ┌─────────────┴─────────────┐
    │                           │
data/processed/           data/exceptions/
corporate_actions.json    exceptions.json
```

---

## What It Demonstrates

| Concept | Implementation |
|---------|---------------|
| Multi-source normalisation | MT564 tags, XML XPath, and LLM free-text all map to the same `CorporateActionRecord` |
| Schema-first design | Pydantic v2 model with field-level and cross-field validators |
| Event type ontology | Lookup table + keyword regex classifier handles SWIFT codes, ISO 20022 CAEV codes, and natural language |
| Deduplication & reconciliation | Groups same event across sources; detects field conflicts; picks value by source priority |
| Rules engine | Composable, testable predicate functions for business rules |
| LLM extraction pattern | `edgar.py` feeds 8-K prose to OpenAI / Claude with a schema-constrained prompt; falls back to regex |
| Intentional messiness | Sample data includes: missing ISIN (CUSIP-only), unrecognised event code, duplicate with conflicting payment date |
| Observable quality metrics | Summary printed to stdout; clean vs exception records written to separate files |

---

## Quick Start

### 1. Install

```bash
python -m venv .venv && source .venv/bin/activate

# Core dependencies only
pip install -e .

# With LLM support (OpenAI / Anthropic)
pip install -e ".[llm]"

# With dev/test tools
pip install -e ".[dev]"
```

### 2. Run the pipeline

```bash
python run_pipeline.py
```

Output:

```
============================================================
  FINANCIAL EVENT PIPELINE — QUALITY SUMMARY
============================================================
  Raw records ingested      : 15
  Unique events after dedup : 11
  Duplicates collapsed      : 4
  Field-level conflicts     : 1
  Clean records (no errors) : 7
  Records with exceptions   : 4
  Validation pass rate      : 63.6%
============================================================
```

Clean events are written to `data/processed/corporate_actions.json`.  
Records with validation errors go to `data/exceptions/exceptions.json`.

### 3. Run tests

```bash
pytest
```

51 tests covering models, normalizer, validator, deduplicator, and both structured ingestors.

---

## LLM Extraction (EDGAR)

Set one of these environment variables before running:

```bash
export OPENAI_API_KEY=sk-...          # uses gpt-4o-mini by default
export ANTHROPIC_API_KEY=sk-ant-...   # uses claude-3-haiku by default
```

Without a key the EDGAR ingestor falls back to regex-based heuristic extraction.

To override the model:

```bash
export OPENAI_MODEL=gpt-4o
export ANTHROPIC_MODEL=claude-3-5-sonnet-20241022
```

---

## Sample Data

The `data/raw/` directory contains synthesised but factually accurate messages encoding real corporate actions:

| Event | Company | Date | Format |
|-------|---------|------|--------|
| 4-for-1 stock split | Apple (AAPL) | Aug 2020 | MT564 + seev.031 + EDGAR 8-K |
| 3-for-1 stock split | Tesla (TSLA) | Aug 2022 | MT564 + seev.031 + EDGAR 8-K |
| $0.75 quarterly dividend | Microsoft (MSFT) | Dec 2023 | MT564 + seev.031 + EDGAR 8-K |
| XOM / PXD merger | Exxon + Pioneer | Oct 2023 | MT564 + seev.031 + EDGAR 8-K |
| 20-for-1 stock split | Alphabet (GOOGL) | Jul 2022 | seev.031 only |

**Intentional defects introduced:**
- `pxd_merger_2023_messy.xml` — no ISIN, only ticker
- `googl_split_2022_bad_code.xml` — non-standard event code `GSPL` (triggers UNKNOWN + validation error)
- `tsla_split_and_msft_dupe.txt` — includes a duplicate MSFT dividend with a conflicting `payment_date` (tests conflict detection)

---

## Project Structure

```
.
├── src/
│   ├── models.py            # Pydantic canonical model + field validators
│   ├── normalizer/          # Event type mapping (SWIFT codes → EventType enum)
│   ├── validator/           # Business rules engine
│   ├── deduplicator/        # Cross-source reconciliation
│   ├── ingestors/
│   │   ├── iso15022.py      # MT564 tag-value parser
│   │   ├── iso20022.py      # seev.031 XML parser
│   │   └── edgar.py         # EDGAR 8-K HTML parser (LLM + heuristic)
│   └── pipeline/            # Orchestrator: ingest → dedup → validate → write
├── data/
│   ├── raw/                 # Source files (mt564/, seev031/, edgar/)
│   ├── processed/           # Output: corporate_actions.json
│   └── exceptions/          # Output: exceptions.json
├── tests/                   # pytest test suite (51 tests)
├── run_pipeline.py          # CLI entry point
└── pyproject.toml
```

---

## Extending the Pipeline

**Add a new source format**: implement `parse_<format>_file(filepath) -> List[CorporateActionRecord]` in `src/ingestors/`, register it in `src/ingestors/__init__.py:ingest_file()`.

**Add a new validation rule**: add a function with signature `(record) -> (bool, field, rule_name, message)` to `src/validator/__init__.py:ALL_RULES`.

**Add a new event type**: extend `EventType` in `src/models.py`, add entries to `SWIFT_CODE_MAP` / `KEYWORD_MAP` in `src/normalizer/__init__.py`.

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `pydantic>=2.5` | Canonical data model and validation |
| `lxml>=4.9` | ISO 20022 XML parsing |
| `openai>=1.12` *(optional)* | LLM extraction for EDGAR filings |
| `anthropic>=0.20` *(optional)* | LLM extraction for EDGAR filings |
| `pytest>=7.4` *(dev)* | Test suite |
