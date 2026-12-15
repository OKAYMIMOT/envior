"""Unit tests for P2-05: Incremental ingestion and change intelligence."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.capability_extractor_v2 import extract_reusable_capabilities
from workers.intelligence.incremental_ingestion import (
    CompatibilityClaim,
    FileHashCache,
    IncrementalIngestionEngine,
    UpstreamAdvisory,
    check_upstream_release_and_security_changes,
)


def _create_sample_repo(root: Path) -> None:
    (root / "LICENSE").write_text("MIT License\nPermission is hereby granted...", encoding="utf-8")
    (root / "billing").mkdir(parents=True, exist_ok=True)
    (root / "billing" / "pricing.py").write_text(
        "def calculate_total(amount: float) -> float:\n"
        "    return round(amount * 1.1, 2)\n\n"
        "def format_currency(amount: float) -> str:\n"
        "    return f'${amount:.2f}'\n",
        encoding="utf-8",
    )
    (root / "checkout").mkdir(parents=True, exist_ok=True)
    (root / "checkout" / "cart.py").write_text(
        "from billing.pricing import calculate_total\n\n"
        "def checkout_cart(subtotal: float) -> float:\n"
        "    return calculate_total(subtotal)\n\n"
        "def empty_cart() -> list[str]:\n"
        "    return []\n",
        encoding="utf-8",
    )
    (root / "notifications").mkdir(parents=True, exist_ok=True)
    (root / "notifications" / "mailer.py").write_text(
        "def send_receipt(email: str, total: float) -> bool:\n"
        "    return bool(email and total >= 0)\n\n"
        "def build_subject(order_id: str) -> str:\n"
        "    return f'Receipt {order_id}'\n",
        encoding="utf-8",
    )


def test_unchanged_files_are_not_reprocessed(tmp_path: Path) -> None:
    _create_sample_repo(tmp_path)
    engine = IncrementalIngestionEngine()

    # Initial ingestion processes all files
    r1 = engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="commit-1")
    assert len(r1.processed_files) == 4
    assert len(r1.skipped_files) == 0

    # Second ingestion with no changes skips all files
    r2 = engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="commit-1")
    assert r2.processed_files == ()
    assert len(r2.skipped_files) == 4
    assert r2.diff.changed_files == ()

    # Modify only one file -> only that file is reprocessed, others are skipped
    (tmp_path / "notifications" / "mailer.py").write_text(
        "def send_receipt(email: str, total: float) -> bool:\n"
        "    # updated body only\n"
        "    return bool(email) and total >= 0\n",
        encoding="utf-8",
    )
    r3 = engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="commit-2")
    assert r3.processed_files == ("notifications/mailer.py",)
    assert len(r3.skipped_files) == 3
    assert "billing/pricing.py" in r3.skipped_files
    assert "checkout/cart.py" in r3.skipped_files


def test_interface_change_invalidates_dependent_compatibility_claims(tmp_path: Path) -> None:
    _create_sample_repo(tmp_path)
    engine = IncrementalIngestionEngine()

    r1 = engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="c1")
    cap_names = [c["name"] for c in r1.capabilities]
    billing_cap = next(n for n in cap_names if "billing" in n)
    checkout_cap = next(n for n in cap_names if "checkout" in n)
    notif_cap = next(n for n in cap_names if "notifications" in n)

    engine.register_compatibility_claim(
        CompatibilityClaim(
            claim_id="claim-billing",
            capability_name=billing_cap,
            target_id="app-a",
        )
    )
    engine.register_compatibility_claim(
        CompatibilityClaim(
            claim_id="claim-checkout",
            capability_name=checkout_cap,
            target_id="app-a",
        )
    )
    engine.register_compatibility_claim(
        CompatibilityClaim(
            claim_id="claim-notif",
            capability_name=notif_cap,
            target_id="app-a",
        )
    )

    # 1. Body-only edit to billing/pricing.py should NOT invalidate compatibility claims
    (tmp_path / "billing" / "pricing.py").write_text(
        "def calculate_total(amount: float) -> float:\n"
        "    return round(amount * 1.15, 2)\n\n"
        "def format_currency(amount: float) -> str:\n"
        "    return f'${amount:.2f}'\n",
        encoding="utf-8",
    )
    r2 = engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="c2")
    assert r2.invalidation.interface_changed_files == ()
    assert r2.invalidation.invalidated_claims == ()
    assert engine.compatibility_claims["claim-billing"].valid is True

    # 2. Interface change (new required parameter) invalidates billing AND dependent checkout claims
    (tmp_path / "billing" / "pricing.py").write_text(
        "def calculate_total(amount: float, currency: str) -> float:\n"
        "    return round(amount * 1.15, 2)\n\n"
        "def format_currency(amount: float) -> str:\n"
        "    return f'${amount:.2f}'\n",
        encoding="utf-8",
    )
    r3 = engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="c3")
    assert "billing/pricing.py" in r3.invalidation.interface_changed_files
    assert billing_cap in r3.invalidation.invalidated_capabilities
    assert checkout_cap in r3.invalidation.invalidated_capabilities
    assert notif_cap not in r3.invalidation.invalidated_capabilities

    assert "claim-billing" in r3.invalidation.invalidated_claims
    assert "claim-checkout" in r3.invalidation.invalidated_claims
    assert "claim-notif" not in r3.invalidation.invalidated_claims

    assert engine.compatibility_claims["claim-billing"].valid is False
    assert engine.compatibility_claims["claim-checkout"].valid is False
    assert engine.compatibility_claims["claim-notif"].valid is True

    # Stale notifications emitted with high severity for invalidated claims
    assert any(
        n.capability_name == billing_cap and n.severity == "high"
        for n in r3.notifications
    )


def test_full_and_incremental_runs_converge_on_equivalent_catalog_state(tmp_path: Path) -> None:
    _create_sample_repo(tmp_path)
    engine = IncrementalIngestionEngine()

    engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="v1")

    # Apply a mix of add, modify, and delete
    (tmp_path / "analytics").mkdir(parents=True, exist_ok=True)
    (tmp_path / "analytics" / "tracker.py").write_text(
        "def track_event(name: str) -> None:\n    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "notifications" / "mailer.py").unlink()
    (tmp_path / "billing" / "pricing.py").write_text(
        "def calculate_total(amount: float, tax: float = 0.1) -> float:\n"
        "    return round(amount * (1.0 + tax), 2)\n",
        encoding="utf-8",
    )

    inc_result = engine.ingest(tmp_path, repo_url="https://example.com/shop", commit_sha="v2")
    full_caps = extract_reusable_capabilities(
        tmp_path, repo_url="https://example.com/shop", commit_sha="v2"
    )

    inc_sorted = sorted(inc_result.capabilities, key=lambda c: c["name"])
    full_sorted = sorted(full_caps, key=lambda c: c["name"])

    assert [c["name"] for c in inc_sorted] == [c["name"] for c in full_sorted]
    for inc_c, full_c in zip(inc_sorted, full_sorted, strict=True):
        assert inc_c["source_paths"] == full_c["source_paths"]
        assert inc_c["level"] == full_c["level"]
        assert inc_c["dependency_closure"] == full_c["dependency_closure"]


def test_file_hash_cache_persistence(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    _create_sample_repo(repo_dir)
    cache_file = tmp_path / "file_hashes.json"

    engine1 = IncrementalIngestionEngine()
    engine1.ingest(repo_dir, repo_url="https://example.com/shop", commit_sha="c1")
    engine1.cache.save(cache_file)

    loaded_cache = FileHashCache.load(cache_file)
    engine2 = IncrementalIngestionEngine(cache=loaded_cache)
    r2 = engine2.ingest(repo_dir, repo_url="https://example.com/shop", commit_sha="c1")

    assert r2.processed_files == ()
    assert len(r2.skipped_files) == 4


def test_upstream_release_and_security_checks() -> None:
    alerts, notifications = check_upstream_release_and_security_changes(
        installed_dependencies={"fastapi": "0.100.0", "pydantic": "2.5.0"},
        latest_releases={"fastapi": "0.115.0", "pydantic": "2.5.0"},
        advisories=[
            UpstreamAdvisory(
                advisory_id="CVE-2025-9999",
                package_name="fastapi",
                affected_versions=("0.100.0",),
                fixed_version="0.115.0",
                severity="critical",
                summary="Request smuggling vulnerability",
                is_security=True,
            )
        ],
        capabilities={"billing-subsystem": {"name": "billing-subsystem"}},
    )

    assert any(a["type"] == "security_advisory" and a["advisory_id"] == "CVE-2025-9999" for a in alerts)
    assert any(a["type"] == "upstream_release" and a["package"] == "fastapi" for a in alerts)
    assert len(notifications) == 1
    assert notifications[0].severity == "critical"
    assert "CVE-2025-9999" in notifications[0].reason
