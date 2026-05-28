#!/usr/bin/env python3
"""
Entry point — run the full pipeline.
Usage:
    python run_pipeline.py
    python run_pipeline.py data/raw
"""

import sys
from pathlib import Path
from src.pipeline import run

if __name__ == "__main__":
    raw_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/raw")
    run(raw_path)
