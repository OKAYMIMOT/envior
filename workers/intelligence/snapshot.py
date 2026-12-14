"""Phase 1 PR F: Immutable repository snapshots, checksums, nested licenses, and provenance."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from workers.intelligence.dna_analyzer import _detect_spdx_license

EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".terraform",
        "vendor",
        ".next",
        "coverage",
    }
)

SECRET_FILENAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".env.local",
        ".env.production",
        ".env.development",
        "id_rsa",
        "id_ed25519",
        "credentials.json",
        "secrets.yaml",
        "secrets.yml",
    }
)

SECRET_EXTENSIONS: frozenset[str] = frozenset({".pem", ".key", ".p12", ".pfx", ".jks"})
LICENSE_PREFIXES: tuple[str, ...] = ("license", "copying", "notice")


@dataclass(frozen=True)
class SnapshotFile:
    path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class ExcludedFile:
    path: str
    reason: str


@dataclass(frozen=True)
class NestedLicense:
    path: str
    spdx_id: str


@dataclass(frozen=True)
class RepositorySnapshot:
    snapshot_id: str
    repo_url: str
    commit_sha: str
    content_sha256: str
    created_at: str
    files: tuple[SnapshotFile, ...] = field(default_factory=tuple)
    excluded_files: tuple[ExcludedFile, ...] = field(default_factory=tuple)
    licenses: tuple[NestedLicense, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "repo_url": self.repo_url,
            "commit_sha": self.commit_sha,
            "content_sha256": self.content_sha256,
            "created_at": self.created_at,
            "file_count": len(self.files),
            "excluded_count": len(self.excluded_files),
            "files": [asdict(f) for f in self.files],
            "excluded_files": [asdict(e) for e in self.excluded_files],
            "licenses": [asdict(lic) for lic in self.licenses],
        }


def resolve_commit_sha(repo_path: Path) -> str:
    """Resolve the exact Git HEAD commit SHA or return an unversioned marker."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        sha = proc.stdout.strip()
        if proc.returncode == 0 and len(sha) == 40:
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    return "unversioned"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    target = path
    if os.name == "nt":
        raw = str(path.resolve())
        if len(raw) >= 240 and not raw.startswith("\\\\?\\"):
            target = Path("\\\\?\\" + raw)
    with target.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_repository_snapshot(
    repo_path: Path,
    *,
    repo_url: str = "",
    commit_sha: str | None = None,
    store_dir: Path | None = None,
) -> RepositorySnapshot:
    """Create a deterministic, immutable snapshot of a repository with full provenance."""
    if not repo_path.is_dir():
        raise ValueError(f"Repository directory not found: {repo_path}")

    resolved_root = repo_path.resolve()
    effective_commit = commit_sha or resolve_commit_sha(resolved_root)

    included: list[SnapshotFile] = []
    excluded: list[ExcludedFile] = []
    licenses: list[NestedLicense] = []

    for dirpath, dirnames, filenames in os.walk(resolved_root, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(resolved_root)

        # Prune excluded directories deterministically and record them.
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            d_path = current / d
            rel_d = (rel_dir / d).as_posix()
            if d_path.is_symlink():
                excluded.append(ExcludedFile(path=rel_d, reason="symlink_excluded"))
            elif d in EXCLUDED_DIRS:
                excluded.append(ExcludedFile(path=rel_d, reason="vendor_or_generated_dir"))
            else:
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            fpath = current / fname
            rel_f = (rel_dir / fname).as_posix()
            if fpath.is_symlink():
                excluded.append(ExcludedFile(path=rel_f, reason="symlink_excluded"))
                continue
            lower = fname.lower()
            if lower in SECRET_FILENAMES or lower.startswith(".env."):
                excluded.append(ExcludedFile(path=rel_f, reason="secret_file_excluded"))
                continue
            if fpath.suffix.lower() in SECRET_EXTENSIONS:
                excluded.append(ExcludedFile(path=rel_f, reason="secret_key_extension_excluded"))
                continue

            digest = _file_sha256(fpath)
            included.append(
                SnapshotFile(path=rel_f, sha256=digest, size_bytes=fpath.stat().st_size)
            )
            if lower.startswith(LICENSE_PREFIXES):
                licenses.append(NestedLicense(path=rel_f, spdx_id=_detect_spdx_license(fpath)))

    content_hasher = hashlib.sha256()
    for item in included:
        content_hasher.update(f"{item.path}:{item.sha256}\n".encode())
    content_sha256 = content_hasher.hexdigest()

    identity_hash = hashlib.sha256(
        f"{repo_url}|{effective_commit}|{content_sha256}".encode()
    ).hexdigest()
    snapshot_id = f"snap_{identity_hash[:24]}"

    snapshot = RepositorySnapshot(
        snapshot_id=snapshot_id,
        repo_url=repo_url,
        commit_sha=effective_commit,
        content_sha256=content_sha256,
        created_at=datetime.now(UTC).isoformat(),
        files=tuple(included),
        excluded_files=tuple(excluded),
        licenses=tuple(licenses),
    )

    if store_dir is not None:
        store_dir.mkdir(parents=True, exist_ok=True)
        out_path = store_dir / f"{snapshot_id}.json"
        if not out_path.exists():
            out_path.write_text(json.dumps(snapshot.to_dict(), indent=2) + "\n", encoding="utf-8")

    return snapshot
