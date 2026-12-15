"""P0-03: Engineering memory audit, quality controls, and dry-run cleanup reporting."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from workers.intelligence.durable_memory import (
    HIGH_CONFIDENCE_THRESHOLD,
    DurableEngineeringMemory,
)


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _norm(text: str) -> str:
    return " ".join(text.lower().strip().split())


def audit_engineering_memory(
    memory: DurableEngineeringMemory,
    *,
    stale_days: int = 90,
    now: datetime | None = None,
    include_private: bool = False,
) -> dict[str, Any]:
    """Audit engineering memory entries and produce a non-destructive dry-run cleanup report."""
    current_time = now or datetime.now(UTC)
    all_entries = memory.query_lessons(
        verified_only=False,
        include_superseded=True,
        include_private=True,
    )
    exported = memory.export_memory(include_private=include_private)

    # 1. Scope separation summary
    private_entries = [e for e in all_entries if e.get("scope", "shared") != "shared"]
    shared_entries = [e for e in all_entries if e.get("scope", "shared") == "shared"]

    # 2. Duplicate detection (active, non-superseded entries with same normalized key)
    active_entries = [e for e in all_entries if not e.get("superseded_by")]
    by_key: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for entry in active_entries:
        key = (
            _norm(entry.get("project_name", "")),
            _norm(entry.get("requirement", "")),
            _norm(entry.get("architecture", "")),
        )
        by_key[key].append(entry["lesson_id"])
    duplicates = [
        {"fingerprint": list(k), "lesson_ids": ids}
        for k, ids in by_key.items()
        if len(ids) > 1
    ]

    # 3. Contradiction report (explicitly marked OR conflicting fix/failure overlap on same requirement)
    contradictions: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for entry in active_entries:
        lid = entry["lesson_id"]
        if entry.get("promotion_status") == "contradicted" or entry.get("contradicts"):
            for other_id in entry.get("contradicts") or []:
                pair = tuple(sorted((lid, other_id)))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    contradictions.append(
                        {
                            "lesson_ids": list(pair),
                            "reason": "explicit_contradiction",
                            "retained": True,
                        }
                    )

    by_req: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in active_entries:
        by_req[_norm(entry.get("requirement", ""))].append(entry)
    for req_entries in by_req.values():
        if len(req_entries) < 2:
            continue
        for idx, left in enumerate(req_entries):
            left_fixes = {_norm(x) for x in (left.get("successful_fixes") or []) if x}
            left_fails = {_norm(x) for x in (left.get("failed_approaches") or []) if x}
            for right in req_entries[idx + 1 :]:
                right_fixes = {_norm(x) for x in (right.get("successful_fixes") or []) if x}
                right_fails = {_norm(x) for x in (right.get("failed_approaches") or []) if x}
                if (left_fixes & right_fails) or (right_fixes & left_fails):
                    pair = tuple(sorted((left["lesson_id"], right["lesson_id"])))
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        contradictions.append(
                            {
                                "lesson_ids": list(pair),
                                "reason": "conflicting_fix_and_failure",
                                "retained": True,
                            }
                        )

    # 4. Stale and unsupported memory detection
    stale_cutoff = current_time - timedelta(days=stale_days)
    stale_entries: list[dict[str, Any]] = []
    unsupported_entries: list[dict[str, Any]] = []

    for entry in active_entries:
        lid = entry["lesson_id"]
        expires_at = _parse_iso(entry.get("expires_at"))
        last_checked = _parse_iso(entry.get("revalidated_at")) or _parse_iso(
            entry.get("created_at")
        )
        if expires_at is not None and expires_at <= current_time:
            stale_entries.append({"lesson_id": lid, "reason": "expired"})
        elif last_checked is not None and last_checked < stale_cutoff:
            stale_entries.append({"lesson_id": lid, "reason": f"older_than_{stale_days}_days"})

        evidence = entry.get("evidence_refs") or []
        outcomes = entry.get("outcome_links") or []
        confidence = float(entry.get("confidence", 0.0))
        promoted = entry.get("promotion_status") == "promoted" or bool(entry.get("verified"))

        reasons: list[str] = []
        if not evidence:
            reasons.append("missing_evidence_refs")
        if promoted and not outcomes:
            reasons.append("promoted_without_outcome_links")
        if confidence > HIGH_CONFIDENCE_THRESHOLD and (not entry.get("verified") or not evidence):
            reasons.append("high_confidence_without_verification")
        if reasons:
            unsupported_entries.append({"lesson_id": lid, "reasons": reasons})

    # 5. Dry-run cleanup plan (strictly non-destructive)
    dry_run_actions: list[dict[str, Any]] = []
    for dup in duplicates:
        dry_run_actions.append(
            {
                "action": "deduplicate_candidate",
                "keep_lesson_id": dup["lesson_ids"][0],
                "supersede_lesson_ids": dup["lesson_ids"][1:],
            }
        )
    for item in stale_entries:
        dry_run_actions.append(
            {
                "action": "revalidate_or_archive_stale",
                "lesson_id": item["lesson_id"],
                "reason": item["reason"],
            }
        )
    for item in unsupported_entries:
        dry_run_actions.append(
            {
                "action": "demote_unsupported",
                "lesson_id": item["lesson_id"],
                "reasons": item["reasons"],
            }
        )
    for item in contradictions:
        dry_run_actions.append(
            {
                "action": "review_contradiction",
                "lesson_ids": item["lesson_ids"],
                "reason": item["reason"],
            }
        )

    return {
        "audited_at": current_time.isoformat(),
        "total_entries": len(all_entries),
        "shared_entries": len(shared_entries),
        "private_entries": len(private_entries),
        "private_exposed_in_shared_export": any(
            e.get("scope", "shared") != "shared" for e in exported["entries"]
        )
        if not include_private
        else False,
        "duplicates": duplicates,
        "contradictions": contradictions,
        "stale_entries": stale_entries,
        "unsupported_entries": unsupported_entries,
        "dry_run_cleanup": {
            "destructive": False,
            "total_recommended_actions": len(dry_run_actions),
            "actions": dry_run_actions,
        },
        "export_summary": {
            "include_private": include_private,
            "exported_count": exported["total_entries"],
        },
    }
