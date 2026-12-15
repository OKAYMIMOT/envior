"""Unit tests for P3-03 — Source-aware composition engine."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from workers.foundry.source_composition_engine import (
    CompositionError,
    DependencyCycleError,
    LicensePolicy,
    LicensePolicyError,
    ReproducibilityError,
    SourceCompositionSpec,
    SymbolResolutionError,
    compose_from_sources,
    get_l3_capability_metadata,
    reproduce_from_manifest,
    verify_workspace_provenance,
)
from workers.foundry.source_resolver import SourceResolutionError


def _init_git_repo(repo_dir: Path, files: dict[str, str]) -> str:
    """Create a real local git repository with committed files and return its HEAD SHA."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        fpath = repo_dir / rel
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_bytes(content.encode("utf-8"))

    subprocess.run(["git", "init", "-q"], cwd=repo_dir, check=True)
    subprocess.run(
        ["git", "config", "user.email", "ci@envior.local"], cwd=repo_dir, check=True
    )
    subprocess.run(["git", "config", "user.name", "Envior CI"], cwd=repo_dir, check=True)
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial snapshot"], cwd=repo_dir, check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_dir, text=True).strip()
    return sha


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture()
def two_pinned_repos(tmp_path: Path) -> dict[str, dict[str, object]]:
    """Two independent git repositories with MIT and Apache-2.0 licenses."""
    repo_a = tmp_path / "repo_instructor"
    models_py = (
        "SCHEMA_VERSION = '1.0'\n\n"
        "class ExtractionPayload:\n"
        "    def __init__(self, text: str) -> None:\n"
        "        self.text = text\n\n"
        "def normalize_payload(raw: str) -> str:\n"
        "    return raw.strip()\n"
    )
    mit_license = "MIT License\n\nPermission is hereby granted, free of charge.\n"
    sha_a = _init_git_repo(
        repo_a,
        {
            "src/models.py": models_py,
            "LICENSE": mit_license,
        },
    )

    repo_b = tmp_path / "repo_qdrant"
    vector_py = (
        "DEFAULT_ENDPOINT = '__VECTOR_ENDPOINT__'\n\n"
        "class VectorIndexClient:\n"
        "    def __init__(self, endpoint: str = DEFAULT_ENDPOINT) -> None:\n"
        "        self.endpoint = endpoint\n\n"
        "async def upsert_vector(vec_id: str, values: list[float]) -> dict[str, object]:\n"
        "    return {'id': vec_id, 'dim': len(values)}\n"
    )
    apache_license = "Apache License\nVersion 2.0, January 2004\n"
    notice_txt = "Qdrant Client Notice\nCopyright 2026 Qdrant.\n"
    sha_b = _init_git_repo(
        repo_b,
        {
            "client/vector.py": vector_py,
            "LICENSE": apache_license,
            "NOTICE": notice_txt,
        },
    )

    repo_c = tmp_path / "repo_stripe"
    billing_py = (
        "def calculate_fee(amount_cents: int) -> int:\n"
        "    return int(amount_cents * 0.029) + 30\n"
    )
    sha_c = _init_git_repo(
        repo_c,
        {
            "billing/fees.py": billing_py,
            "LICENSE": mit_license,
        },
    )

    return {
        "instructor": {
            "root": repo_a,
            "url": "https://github.com/jxnl/instructor",
            "commit": sha_a,
            "content": models_py,
        },
        "qdrant": {
            "root": repo_b,
            "url": "https://github.com/qdrant/qdrant-client",
            "commit": sha_b,
            "content": vector_py,
        },
        "stripe": {
            "root": repo_c,
            "url": "https://github.com/stripe/stripe-python",
            "commit": sha_c,
            "content": billing_py,
        },
    }


