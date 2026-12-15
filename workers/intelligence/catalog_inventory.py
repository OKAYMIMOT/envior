"""P0-02: Live catalog inventory and repository reconciliation.

Read-only audit that inspects ingested repository artifacts under
``knowledge/ingestion`` (or any specified ingestion root), reconciles them
against the explicit target set, clusters similar capabilities without
deleting distinct implementations, and exports JSON, CSV, and Markdown reports.

No ingestion is ever triggered by this module.
"""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from workers.intelligence.capability_catalog import (
    RESTRICTED_LICENSES,
    VALID_MATURITY,
    compute_scorecard,
)

RECONCILIATION_TARGETS: tuple[str, ...] = (
    "temporalio/temporal",
    "n8n-io/n8n",
    "kestra-io/kestra",
    "OpenHands/OpenHands",
    "BerriAI/litellm",
    "vllm-project/vllm",
    "langfuse/langfuse",
    "promptfoo/promptfoo",
    "explodinggradients/ragas",
    "guardrails-ai/guardrails",
    "browser-use/browser-use",
    "microsoft/playwright",
    "e2b-dev/E2B",
    "daytonaio/daytona",
    "semgrep/semgrep",
    "aquasecurity/trivy",
    "open-telemetry/opentelemetry-collector",
    "dagger/dagger",
    "qdrant/qdrant",
    "neo4j/neo4j",
)

VALID_RECONCILIATION_STATUSES = {
    "present_verified",
    "present_unverified",
    "missing",
    "failed",
    "duplicate_of",
}

_EXT_LANGUAGE_MAP: dict[str, str] = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".cpp": "C++",
    ".c": "C",
    ".swift": "Swift",
    ".scala": "Scala",
    ".sh": "Shell",
    ".sql": "SQL",
}

_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


def normalize_repo_key(repo_ref: str) -> tuple[str, str]:
    """Return ``(owner_slash_name_lower, canonical_url)`` for a repo URL or slug."""
    raw = (repo_ref or "").strip()
    if not raw:
        return "", ""

    if raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) >= 2:
            owner, name = parts[0], parts[1].removesuffix(".git")
            key = f"{owner}/{name}".lower()
            return key, f"https://github.com/{owner}/{name}"
        return raw.lower(), raw

    cleaned = raw.strip("/").removesuffix(".git")
    parts = [p for p in cleaned.split("/") if p]
    if len(parts) >= 2:
        owner, name = parts[-2], parts[-1]
        key = f"{owner}/{name}".lower()
        return key, f"https://github.com/{owner}/{name}"
    return cleaned.lower(), cleaned


def _safe_load_json(path: Path) -> tuple[Any | None, str | None]:
    """Load JSON safely without raising; returns ``(data, error_message)``."""
    if not path.exists():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{path.name}: {exc}"


def _iso_mtime(path: Path) -> str | None:
    if not path.exists():
        return None
    ts = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
    return ts.isoformat()


def _detect_license(licenses: list[dict[str, Any]] | None) -> tuple[str, str]:
    """Determine primary SPDX license and detection confidence."""
    if not licenses:
        return "UNKNOWN", "none"
    root_licenses = [
        item.get("spdx_id", "")
        for item in licenses
        if isinstance(item, dict)
        and "/" not in str(item.get("path", "")).replace("\\", "/")
        and str(item.get("spdx_id", "")).strip()
    ]
    if root_licenses:
        spdx = str(root_licenses[0]).strip()
        return spdx, "high" if spdx.upper() != "UNKNOWN" else "low"

    any_licenses = [
        str(item.get("spdx_id", "")).strip()
        for item in licenses
        if isinstance(item, dict) and str(item.get("spdx_id", "")).strip()
    ]
    if any_licenses:
        spdx = any_licenses[0]
        return spdx, "medium" if spdx.upper() != "UNKNOWN" else "low"
    return "UNKNOWN", "none"


