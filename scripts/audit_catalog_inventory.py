#!/usr/bin/env python3
"""P0-02 CLI: Live catalog inventory and repository reconciliation (read-only).

Usage:
    python scripts/audit_catalog_inventory.py \
        --ingestion-root knowledge/ingestion \
        --output-dir docs/reports/p0_02_catalog_inventory
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workers.intelligence.catalog_inventory import (  # noqa: E402
    export_inventory,
    reconcile_catalog,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="P0-02: Read-only live catalog inventory and repository reconciliation."
    )
    parser.add_argument(
        "--ingestion-root",
        type=Path,
        default=ROOT / "knowledge" / "ingestion",
        help="Path to the ingested repository artifacts directory.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "docs" / "reports" / "p0_02_catalog_inventory",
        help="Directory to write JSON, CSV, and Markdown reports.",
    )
    parser.add_argument(
        "--stale-after-days",
        type=int,
        default=30,
        help="Mark records stale if last validation is older than this many days.",
    )
    args = parser.parse_args(argv)

    inventory = reconcile_catalog(
        args.ingestion_root,
        stale_after_days=args.stale_after_days,
    )
    outputs = export_inventory(inventory, args.output_dir)

    summary = inventory["summary"]
    print(f"Scanned {summary['total_ingested_directories']} ingested directories.")
    print(f"Reconciliation counts: {summary['reconciliation_status_counts']}")
    print(f"JSON:     {outputs['json']}")
    print(f"CSV:      {outputs['csv']}")
    print(f"Markdown: {outputs['markdown']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