def test_multi_repo_composition_plan_symbols_sbom_and_provenance(
    tmp_path: Path, two_pinned_repos: dict[str, dict[str, object]]
) -> None:
    """Compose across 3 independent repos with dependency order, symbols, copy/configure/extend."""
    inst = two_pinned_repos["instructor"]
    qdr = two_pinned_repos["qdrant"]
    stp = two_pinned_repos["stripe"]

    # Intentionally provide specs in reverse dependency order to prove topological sorting.
    specs = [
        SourceCompositionSpec(
            capability_name="stripe-python-api-subsystem",
            repo_root=Path(str(stp["root"])),
            repo_url=str(stp["url"]),
            expected_commit=str(stp["commit"]),
            source_paths=("billing/fees.py",),
            expected_hashes={"billing/fees.py": _sha256_text(str(stp["content"]))},
            symbols={"billing/fees.py": ("calculate_fee",)},
            depends_on=("qdrant-client-data-models", "instructor-data-models"),
            operation="extend",
            extension_code="def net_amount(amount_cents: int) -> int:\n    return amount_cents - calculate_fee(amount_cents)\n",
            modification_reason="Add net settlement helper",
        ),
        SourceCompositionSpec(
            capability_name="qdrant-client-data-models",
            repo_root=Path(str(qdr["root"])),
            repo_url=str(qdr["url"]),
            expected_commit=str(qdr["commit"]),
            source_paths=("client/vector.py",),
            expected_hashes={"client/vector.py": _sha256_text(str(qdr["content"]))},
            symbols={"client/vector.py": ("VectorIndexClient", "upsert_vector")},
            depends_on=("instructor-data-models",),
            operation="configure",
            config_replacements={"__VECTOR_ENDPOINT__": "https://qdrant.internal:6333"},
            modification_reason="Bind internal vector endpoint",
        ),
        SourceCompositionSpec(
            capability_name="instructor-data-models",
            repo_root=Path(str(inst["root"])),
            repo_url=str(inst["url"]),
            expected_commit=str(inst["commit"]),
            source_paths=("src/models.py",),
            expected_hashes={"src/models.py": _sha256_text(str(inst["content"]))},
            symbols={
                "src/models.py": ("SCHEMA_VERSION", "ExtractionPayload", "normalize_payload")
            },
            operation="copy",
        ),
    ]

    output_root = tmp_path / "out_a"
    manifest = compose_from_sources(
        project_name="multi-repo-app",
        specs=specs,
        output_root=output_root,
        require_multi_repo=True,
    )

    # 1. Dependency-ordered assembly plan.
    ordered_caps = [step["capability_name"] for step in manifest["assembly_plan"]]
    assert ordered_caps == [
        "instructor-data-models",
        "qdrant-client-data-models",
        "stripe-python-api-subsystem",
    ]
    assert len(manifest["independent_source_repos"]) == 3

    # 2. Every reused fragment traces origin, symbols, hashes, and untouched vs modified.
    frags = {f["capability_name"]: f for f in manifest["fragments"]}
    assert frags["instructor-data-models"]["modification_status"] == "untouched"
    assert (
        frags["instructor-data-models"]["origin_sha256"]
        == frags["instructor-data-models"]["assembled_sha256"]
    )
    assert [s["symbol"] for s in frags["instructor-data-models"]["symbols"]] == [
        "SCHEMA_VERSION",
        "ExtractionPayload",
        "normalize_payload",
    ]

    assert frags["qdrant-client-data-models"]["modification_status"] == "modified"
    assert (
        frags["qdrant-client-data-models"]["origin_sha256"]
        != frags["qdrant-client-data-models"]["assembled_sha256"]
    )
    assert frags["stripe-python-api-subsystem"]["modification_status"] == "modified"
    assert manifest["summary"]["untouched_count"] == 1
    assert manifest["summary"]["modified_count"] == 2

    # 3. Notices, SBOM, and PROVENANCE.md exist and are valid.
    ws = Path(manifest["workspace_path"])
    sbom = json.loads((ws / "sbom.cdx.json").read_text(encoding="utf-8"))
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert [c["name"] for c in sbom["components"]] == ordered_caps
    assert (ws / "LICENSES" / "qdrant_client_data_models" / "NOTICE").is_file()
    assert (ws / "PROVENANCE.md").is_file()
    assert "instructor-data-models" in (ws / "PROVENANCE.md").read_text(encoding="utf-8")

    # 4. Workspace provenance verification passes and detects tampering.
    verification = verify_workspace_provenance(ws)
    assert verification["verified"] is True
    assert verification["untouched_count"] == 1
    assert verification["modified_count"] == 2
    assert verification["notice_checks_passed"] is True

    # Tamper with an untouched file and verify detection.
    untouched_file = ws / frags["instructor-data-models"]["dest_path"]
    untouched_file.write_text("# tampered\n", encoding="utf-8")
    tampered_check = verify_workspace_provenance(ws)
    assert tampered_check["verified"] is False
    assert len(tampered_check["tampered_files"]) == 1