def _infer_languages_and_frameworks(
    capabilities: list[dict[str, Any]],
    runtime_report: dict[str, Any] | None,
) -> tuple[list[str], list[str]]:
    """Infer languages from source paths and frameworks from runtime discovery."""
    lang_counts: dict[str, int] = defaultdict(int)
    for cap in capabilities:
        for src in cap.get("source_paths") or []:
            suffix = Path(str(src)).suffix.lower()
            lang = _EXT_LANGUAGE_MAP.get(suffix)
            if lang:
                lang_counts[lang] += 1

    languages = [
        lang for lang, _ in sorted(lang_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    frameworks_set: set[str] = set()
    if isinstance(runtime_report, dict):
        discovery = runtime_report.get("discovery") or {}
        if isinstance(discovery, dict):
            for key in ("test_frameworks", "runtime_requirements"):
                for item in discovery.get(key) or []:
                    if str(item).strip():
                        frameworks_set.add(str(item).strip())
    return languages, sorted(frameworks_set)


def inspect_ingestion_dir(
    repo_dir: Path,
    *,
    stale_after_days: int = 30,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Inspect a single ingested repository directory (strictly read-only)."""
    now_dt = now or datetime.now(tz=UTC)
    slug = repo_dir.name
    errors: list[str] = []

    snapshot_path = repo_dir / "snapshot.json"
    dna_path = repo_dir / "software_dna_summary.json"
    runtime_path = repo_dir / "runtime_report.json"
    caps_path = repo_dir / "capabilities.json"

    snapshot, err = _safe_load_json(snapshot_path)
    if err:
        errors.append(err)
    dna, err = _safe_load_json(dna_path)
    if err:
        errors.append(err)
    runtime, err = _safe_load_json(runtime_path)
    if err:
        errors.append(err)
    caps_raw, err = _safe_load_json(caps_path)
    if err:
        errors.append(err)

    capabilities: list[dict[str, Any]] = caps_raw if isinstance(caps_raw, list) else []

    repo_url = str((snapshot or {}).get("repo_url") or "").strip()
    repo_key, canonical_url = normalize_repo_key(repo_url or slug)
    commit_sha = str((snapshot or {}).get("commit_sha") or "").strip()
    snapshot_id = str((snapshot or {}).get("snapshot_id") or "").strip()
    content_sha256 = str((snapshot or {}).get("content_sha256") or "").strip()

    has_commit_provenance = bool(_COMMIT_SHA_RE.match(commit_sha) and snapshot_id)

    primary_license, license_confidence = _detect_license(
        (snapshot or {}).get("licenses") if isinstance(snapshot, dict) else None
    )

    ingestion_ts = _iso_mtime(snapshot_path) or _iso_mtime(repo_dir)
    last_validation_ts = _iso_mtime(runtime_path) or ingestion_ts

    stale = True
    if last_validation_ts:
        try:
            val_dt = datetime.fromisoformat(last_validation_ts)
            stale = (now_dt - val_dt) > timedelta(days=stale_after_days)
        except ValueError:
            stale = True

    languages, frameworks = _infer_languages_and_frameworks(capabilities, runtime)

    tests_discovered = int((runtime or {}).get("tests_discovered") or 0)
    tests_executed = bool((runtime or {}).get("tests_executed") or False)
    tests_passed = bool((runtime or {}).get("tests_passed") or False)
    unrun_reason = (runtime or {}).get("unrun_reason")
    raw_maturity = str((runtime or {}).get("maturity_score") or "L0").strip().upper()
    maturity = raw_maturity if raw_maturity in VALID_MATURITY else "L0"

    # Summarize capabilities & blueprints
    blueprints_count = 0
    validated_capabilities_count = 0
    unique_deps: set[str] = set()
    capability_summaries: list[dict[str, Any]] = []

    for cap in capabilities:
        if not isinstance(cap, dict):
            continue
        cap_name = str(cap.get("name") or "").strip()
        cap_level = str(cap.get("level") or "component").strip().lower()
        if cap_level == "blueprint":
            blueprints_count += 1
        source_paths = [str(p) for p in (cap.get("source_paths") or []) if str(p).strip()]
        dep_closure = [str(d) for d in (cap.get("dependency_closure") or []) if str(d).strip()]
        unique_deps.update(dep_closure)

        evidence_count = (1 if has_commit_provenance else 0) + (1 if source_paths else 0) + (
            1 if tests_passed else 0
        )
        scorecard = compute_scorecard(
            license_name=primary_license,
            maturity=maturity,
            tests_passed=tests_passed,
            critical_findings=0,
            quarantined=False,
            evidence_count=evidence_count,
        )
        cap_validated = bool(has_commit_provenance and source_paths and tests_passed)
        if cap_validated:
            validated_capabilities_count += 1

        capability_summaries.append(
            {
                "name": cap_name,
                "level": cap_level,
                "maturity": maturity,
                "validated": cap_validated,
                "source_refs_count": len(source_paths),
                "sample_source_refs": source_paths[:5],
                "dependency_count": len(dep_closure),
                "reuse_allowed": scorecard["reuse_allowed"],
                "overall_score": scorecard["overall_score"],
            }
        )

    if errors or snapshot is None:
        ingestion_status = "failed"
    elif not has_commit_provenance:
        ingestion_status = "incomplete"
    else:
        ingestion_status = "ok"

    return {
        "slug": slug,
        "repo_key": repo_key,
        "canonical_url": canonical_url,
        "commit_sha": commit_sha or None,
        "snapshot_id": snapshot_id or None,
        "content_sha256": content_sha256 or None,
        "has_commit_provenance": has_commit_provenance,
        "license": primary_license,
        "license_confidence": license_confidence,
        "license_restricted": primary_license.lower() in RESTRICTED_LICENSES,
        "ingestion_timestamp": ingestion_ts,
        "ingestion_status": ingestion_status,
        "languages": languages,
        "frameworks": frameworks,
        "extracted_modules_count": int((dna or {}).get("module_count") or 0),
        "capabilities_count": len(capability_summaries),
        "blueprints_count": blueprints_count,
        "validated_capabilities_count": validated_capabilities_count,
        "maturity": maturity,
        "verification_evidence": {
            "tests_discovered": tests_discovered,
            "tests_executed": tests_executed,
            "tests_passed": tests_passed,
            "unrun_reason": unrun_reason,
            "validated_capabilities_count": validated_capabilities_count,
        },
        "dependency_metadata": {
            "dependency_edge_count": int((dna or {}).get("dependency_edge_count") or 0),
            "unique_dependencies_count": len(unique_deps),
        },
        "vulnerability_metadata": {
            "scanned": False,
            "status": "not_scanned",
            "critical_findings": None,
        },
        "last_validation_time": last_validation_ts,
        "stale": stale,
        "errors": errors,
        "capabilities": capability_summaries,
    }


def _normalize_capability_token(name: str) -> str:
    """Normalize a capability name to detect cross-repo overlaps."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return cleaned


def cluster_similar_capabilities(
    records: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Cluster similar capabilities across repositories without deleting any.

    Returns ``(clusters, overlap_relationships)``.
    """
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        repo_key = rec.get("repo_key") or rec.get("slug") or "unknown"
        for cap in rec.get("capabilities") or []:
            token = _normalize_capability_token(cap.get("name") or "")
            if not token:
                continue
            level = str(cap.get("level") or "component").lower()
            buckets[(token, level)].append(
                {
                    "repo_key": repo_key,
                    "slug": rec.get("slug"),
                    "capability_name": cap.get("name"),
                    "level": level,
                    "maturity": cap.get("maturity"),
                    "validated": cap.get("validated"),
                    "source_refs_count": cap.get("source_refs_count", 0),
                }
            )

    clusters: list[dict[str, Any]] = []
    overlaps: list[dict[str, Any]] = []
    for (token, level), members in sorted(buckets.items()):
        unique_repos = sorted({m["repo_key"] for m in members})
        if len(unique_repos) < 2:
            continue
        cluster_id = f"cluster:{level}:{token}"
        clusters.append(
            {
                "cluster_id": cluster_id,
                "canonical_token": token,
                "level": level,
                "member_count": len(members),
                "repositories": unique_repos,
                "members": members,
            }
        )
        primary = members[0]
        for other in members[1:]:
            overlaps.append(
                {
                    "cluster_id": cluster_id,
                    "primary_repo": primary["repo_key"],
                    "overlapping_repo": other["repo_key"],
                    "capability_name": other["capability_name"],
                    "level": level,
                    "relationship": "similar_capability_preserved",
                }
            )

    return clusters, overlaps


def reconcile_catalog(
    ingestion_root: Path,
    *,
    targets: tuple[str, ...] | list[str] = RECONCILIATION_TARGETS,
    stale_after_days: int = 30,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Scan ``ingestion_root`` and reconcile against ``targets`` (read-only)."""
    now_dt = now or datetime.now(tz=UTC)
    records: list[dict[str, Any]] = []

    if ingestion_root.exists() and ingestion_root.is_dir():
        for child in sorted(ingestion_root.iterdir(), key=lambda p: p.name.lower()):
            if child.is_dir() and not child.name.startswith("."):
                records.append(
                    inspect_ingestion_dir(
                        child, stale_after_days=stale_after_days, now=now_dt
                    )
                )

    # Detect duplicate ingested repos by canonical repo_key
    by_repo_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_slug: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        key = rec.get("repo_key") or rec["slug"].lower()
        by_repo_key[key].append(rec)
        by_slug[rec["slug"].lower()].append(rec)

    duplicate_map: dict[str, str] = {}
    for _key, group in by_repo_key.items():
        if len(group) > 1:
            # Keep the healthiest / first record as primary; mark rest as duplicate_of
            group_sorted = sorted(
                group,
                key=lambda r: (
                    r["ingestion_status"] != "ok",
                    -r["validated_capabilities_count"],
                    -r["capabilities_count"],
                    r["slug"],
                ),
            )
            primary_slug = group_sorted[0]["slug"]
            for dup in group_sorted[1:]:
                dup["duplicate_of"] = primary_slug
                duplicate_map[dup["slug"]] = primary_slug

    # Reconcile explicit targets
    reconciliation: list[dict[str, Any]] = []
    status_counts: dict[str, int] = {s: 0 for s in sorted(VALID_RECONCILIATION_STATUSES)}

    for target in targets:
        target_key, target_url = normalize_repo_key(target)
        target_slug = target_key.split("/")[-1]
        matched = by_repo_key.get(target_key) or by_slug.get(target_slug, [])

        if not matched:
            status = "missing"
            entry: dict[str, Any] = {
                "target": target,
                "repo_key": target_key,
                "canonical_url": target_url,
                "status": status,
                "duplicate_of": None,
                "slug": None,
                "commit_sha": None,
                "snapshot_id": None,
                "license": None,
                "capabilities_count": 0,
                "validated_capabilities_count": 0,
                "maturity": None,
                "stale": None,
                "reason": "Not found in ingestion root.",
            }
        else:
            primary = matched[0]
            if primary.get("duplicate_of"):
                status = "duplicate_of"
                reason = f"Duplicate of {primary['duplicate_of']}."
            elif primary["ingestion_status"] == "failed":
                status = "failed"
                reason = "; ".join(primary["errors"]) or "Snapshot missing or unreadable."
            elif (
                primary["has_commit_provenance"]
                and primary["validated_capabilities_count"] > 0
            ):
                status = "present_verified"
                reason = (
                    f"Commit-pinned ({primary['commit_sha'][:12]}) with "
                    f"{primary['validated_capabilities_count']} validated capability(ies)."
                )
            else:
                status = "present_unverified"
                if not primary["has_commit_provenance"]:
                    reason = "Missing immutable commit SHA or snapshot ID."
                else:
                    reason = (
                        f"Commit-pinned ({primary['commit_sha'][:12]}) with "
                        f"{primary['capabilities_count']} extracted capability(ies), "
                        f"0 test-validated (unrun_reason={primary['verification_evidence'].get('unrun_reason')})."
                    )

            entry = {
                "target": target,
                "repo_key": target_key,
                "canonical_url": primary["canonical_url"] or target_url,
                "status": status,
                "duplicate_of": primary.get("duplicate_of"),
                "slug": primary["slug"],
                "commit_sha": primary["commit_sha"],
                "snapshot_id": primary["snapshot_id"],
                "license": primary["license"],
                "capabilities_count": primary["capabilities_count"],
                "validated_capabilities_count": primary["validated_capabilities_count"],
                "maturity": primary["maturity"],
                "stale": primary["stale"],
                "reason": reason,
            }

        status_counts[status] = status_counts.get(status, 0) + 1
        reconciliation.append(entry)

    clusters, overlaps = cluster_similar_capabilities(records)

    return {
        "schema_version": "1.0",
        "work_package": "P0-02",
        "generated_at": now_dt.isoformat(),
        "ingestion_root": str(ingestion_root),
        "stale_after_days": stale_after_days,
        "summary": {
            "total_ingested_directories": len(records),
            "total_reconciliation_targets": len(targets),
            "reconciliation_status_counts": status_counts,
            "total_capabilities_extracted": sum(r["capabilities_count"] for r in records),
            "total_validated_capabilities": sum(
                r["validated_capabilities_count"] for r in records
            ),
            "capability_clusters_count": len(clusters),
            "overlap_relationships_count": len(overlaps),
            "duplicate_repositories_count": len(duplicate_map),
        },
        "reconciliation": reconciliation,
        "repositories": records,
        "capability_clusters": clusters,
        "overlap_relationships": overlaps,
    }


def export_inventory(inventory: dict[str, Any], output_dir: Path) -> dict[str, Path]:
    """Write JSON, CSV, and Markdown inventory reports to ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)

    json_path = output_dir / "catalog_inventory.json"
    csv_path = output_dir / "catalog_inventory.csv"
    md_path = output_dir / "CATALOG_INVENTORY_REPORT.md"

    json_path.write_text(
        json.dumps(inventory, indent=2, sort_keys=False), encoding="utf-8"
    )

    csv_fields = [
        "target",
        "repo_key",
        "canonical_url",
        "status",
        "duplicate_of",
        "slug",
        "commit_sha",
        "snapshot_id",
        "license",
        "capabilities_count",
        "validated_capabilities_count",
        "maturity",
        "stale",
        "reason",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        for row in inventory.get("reconciliation") or []:
            writer.writerow({field: row.get(field) for field in csv_fields})

    summary = inventory.get("summary") or {}
    counts = summary.get("reconciliation_status_counts") or {}
    lines = [
        "# ENVIOR Live Catalog Inventory & Repository Reconciliation (P0-02)",
        "",
        f"- **Generated at:** `{inventory.get('generated_at')}`",
        f"- **Ingestion root:** `{inventory.get('ingestion_root')}`",
        f"- **Ingested directories scanned:** {summary.get('total_ingested_directories', 0)}",
        f"- **Reconciliation targets:** {summary.get('total_reconciliation_targets', 0)}",
        f"- **Total capabilities extracted:** {summary.get('total_capabilities_extracted', 0)}",
        f"- **Total validated capabilities:** {summary.get('total_validated_capabilities', 0)}",
        f"- **Capability overlap clusters:** {summary.get('capability_clusters_count', 0)}",
        "",
        "## Reconciliation Status Summary",
        "",
        "| Status | Count |",
        "| --- | ---: |",
    ]
    for status_name in sorted(VALID_RECONCILIATION_STATUSES):
        lines.append(f"| `{status_name}` | {counts.get(status_name, 0)} |")

    lines.extend(
        [
            "",
            "## Target Repository Reconciliation",
            "",
            "| Target | Status | Commit SHA | License | Capabilities | Validated | Maturity | Reason |",
            "| --- | --- | --- | --- | ---: | ---: | --- | --- |",
        ]
    )
    for row in inventory.get("reconciliation") or []:
        sha_short = (row.get("commit_sha") or "—")[:12]
        lines.append(
            f"| `{row.get('target')}` | `{row.get('status')}` | `{sha_short}` | "
            f"{row.get('license') or '—'} | {row.get('capabilities_count', 0)} | "
            f"{row.get('validated_capabilities_count', 0)} | {row.get('maturity') or '—'} | "
            f"{row.get('reason') or ''} |"
        )

    clusters = inventory.get("capability_clusters") or []
    lines.extend(["", "## Top Capability Overlap Clusters (Distinct Implementations Preserved)", ""])
    if not clusters:
        lines.append("_No cross-repository capability overlaps detected._")
    else:
        lines.extend(
            [
                "| Cluster ID | Level | Member Count | Repositories |",
                "| --- | --- | ---: | --- |",
            ]
        )
        for cluster in clusters[:25]:
            repos_str = ", ".join(cluster.get("repositories") or [])
            lines.append(
                f"| `{cluster['cluster_id']}` | `{cluster['level']}` | "
                f"{cluster['member_count']} | {repos_str} |"
            )

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {"json": json_path, "csv": csv_path, "markdown": md_path}
