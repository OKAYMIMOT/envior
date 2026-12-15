"""P2-05: Incremental ingestion and change intelligence.

Avoids reprocessing entire repositories unnecessarily while keeping catalog data current:
- Commit diff analysis (git diff or snapshot hash diff)
- File hash cache with optional JSON persistence
- Dependency-aware invalidation (file imports, capability ownership, interface changes)
- Re-extraction of affected capabilities converging with full-run catalog state
- Upstream release and security-change checks
- Stale capability notifications
"""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from workers.intelligence.capability_extractor_v2 import extract_reusable_capabilities
from workers.intelligence.snapshot import RepositorySnapshot, create_repository_snapshot


@dataclass(frozen=True)
class CommitDiff:
    """File-level diff between two repository states or commits."""

    base_commit: str
    head_commit: str
    added: tuple[str, ...] = field(default_factory=tuple)
    modified: tuple[str, ...] = field(default_factory=tuple)
    deleted: tuple[str, ...] = field(default_factory=tuple)
    unchanged: tuple[str, ...] = field(default_factory=tuple)

    @property
    def changed_files(self) -> tuple[str, ...]:
        return tuple(sorted(set(self.added) | set(self.modified) | set(self.deleted)))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CachedFileEntry:
    """Cached metadata and interface fingerprint for a single repository file."""

    path: str
    sha256: str
    size_bytes: int
    commit_sha: str
    interface_signature: str
    imports: tuple[str, ...] = field(default_factory=tuple)
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CachedFileEntry:
        return cls(
            path=str(data["path"]),
            sha256=str(data["sha256"]),
            size_bytes=int(data["size_bytes"]),
            commit_sha=str(data["commit_sha"]),
            interface_signature=str(data.get("interface_signature", "")),
            imports=tuple(data.get("imports", ())),
            updated_at=str(data.get("updated_at", "")),
        )


@dataclass(frozen=True)
class CompatibilityClaim:
    """Recorded compatibility claim linking a capability to a consumer or target stack."""

    claim_id: str
    capability_name: str
    target_id: str
    status: str = "compatible"
    interface_signature: str = ""
    valid: bool = True
    invalidation_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class UpstreamAdvisory:
    """Upstream release or security advisory record."""

    advisory_id: str
    package_name: str
    affected_versions: tuple[str, ...] = field(default_factory=tuple)
    fixed_version: str | None = None
    severity: str = "medium"  # low | medium | high | critical
    summary: str = ""
    is_security: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class StaleCapabilityNotification:
    """Notification emitted when a capability or its claims become stale."""

    notification_id: str
    capability_name: str
    reason: str
    severity: str  # info | warning | high | critical
    trigger_files: tuple[str, ...] = field(default_factory=tuple)
    invalidated_claims: tuple[str, ...] = field(default_factory=tuple)
    recommended_action: str = "re-extract and re-verify capability"
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class InvalidationResult:
    """Dependency-aware invalidation outcome for a set of changed files."""

    changed_files: tuple[str, ...]
    interface_changed_files: tuple[str, ...]
    invalidated_files: tuple[str, ...]
    invalidated_capabilities: tuple[str, ...]
    invalidated_claims: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IncrementalIngestionResult:
    """Result of an incremental ingestion run."""

    repo_url: str
    base_commit: str | None
    head_commit: str
    diff: CommitDiff
    processed_files: tuple[str, ...]
    skipped_files: tuple[str, ...]
    invalidation: InvalidationResult
    capabilities: tuple[dict[str, Any], ...]
    notifications: tuple[StaleCapabilityNotification, ...]
    upstream_alerts: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo_url": self.repo_url,
            "base_commit": self.base_commit,
            "head_commit": self.head_commit,
            "diff": self.diff.to_dict(),
            "processed_files": list(self.processed_files),
            "skipped_files": list(self.skipped_files),
            "invalidation": self.invalidation.to_dict(),
            "capabilities": list(self.capabilities),
            "notifications": [n.to_dict() for n in self.notifications],
            "upstream_alerts": list(self.upstream_alerts),
        }


