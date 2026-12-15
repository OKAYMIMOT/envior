"""Reproducible CLI for P0-01 Repository, PR, and Runtime Reconciliation Audit.

Usage:
    python scripts/reconcile_p0_01.py --output-dir docs/audits/p0_01_baseline
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from workers.reporting.reconciliation_audit import (  # noqa: E402
    run_reconciliation_audit,
    write_audit_report,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run P0-01 non-destructive repository, PR, and runtime reconciliation audit.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="Path to the ENVIOR repository root.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "audits" / "p0_01_baseline",
        help="Directory to write reconciliation_report.json and reconciliation_report.md.",
    )
    parser.add_argument(
        "--commit-limit",
        type=int,
        default=25,
        help="Number of recent commits to include in the mapping.",
    )
    parser.add_argument(
        "--no-github",
        action="store_true",
        help="Skip querying GitHub PRs and CI runs via gh CLI.",
    )
    args = parser.parse_args(argv)

    report = run_reconciliation_audit(
        args.repo_root,
        commit_limit=args.commit_limit,
        query_github=not args.no_github,
    )
    json_path, md_path = write_audit_report(report, args.output_dir)
    print(f"P0-01 reconciliation report written:\n  JSON: {json_path}\n  MD:   {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