def test_reproduce_from_manifest_is_deterministic_and_detects_upstream_drift(
    tmp_path: Path, two_pinned_repos: dict[str, dict[str, object]]
) -> None:
    """Build must be reproducible from manifest and pinned inputs across output directories."""
    inst = two_pinned_repos["instructor"]
    qdr = two_pinned_repos["qdrant"]

    specs = [
        SourceCompositionSpec(
            capability_name="instructor-data-models",
            repo_root=Path(str(inst["root"])),
            repo_url=str(inst["url"]),
            expected_commit=str(inst["commit"]),
            source_paths=("src/models.py",),
            symbols={"src/models.py": ("ExtractionPayload",)},
            operation="copy",
        ),
        SourceCompositionSpec(
            capability_name="qdrant-client-data-models",
            repo_root=Path(str(qdr["root"])),
            repo_url=str(qdr["url"]),
            expected_commit=str(qdr["commit"]),
            source_paths=("client/vector.py",),
            symbols={"client/vector.py": ("VectorIndexClient",)},
            depends_on=("instructor-data-models",),
            operation="configure",
            config_replacements={"__VECTOR_ENDPOINT__": "https://vec.prod:6333"},
        ),
    ]

    first = compose_from_sources(
        project_name="repro-service",
        specs=specs,
        output_root=tmp_path / "build_1",
        require_multi_repo=True,
    )
    manifest_path = Path(first["workspace_path"]) / "assembly.manifest.json"
    repo_roots = {
        str(inst["url"]): Path(str(inst["root"])),
        str(qdr["url"]): Path(str(qdr["root"])),
    }

    second = reproduce_from_manifest(
        manifest_path=manifest_path,
        repo_roots=repo_roots,
        output_root=tmp_path / "build_2",
    )
    assert second["digest_match"] is True
    assert second["reproducibility_digest"] == first["reproducibility_digest"]
    assert [f["assembled_sha256"] for f in second["fragments"]] == [
        f["assembled_sha256"] for f in first["fragments"]
    ]

    # Missing repo mapping raises ReproducibilityError.
    with pytest.raises(ReproducibilityError):
        reproduce_from_manifest(
            manifest_path=manifest_path,
            repo_roots={str(inst["url"]): Path(str(inst["root"]))},
            output_root=tmp_path / "build_3",
        )

    # Mutating pinned source file on disk causes hash mismatch during reproduction.
    (Path(str(inst["root"])) / "src" / "models.py").write_text("X = 1\n", encoding="utf-8")
    with pytest.raises(SourceResolutionError, match="hash mismatch"):
        reproduce_from_manifest(
            manifest_path=manifest_path,
            repo_roots=repo_roots,
            output_root=tmp_path / "build_4",
        )