class FileHashCache:
    """In-memory and JSON-serializable cache of file hashes, imports, and interface signatures."""

    def __init__(self, entries: dict[str, CachedFileEntry] | None = None) -> None:
        self._entries: dict[str, CachedFileEntry] = dict(entries or {})

    def get(self, path: str) -> CachedFileEntry | None:
        return self._entries.get(path)

    def set(self, entry: CachedFileEntry) -> None:
        self._entries[entry.path] = entry

    def delete(self, path: str) -> None:
        self._entries.pop(path, None)

    def paths(self) -> set[str]:
        return set(self._entries.keys())

    def is_unchanged(self, path: str, sha256: str) -> bool:
        entry = self._entries.get(path)
        return entry is not None and entry.sha256 == sha256

    def to_dict(self) -> dict[str, Any]:
        return {k: v.to_dict() for k, v in sorted(self._entries.items())}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FileHashCache:
        return cls({k: CachedFileEntry.from_dict(v) for k, v in data.items()})

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> FileHashCache:
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(raw)


def extract_file_interface_and_imports(file_path: Path) -> tuple[str, tuple[str, ...]]:
    """Extract a deterministic public interface signature and local import targets.

    For Python files, parses public classes/functions and their parameter lists via AST
    so body-only edits do NOT change the interface signature, whereas signature or
    public symbol changes DO change it. For non-Python files, hashes the file content.
    """
    if not file_path.exists() or not file_path.is_file():
        return ("", ())

    text = file_path.read_text(encoding="utf-8", errors="ignore")
    if file_path.suffix != ".py":
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        return (digest, ())

    try:
        tree = ast.parse(text)
    except SyntaxError:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        return (digest, ())

    signatures: list[str] = []
    imports: set[str] = set()

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.name.startswith("_"):
                args = [a.arg for a in node.args.args]
                kwonly = [a.arg for a in node.args.kwonlyargs]
                ret = ast.unparse(node.returns) if node.returns is not None else ""
                signatures.append(f"def {node.name}({','.join(args)};{','.join(kwonly)})->{ret}")
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            methods: list[str] = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                    not item.name.startswith("_") or item.name == "__init__"
                ):
                    m_args = [a.arg for a in item.args.args]
                    methods.append(f"{item.name}({','.join(m_args)})")
            signatures.append(f"class {node.name}[{','.join(sorted(methods))}]")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)

    sig_payload = "\n".join(sorted(signatures))
    sig_hash = hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()[:16]
    return (sig_hash, tuple(sorted(imports)))


