import pytest

from workers.intelligence.software_knowledge_library import (
    KnowledgeEntry,
    KnowledgeEntryType,
    KnowledgeStatus,
    ProvenanceRecord,
    SoftwareKnowledgeLibrary,
)


def _prov(repo: str = "https://github.com/envior/core", sha: str = "abc1234") -> ProvenanceRecord:
    return ProvenanceRecord(
        source_repo=repo,
        commit_sha=sha,
        author="qwen-w6",
        evidence_refs=["pytest:100%"],
    )


def test_store_all_entry_types_and_provenance() -> None:
    lib = SoftwareKnowledgeLibrary()
    types = [
        KnowledgeEntryType.COMPONENT,
        KnowledgeEntryType.CAPABILITY,
        KnowledgeEntryType.PATTERN,
        KnowledgeEntryType.BLUEPRINT,
        KnowledgeEntryType.ARCHITECTURE_DECISION,
    ]
    for idx, entry_type in enumerate(types):
        entry = KnowledgeEntry(
            entry_id=f"entry-{idx}",
            name=f"Sample {entry_type.value}",
            entry_type=entry_type,
            version="1.0.0",
            licence="MIT",
            status=KnowledgeStatus.VERIFIED,
            provenance=_prov(sha=f"sha-{idx}"),
            summary=f"Summary for {entry_type.value}",
            tags=["envior", entry_type.value],
        )
        lib.add(entry)
        fetched = lib.get(f"entry-{idx}")
        assert fetched is not None
        assert fetched.entry_type == entry_type
        assert fetched.provenance.source_repo == "https://github.com/envior/core"
        assert fetched.provenance.commit_sha == f"sha-{idx}"
        assert fetched.provenance.recorded_at != ""


def test_versioning_and_duplicate_rejection() -> None:
    lib = SoftwareKnowledgeLibrary()
    v1 = KnowledgeEntry(
        entry_id="cap-instructor",
        name="Instructor Data Models",
        entry_type=KnowledgeEntryType.CAPABILITY,
        version="1.0.0",
        licence="MIT",
        status=KnowledgeStatus.VERIFIED,
        provenance=_prov(sha="sha-v1"),
    )
    v2 = KnowledgeEntry(
        entry_id="cap-instructor",
        name="Instructor Data Models",
        entry_type=KnowledgeEntryType.CAPABILITY,
        version="1.1.0",
        licence="MIT",
        status=KnowledgeStatus.VERIFIED,
        provenance=_prov(sha="sha-v2"),
    )
    lib.add(v1)
    lib.add(v2)

    assert lib.list_versions("cap-instructor") == ["1.0.0", "1.1.0"]
    assert lib.get("cap-instructor").version == "1.1.0"  # type: ignore[union-attr]
    assert lib.get("cap-instructor", version="1.0.0").provenance.commit_sha == "sha-v1"  # type: ignore[union-attr]

    with pytest.raises(ValueError, match="already exists"):
        lib.add(v2)


def test_status_update_and_search_filters() -> None:
    lib = SoftwareKnowledgeLibrary()
    lib.add(
        KnowledgeEntry(
            entry_id="bp-resend",
            name="Resend Container Blueprint",
            entry_type=KnowledgeEntryType.BLUEPRINT,
            version="1.0.0",
            licence="Apache-2.0",
            status=KnowledgeStatus.DRAFT,
            provenance=_prov(),
            summary="Containerized email delivery blueprint",
            tags=["email", "container"],
        )
    )
    lib.add(
        KnowledgeEntry(
            entry_id="adr-001",
            name="Use Qdrant for Vector Search",
            entry_type=KnowledgeEntryType.ARCHITECTURE_DECISION,
            version="1.0.0",
            licence="MIT",
            status=KnowledgeStatus.VERIFIED,
            provenance=_prov(),
            summary="ADR for vector storage",
            tags=["vector", "qdrant"],
        )
    )

    updated = lib.update_status("bp-resend", KnowledgeStatus.VERIFIED)
    assert updated.status == KnowledgeStatus.VERIFIED

    assert len(lib.search(query="qdrant")) == 1
    assert len(lib.search(entry_type=KnowledgeEntryType.BLUEPRINT)) == 1
    assert len(lib.search(licence="apache-2.0")) == 1
    assert len(lib.search(status=KnowledgeStatus.VERIFIED)) == 2
    assert len(lib.search(tags=["container"])) == 1
    assert len(lib.search(tags=["nonexistent"])) == 0


def test_validation_errors() -> None:
    with pytest.raises(ValueError, match="source_repo"):
        ProvenanceRecord(source_repo="", commit_sha="abc")

    with pytest.raises(ValueError, match="licence"):
        KnowledgeEntry(
            entry_id="x",
            name="X",
            entry_type=KnowledgeEntryType.PATTERN,
            version="1.0.0",
            licence="  ",
            status=KnowledgeStatus.DRAFT,
            provenance=_prov(),
        )
