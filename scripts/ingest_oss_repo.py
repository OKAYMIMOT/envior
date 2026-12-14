# ruff: noqa: E501
"""Reusable hook-disabled OSS repository ingestion runner (Section 8: PRs R1-R6)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workers.intelligence.capability_extractor_v2 import extract_reusable_capabilities  # noqa: E402
from workers.intelligence.quality_scoring import BLOCKED_LICENSES, PERMISSIVE_LICENSES  # noqa: E402
from workers.intelligence.runtime_intelligence import evaluate_runtime_intelligence  # noqa: E402
from workers.intelligence.snapshot import create_repository_snapshot, resolve_commit_sha  # noqa: E402
from workers.intelligence.structural_dna import build_structural_dna  # noqa: E402
from workers.intelligence.workflow_permission import analyze_workflows_and_permissions  # noqa: E402


def ingest_github_repo(
    *,
    repo_slug: str,
    github_repo: str,
    output_dir: Path,
    focus_areas: list[str],
) -> dict[str, Any]:
    """Shallow-clone a GitHub repo with hooks disabled, analyze it, and emit all deliverables."""
    repo_url = f"https://github.com/{github_repo}"
    short_tmp = Path("C:/e") if sys.platform == "win32" else None
    if short_tmp is not None:
        short_tmp.mkdir(parents=True, exist_ok=True)
    tmp_base = Path(tempfile.mkdtemp(prefix="i-", dir=str(short_tmp) if short_tmp else None))
    clone_dir = tmp_base / "r"
    try:
        proc = subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.longpaths=true",
                repo_url,
                str(clone_dir),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"git clone failed for {repo_url}: {proc.stderr.strip()}")

        commit_sha = resolve_commit_sha(clone_dir)
        snapshot = create_repository_snapshot(clone_dir, repo_url=repo_url, commit_sha=commit_sha)
        dna = build_structural_dna(clone_dir, repo_url=repo_url, commit_sha=commit_sha)
        wf = analyze_workflows_and_permissions(clone_dir, commit_sha=commit_sha)
        caps = extract_reusable_capabilities(clone_dir, repo_url=repo_url, commit_sha=commit_sha)
        runtime = evaluate_runtime_intelligence(
            clone_dir, commit_sha=commit_sha, execute_tests=False
        )

        primary_license = snapshot.licenses[0].spdx_id if snapshot.licenses else "unknown"
        if primary_license in BLOCKED_LICENSES:
            reuse_verdict = (
                f"BLOCKED_FOR_DIRECT_SOURCE_REUSE ({primary_license} copyleft boundary — "
                "use for architectural pattern reference or clean-room reimplementation only)"
            )
        elif primary_license in PERMISSIVE_LICENSES:
            reuse_verdict = f"PERMISSIVE_REUSE_ELIGIBLE ({primary_license})"
        else:
            reuse_verdict = f"LEGAL_REVIEW_REQUIRED ({primary_license})"

        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "snapshot.json").write_text(
            json.dumps(
                {
                    "snapshot_id": snapshot.snapshot_id,
                    "repo_url": snapshot.repo_url,
                    "commit_sha": snapshot.commit_sha,
                    "content_sha256": snapshot.content_sha256,
                    "file_count": len(snapshot.files),
                    "excluded_count": len(snapshot.excluded_files),
                    "licenses": [
                        {"path": lic.path, "spdx_id": lic.spdx_id} for lic in snapshot.licenses
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (output_dir / "software_dna_summary.json").write_text(
            json.dumps(
                {
                    "schema_version": dna["schema_version"],
                    "snapshot_id": dna["snapshot_id"],
                    "commit_sha": dna["commit_sha"],
                    "module_count": len(dna["modules"]),
                    "dependency_edge_count": len(dna["dependency_edges"]),
                    "entrypoint_count": len(dna["entrypoints"]),
                    "entrypoints": dna["entrypoints"][:25],
                    "route_count": len(dna["routes"]),
                    "model_count": len(dna["models"]),
                    "migration_count": len(dna["migrations"]),
                    "config_requirement_count": len(dna["config_requirements"]),
                    "build_deployment": dna["build_deployment"][:30],
                    "coverage": dna["coverage"],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (output_dir / "workflow_permission_summary.json").write_text(
            json.dumps(
                {
                    "snapshot_id": wf["snapshot_id"],
                    "commit_sha": wf["commit_sha"],
                    "state_transition_count": len(wf["state_transitions"]),
                    "sample_state_transitions": wf["state_transitions"][:25],
                    "event_job_count": len(wf["events_and_jobs"]),
                    "sample_events_and_jobs": wf["events_and_jobs"][:25],
                    "auth_boundary_count": len(wf["auth_boundaries"]),
                    "roles_and_permissions": wf["roles_and_permissions"][:30],
                    "ownership_rule_count": len(wf["ownership_rules"]),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (output_dir / "capabilities.json").write_text(
            json.dumps(caps, indent=2) + "\n", encoding="utf-8"
        )
        (output_dir / "runtime_report.json").write_text(
            json.dumps(runtime, indent=2) + "\n", encoding="utf-8"
        )

        cap_lines = [
            f"- `{c['name']}` (`{c['level']}`, {len(c['source_paths'])} files, "
            f"{len(c['data_models'])} models, {len(c['interfaces'])} interfaces, "
            f"license=`{c['license']}`)"
            for c in caps[:20]
        ] or ["- None extracted above functional-boundary threshold"]

        lic_lines = [f"- `{lic.path}`: `{lic.spdx_id}`" for lic in snapshot.licenses[:20]] or [
            "- No SPDX license file detected"
        ]

        md = "\n".join(
            [
                f"# Repository Ingestion Report — `{github_repo}`",
                "",
                f"- **Ingested At:** `{datetime.now(UTC).isoformat()}`",
                f"- **Repository URL:** `{repo_url}`",
                f"- **Immutable Commit SHA:** `{commit_sha}`",
                f"- **Snapshot ID:** `{snapshot.snapshot_id}`",
                f"- **Files Analyzed / Excluded:** `{len(snapshot.files)}` / `{len(snapshot.excluded_files)}`",
                f"- **Primary License:** `{primary_license}`",
                f"- **Reuse Assessment:** {reuse_verdict}",
                "",
                "## Focus Areas",
                *[f"- {area}" for area in focus_areas],
                "",
                "## Software DNA & Coverage",
                f"- **Modules Parsed:** `{len(dna['modules'])}` (`full={dna['coverage'].get('full', 0)}`, `partial={dna['coverage'].get('partial', 0)}`, `unsupported={dna['coverage'].get('unsupported', 0)}`, `parse_error={dna['coverage'].get('parse_error', 0)}`)",
                f"- **Dependency Edges:** `{len(dna['dependency_edges'])}`",
                f"- **Entrypoints:** `{len(dna['entrypoints'])}`",
                f"- **Routes / Models / Migrations:** `{len(dna['routes'])}` / `{len(dna['models'])}` / `{len(dna['migrations'])}`",
                f"- **Config Requirements:** `{len(dna['config_requirements'])}`",
                "",
                "## Workflow & Permission Analysis",
                f"- **State Transitions Observed:** `{len(wf['state_transitions'])}`",
                f"- **Events & Background Jobs Observed:** `{len(wf['events_and_jobs'])}`",
                f"- **Auth Boundaries Observed:** `{len(wf['auth_boundaries'])}`",
                f"- **Ownership Rules Inferred:** `{len(wf['ownership_rules'])}`",
                "",
                "## Extracted Capability Candidates",
                *cap_lines,
                "",
                "## License & Provenance Report",
                *lic_lines,
                "",
                "## Test & Runtime Report",
                f"- **Frameworks Detected:** `{', '.join(runtime['discovery']['test_frameworks']) or 'none'}`",
                f"- **Runtime Requirements:** `{', '.join(runtime['discovery']['runtime_requirements']) or 'none'}`",
                f"- **Tests Discovered:** `{runtime['tests_discovered']}`",
                f"- **Tests Executed:** `{runtime['tests_executed']}` (`unrun_reason={runtime['unrun_reason']}`)",
                f"- **Evidence-Backed Maturity Cap:** `{runtime['maturity_score']}`",
                "",
            ]
        )
        (output_dir / "INGESTION_REPORT.md").write_text(md, encoding="utf-8")
        return {
            "repo": github_repo,
            "commit_sha": commit_sha,
            "snapshot_id": snapshot.snapshot_id,
            "files": len(snapshot.files),
            "capabilities": len(caps),
            "license": primary_license,
        }
    finally:
        shutil.rmtree(tmp_base, ignore_errors=True)


if __name__ == "__main__":
    slug, gh_repo = sys.argv[1], sys.argv[2]
    areas = sys.argv[3:] or ["Architecture", "Workflows", "Capabilities", "Licensing", "Tests"]
    root = Path(__file__).resolve().parents[1]
    summary = ingest_github_repo(
        repo_slug=slug,
        github_repo=gh_repo,
        output_dir=root / "knowledge" / "ingestion" / slug,
        focus_areas=areas,
    )
    print(json.dumps(summary, indent=2))