def analyze_commit_diff(
    repo_path: Path,
    *,
    previous_snapshot: RepositorySnapshot | None = None,
    current_snapshot: RepositorySnapshot | None = None,
    base_commit: str | None = None,
    head_commit: str | None = None,
) -> CommitDiff:
    """Analyze added, modified, deleted, and unchanged files between two states.

    Uses snapshot file-hash comparison when snapshots are provided, or falls back to
    `git diff --name-status` when commit SHAs are given in a git repository.
    """
    if current_snapshot is not None:
        prev_map = (
            {f.path: f.sha256 for f in previous_snapshot.files}
            if previous_snapshot is not None
            else {}
        )
        curr_map = {f.path: f.sha256 for f in current_snapshot.files}

        added = sorted(p for p in curr_map if p not in prev_map)
        deleted = sorted(p for p in prev_map if p not in curr_map)
        modified = sorted(p for p in curr_map if p in prev_map and curr_map[p] != prev_map[p])
        unchanged = sorted(p for p in curr_map if p in prev_map and curr_map[p] == prev_map[p])
        return CommitDiff(
            base_commit=previous_snapshot.commit_sha if previous_snapshot else (base_commit or ""),
            head_commit=current_snapshot.commit_sha,
            added=tuple(added),
            modified=tuple(modified),
            deleted=tuple(deleted),
            unchanged=tuple(unchanged),
        )

    # Git diff fallback when comparing two commits directly
    if base_commit and head_commit:
        try:
            proc = subprocess.run(
                ["git", "diff", "--name-status", f"{base_commit}..{head_commit}"],
                cwd=str(repo_path),
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
            added_g: list[str] = []
            modified_g: list[str] = []
            deleted_g: list[str] = []
            for line in proc.stdout.splitlines():
                parts = line.strip().split("\t")
                if len(parts) < 2:
                    continue
                status, path = parts[0], parts[-1].replace("\\", "/")
                if status.startswith("A"):
                    added_g.append(path)
                elif status.startswith("D"):
                    deleted_g.append(path)
                else:
                    modified_g.append(path)
            return CommitDiff(
                base_commit=base_commit,
                head_commit=head_commit,
                added=tuple(sorted(added_g)),
                modified=tuple(sorted(modified_g)),
                deleted=tuple(sorted(deleted_g)),
                unchanged=(),
            )
        except Exception:
            pass

    return CommitDiff(base_commit=base_commit or "", head_commit=head_commit or "")


def _module_name_for_path(rel_path: str) -> str:
    p = rel_path.replace("\\", "/")
    if p.endswith(".py"):
        p = p[:-3]
    if p.endswith("/__init__"):
        p = p[: -len("/__init__")]
    return p.replace("/", ".")


def compute_dependency_invalidation(
    *,
    changed_files: tuple[str, ...],
    interface_changed_files: tuple[str, ...],
    file_imports: dict[str, tuple[str, ...]],
    capabilities: dict[str, dict[str, Any]],
    compatibility_claims: list[CompatibilityClaim] | None = None,
) -> InvalidationResult:
    """Propagate file changes through reverse imports, capabilities, and compatibility claims."""
    # Build reverse import graph: target_module_or_file -> set of importing files
    module_to_file: dict[str, str] = {_module_name_for_path(f): f for f in file_imports}
    reverse_deps: dict[str, set[str]] = {}
    for src_file, imports in file_imports.items():
        for imp in imports:
            target = module_to_file.get(imp)
            if target:
                reverse_deps.setdefault(target, set()).add(src_file)
            else:
                # Match prefix (e.g., `from billing.pricing import x` -> `billing/pricing.py`)
                for mod_name, candidate_file in module_to_file.items():
                    if imp == mod_name or imp.startswith(f"{mod_name}."):
                        reverse_deps.setdefault(candidate_file, set()).add(src_file)

    # BFS from changed_files to find all transitively affected files
    invalidated_files: set[str] = set(changed_files)
    queue = list(changed_files)
    while queue:
        current = queue.pop(0)
        for dependent in reverse_deps.get(current, ()):
            if dependent not in invalidated_files:
                invalidated_files.add(dependent)
                queue.append(dependent)

    # Map invalidated files -> affected capabilities
    invalidated_caps: set[str] = set()
    interface_invalidated_caps: set[str] = set()
    interface_set = set(interface_changed_files)

    for cap_name, cap in capabilities.items():
        source_paths = set(cap.get("source_paths", []))
        if source_paths & invalidated_files:
            invalidated_caps.add(cap_name)
        if source_paths & interface_set:
            interface_invalidated_caps.add(cap_name)

    # Also invalidate capabilities whose source files import an interface-changed file
    for cap_name, cap in capabilities.items():
        source_paths = set(cap.get("source_paths", []))
        if source_paths & invalidated_files and interface_set and cap_name in invalidated_caps:
            interface_invalidated_caps.add(cap_name)

    # Invalidate compatibility claims for any capability with changed interface
    invalidated_claim_ids: list[str] = []
    for claim in compatibility_claims or []:
        if claim.capability_name in interface_invalidated_caps:
            invalidated_claim_ids.append(claim.claim_id)

    return InvalidationResult(
        changed_files=tuple(sorted(changed_files)),
        interface_changed_files=tuple(sorted(interface_changed_files)),
        invalidated_files=tuple(sorted(invalidated_files)),
        invalidated_capabilities=tuple(sorted(invalidated_caps)),
        invalidated_claims=tuple(sorted(invalidated_claim_ids)),
    )


def check_upstream_release_and_security_changes(
    *,
    installed_dependencies: dict[str, str],
    latest_releases: dict[str, str] | None = None,
    advisories: list[UpstreamAdvisory] | None = None,
    capabilities: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[StaleCapabilityNotification]]:
    """Check upstream releases and security advisories against installed dependencies."""
    alerts: list[dict[str, Any]] = []
    notifications: list[StaleCapabilityNotification] = []
    now = datetime.now(UTC).isoformat()

    # 1. Security advisories
    for adv in advisories or []:
        installed_ver = installed_dependencies.get(adv.package_name)
        if installed_ver and (
            not adv.affected_versions or installed_ver in adv.affected_versions
        ):
            alerts.append(
                {
                    "type": "security_advisory" if adv.is_security else "upstream_notice",
                    "advisory_id": adv.advisory_id,
                    "package": adv.package_name,
                    "installed_version": installed_ver,
                    "fixed_version": adv.fixed_version,
                    "severity": adv.severity,
                    "summary": adv.summary,
                }
            )
            for cap_name in sorted((capabilities or {}).keys()):
                notifications.append(
                    StaleCapabilityNotification(
                        notification_id=f"stale:{cap_name}:{adv.advisory_id}",
                        capability_name=cap_name,
                        reason=(
                            f"Security advisory {adv.advisory_id} affects "
                            f"{adv.package_name}=={installed_ver}"
                        ),
                        severity=adv.severity,
                        recommended_action=(
                            f"upgrade {adv.package_name} to {adv.fixed_version}"
                            if adv.fixed_version
                            else f"review {adv.package_name} advisory {adv.advisory_id}"
                        ),
                        created_at=now,
                    )
                )

    # 2. Upstream release drift
    for pkg, latest_ver in sorted((latest_releases or {}).items()):
        installed_ver = installed_dependencies.get(pkg)
        if installed_ver and installed_ver != latest_ver:
            alerts.append(
                {
                    "type": "upstream_release",
                    "package": pkg,
                    "installed_version": installed_ver,
                    "latest_version": latest_ver,
                    "severity": "info",
                }
            )

    return alerts, notifications


class IncrementalIngestionEngine:
    """Stateful incremental ingestion engine with file hash cache and change intelligence."""

    def __init__(self, cache: FileHashCache | None = None) -> None:
        self.cache = cache if cache is not None else FileHashCache()
        self.last_snapshot: RepositorySnapshot | None = None
        self.catalog: dict[str, dict[str, Any]] = {}
        self.compatibility_claims: dict[str, CompatibilityClaim] = {}

    def register_compatibility_claim(self, claim: CompatibilityClaim) -> None:
        self.compatibility_claims[claim.claim_id] = claim

    def ingest(
        self,
        repo_path: Path,
        *,
        repo_url: str = "",
        commit_sha: str | None = None,
        installed_dependencies: dict[str, str] | None = None,
        latest_releases: dict[str, str] | None = None,
        advisories: list[UpstreamAdvisory] | None = None,
    ) -> IncrementalIngestionResult:
        """Run incremental ingestion: skip unchanged files, re-extract affected capabilities."""
        now = datetime.now(UTC).isoformat()
        current_snapshot = create_repository_snapshot(
            repo_path, repo_url=repo_url, commit_sha=commit_sha
        )
        diff = analyze_commit_diff(
            repo_path,
            previous_snapshot=self.last_snapshot,
            current_snapshot=current_snapshot,
        )

        processed_files: list[str] = []
        skipped_files: list[str] = []
        interface_changed_files: list[str] = []

        # Process only added/modified files (skip unchanged files via FileHashCache)
        for sf in current_snapshot.files:
            if self.cache.is_unchanged(sf.path, sf.sha256):
                skipped_files.append(sf.path)
                continue

            processed_files.append(sf.path)
            prev_entry = self.cache.get(sf.path)
            new_sig, new_imports = extract_file_interface_and_imports(repo_path / sf.path)
            if prev_entry is not None and prev_entry.interface_signature != new_sig:
                interface_changed_files.append(sf.path)

            self.cache.set(
                CachedFileEntry(
                    path=sf.path,
                    sha256=sf.sha256,
                    size_bytes=sf.size_bytes,
                    commit_sha=current_snapshot.commit_sha,
                    interface_signature=new_sig,
                    imports=new_imports,
                    updated_at=now,
                )
            )

        # Remove deleted files from cache and mark their interfaces as changed
        for del_path in diff.deleted:
            if self.cache.get(del_path) is not None:
                interface_changed_files.append(del_path)
            self.cache.delete(del_path)

        # Build current file_imports map from cache
        file_imports = {
            p: (self.cache.get(p).imports if self.cache.get(p) else ())
            for p in self.cache.paths()
        }

        invalidation = compute_dependency_invalidation(
            changed_files=diff.changed_files,
            interface_changed_files=tuple(sorted(set(interface_changed_files))),
            file_imports=file_imports,
            capabilities=self.catalog,
            compatibility_claims=list(self.compatibility_claims.values()),
        )

        # Update stored compatibility claims for invalidated IDs
        invalidated_claim_set = set(invalidation.invalidated_claims)
        for claim_id in invalidated_claim_set:
            old = self.compatibility_claims[claim_id]
            self.compatibility_claims[claim_id] = CompatibilityClaim(
                claim_id=old.claim_id,
                capability_name=old.capability_name,
                target_id=old.target_id,
                status="stale",
                interface_signature=old.interface_signature,
                valid=False,
                invalidation_reason="upstream capability interface changed",
            )

        # Re-extract capabilities only if this is the initial run or files changed
        if self.last_snapshot is None or diff.changed_files:
            fresh_caps = extract_reusable_capabilities(
                repo_path, repo_url=repo_url, commit_sha=current_snapshot.commit_sha
            )
            fresh_map = {c["name"]: c for c in fresh_caps}
            affected_folders = {
                Path(p).parts[0] for p in invalidation.invalidated_files if len(Path(p).parts) >= 2
            }
            if self.last_snapshot is None:
                self.catalog = fresh_map
            else:
                # Preserve unaffected capabilities, update/add affected ones, drop removed ones
                updated_catalog: dict[str, dict[str, Any]] = {}
                for name, cap in fresh_map.items():
                    is_affected = (
                        name in invalidation.invalidated_capabilities
                        or name not in self.catalog
                        or any(
                            Path(sp).parts[0] in affected_folders
                            for sp in cap.get("source_paths", [])
                            if len(Path(sp).parts) >= 2
                        )
                    )
                    updated_catalog[name] = cap if is_affected else self.catalog[name]
                self.catalog = updated_catalog

        # Emit stale capability notifications for invalidated capabilities
        notifications: list[StaleCapabilityNotification] = []
        for cap_name in invalidation.invalidated_capabilities:
            cap_claims = tuple(
                cid
                for cid in invalidation.invalidated_claims
                if self.compatibility_claims[cid].capability_name == cap_name
            )
            severity = "high" if cap_claims else "warning"
            notifications.append(
                StaleCapabilityNotification(
                    notification_id=f"stale:{cap_name}:{current_snapshot.commit_sha[:8]}",
                    capability_name=cap_name,
                    reason=(
                        "Interface changed; dependent compatibility claims invalidated"
                        if cap_claims
                        else "Underlying source files or dependencies changed"
                    ),
                    severity=severity,
                    trigger_files=invalidation.changed_files,
                    invalidated_claims=cap_claims,
                    recommended_action="re-verify capability compatibility and tests",
                    created_at=now,
                )
            )

        # Upstream release & security checks
        upstream_alerts, advisory_notifications = check_upstream_release_and_security_changes(
            installed_dependencies=installed_dependencies or {},
            latest_releases=latest_releases,
            advisories=advisories,
            capabilities=self.catalog,
        )
        notifications.extend(advisory_notifications)

        self.last_snapshot = current_snapshot
        sorted_caps = tuple(self.catalog[k] for k in sorted(self.catalog.keys()))

        return IncrementalIngestionResult(
            repo_url=repo_url,
            base_commit=diff.base_commit or None,
            head_commit=current_snapshot.commit_sha,
            diff=diff,
            processed_files=tuple(sorted(processed_files)),
            skipped_files=tuple(sorted(skipped_files)),
            invalidation=invalidation,
            capabilities=sorted_caps,
            notifications=tuple(notifications),
            upstream_alerts=tuple(upstream_alerts),
        )