def test_license_policy_enforced_before_assembly(tmp_path: Path) -> None:
    """Blocked or unattributed licenses fail BEFORE any workspace directory is created."""
    gpl_repo = tmp_path / "gpl_repo"
    gpl_sha = _init_git_repo(
        gpl_repo,
        {
            "mod.py": "def run() -> int:\n    return 1\n",
            "LICENSE": "GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n",
        },
    )
    output_root = tmp_path / "blocked_out"

    with pytest.raises(LicensePolicyError, match="blocked"):
        compose_from_sources(
            project_name="blocked-app",
            specs=[
                SourceCompositionSpec(
                    capability_name="gpl-cap",
                    repo_root=gpl_repo,
                    repo_url="https://example.com/gpl-repo",
                    expected_commit=gpl_sha,
                    source_paths=("mod.py",),
                )
            ],
            output_root=output_root,
        )
    assert not output_root.exists()

    # Missing required LICENSE/NOTICE file for MIT must also fail before assembly.
    no_notice_repo = tmp_path / "no_notice_repo"
    nn_sha = _init_git_repo(no_notice_repo, {"mod.py": "def ok() -> bool:\n    return True\n"})
    with pytest.raises(LicensePolicyError, match="attribution"):
        compose_from_sources(
            project_name="no-notice-app",
            specs=[
                SourceCompositionSpec(
                    capability_name="mit-without-notice",
                    repo_root=no_notice_repo,
                    repo_url="https://example.com/no-notice",
                    expected_commit=nn_sha,
                    source_paths=("mod.py",),
                    license_spdx="MIT",
                )
            ],
            output_root=output_root,
        )
    assert not output_root.exists()


def test_dependency_cycle_and_missing_symbol_errors(
    tmp_path: Path, two_pinned_repos: dict[str, dict[str, object]]
) -> None:
    """Dependency cycles and missing symbols fail cleanly before writing workspace files."""
    inst = two_pinned_repos["instructor"]
    qdr = two_pinned_repos["qdrant"]
    out = tmp_path / "cycle_out"

    with pytest.raises(DependencyCycleError, match="Circular dependency"):
        compose_from_sources(
            project_name="cyclic-app",
            specs=[
                SourceCompositionSpec(
                    capability_name="cap-a",
                    repo_root=Path(str(inst["root"])),
                    repo_url=str(inst["url"]),
                    expected_commit=str(inst["commit"]),
                    source_paths=("src/models.py",),
                    depends_on=("cap-b",),
                ),
                SourceCompositionSpec(
                    capability_name="cap-b",
                    repo_root=Path(str(qdr["root"])),
                    repo_url=str(qdr["url"]),
                    expected_commit=str(qdr["commit"]),
                    source_paths=("client/vector.py",),
                    depends_on=("cap-a",),
                ),
            ],
            output_root=out,
        )
    assert not out.exists()

    with pytest.raises(SymbolResolutionError, match="NonExistentSymbol"):
        compose_from_sources(
            project_name="missing-sym-app",
            specs=[
                SourceCompositionSpec(
                    capability_name="instructor-data-models",
                    repo_root=Path(str(inst["root"])),
                    repo_url=str(inst["url"]),
                    expected_commit=str(inst["commit"]),
                    source_paths=("src/models.py",),
                    symbols={"src/models.py": ("NonExistentSymbol",)},
                )
            ],
            output_root=out,
        )
    assert not out.exists()


def test_require_multi_repo_rejects_single_repo_and_l3_catalog_reuse(
    tmp_path: Path, two_pinned_repos: dict[str, dict[str, object]]
) -> None:
    """Single-repo input fails when require_multi_repo=True; L3 metadata helper reuses catalog."""
    inst = two_pinned_repos["instructor"]
    with pytest.raises(CompositionError, match="at least 2 independent repositories"):
        compose_from_sources(
            project_name="single-repo-app",
            specs=[
                SourceCompositionSpec(
                    capability_name="instructor-data-models",
                    repo_root=Path(str(inst["root"])),
                    repo_url=str(inst["url"]),
                    expected_commit=str(inst["commit"]),
                    source_paths=("src/models.py",),
                )
            ],
            output_root=tmp_path / "single_out",
            require_multi_repo=True,
        )

    meta = get_l3_capability_metadata("instructor-container-blueprint")
    assert meta is not None
    assert meta["maturity"] == "L3"
    assert meta["license"] == "MIT"
    assert get_l3_capability_metadata("nonexistent-cap") is None
    assert LicensePolicy().allow_unknown is False
