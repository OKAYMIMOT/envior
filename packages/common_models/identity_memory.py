"""Canonical loader for ENVIOR's People, Process & Technology Identity Constitution.

Provides a deterministic, strict-typed, fallback-safe representation of ENVIOR's
identity document so the Control Plane, Local AI Bridge, Autonomous Runner, and
MCP/CLI agents all share the exact same People/Process/Technology memory contract.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

IDENTITY_DOC_REL_PATH = "docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md"
IDENTITY_MEMORY_TITLE = "ENVIOR Identity Constitution (People, Process & Technology)"
IDENTITY_MEMORY_TYPE = "project_identity_constitution"
IDENTITY_VERSION = "1.0.0"

_CANONICAL_PROMPT_DIGEST = (
    "ENVIOR IDENTITY CONSTITUTION (PEOPLE, PROCESS & TECHNOLOGY):\n"
    "- IDENTITY: Sovereign CLI + API-first AI Software Intelligence Foundry, Main Project Hub & "
    "Isolated POC Lab (Understand -> Evaluate -> Plan -> Compose -> Execute -> Validate -> Learn).\n"
    "- PEOPLE: Built for solo founder/operator Miles & real-world end-users across canonical "
    "portfolio (ENVIOR, Harborlight, MovingOn, FilmBrain). Enforce backend RBAC (6 roles), "
    "7-specialist Discovery synthesis (preserving disagreements), strict author-vs-auditor "
    "separation, and human approval for destructive/billable/promotion actions.\n"
    "- PROCESS: Durable 7-stage MDS lifecycle (BOOTSTRAP->DISCOVERY->INTAKE->BUILD_REPAIR->"
    "VERIFY->PREVIEW->LEARN). Reuse-first planning with SHA-256 provenance & copyleft (AGPL) "
    "blocking, branch-isolated $0 local edits, bounded repair loop, 14 independent verification "
    "gates + Rule 001 UI button/link integrity, honest raw-state assertions, and +1 verified L3 "
    "capability per approved run.\n"
    "- TECHNOLOGY: FastAPI Control Plane (/api/v1) is authoritative; 8-section v2 Hub UI "
    "(zero dead buttons, same-origin /api/v1/preview/{slug}); 4-tier model routing "
    "(indexed -> deterministic -> $0 local Ollama qwen3:8b/qwen2.5-coder:14b/qwen2.5:3b -> "
    "allowlisted remote gemini-neon-low/gemini-hydrogen-low ONLY); fail-closed security, "
    "no pickle, Docker sandboxing, and atomic SQLite WAL / PostgreSQL persistence."
)

_CANONICAL_EVIDENCE_REFS: tuple[str, ...] = (
    IDENTITY_DOC_REL_PATH,
    "AGENTS.md",
    "docs/RELEASE_SIGNOFF_PR0_PR17.md",
    "docs/plans/ENVIOR_V2_HUB_ROADMAP.md",
)

_CANONICAL_OUTCOME_LINKS: tuple[str, ...] = (
    "docs/plans/ENVIOR_IDENTITY_MEMORY_ROADMAP.md",
    "docs/plans/ENVIOR_IDENTITY_MEMORY_PRS.md",
)


class IdentityConstitutionPayload(BaseModel):
    """Structured snapshot of ENVIOR's People, Process & Technology constitution."""

    model_config = ConfigDict(frozen=True)

    title: str
    version: str
    sha256: str
    source_path: str
    loaded_from_file: bool
    prompt_digest: str
    full_markdown: str
    evidence_refs: list[str] = Field(default_factory=list)
    outcome_links: list[str] = Field(default_factory=list)
    pillars: list[str] = Field(default_factory=lambda: ["People", "Process", "Technology"])


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_envior_identity_context(repo_root: Path | None = None) -> IdentityConstitutionPayload:
    """Load ENVIOR's Identity Constitution from disk with deterministic fallback."""
    root = (repo_root or _default_repo_root()).resolve()
    doc_path = root / IDENTITY_DOC_REL_PATH
    if doc_path.is_file():
        full_md = doc_path.read_text(encoding="utf-8")
        loaded = True
    else:
        full_md = f"# {IDENTITY_MEMORY_TITLE}\n\n{_CANONICAL_PROMPT_DIGEST}\n"
        loaded = False

    digest_sha = hashlib.sha256(full_md.encode("utf-8")).hexdigest()
    return IdentityConstitutionPayload(
        title=IDENTITY_MEMORY_TITLE,
        version=IDENTITY_VERSION,
        sha256=digest_sha,
        source_path=IDENTITY_DOC_REL_PATH,
        loaded_from_file=loaded,
        prompt_digest=_CANONICAL_PROMPT_DIGEST,
        full_markdown=full_md,
        evidence_refs=list(_CANONICAL_EVIDENCE_REFS),
        outcome_links=list(_CANONICAL_OUTCOME_LINKS),
    )


def format_identity_prompt_block(repo_root: Path | None = None) -> str:
    """Return a compact, deterministic prompt header for local Ollama & subagents."""
    ctx = load_envior_identity_context(repo_root)
    return (
        f"{ctx.prompt_digest}\n"
        f"[Identity Constitution SHA-256: {ctx.sha256[:16]} | Source: {ctx.source_path}]"
    )


def build_identity_memory_record(repo_root: Path | None = None) -> dict[str, Any]:
    """Build the canonical Engineering Memory payload for /api/v1/engineering-memory."""
    ctx = load_envior_identity_context(repo_root)
    return {
        "category": "governance",
        "title": ctx.title,
        "summary": (
            f"Canonical People, Process & Technology constitution (v{ctx.version}, "
            f"sha256:{ctx.sha256[:16]}). {ctx.prompt_digest}"
        ),
        "evidence_refs": ctx.evidence_refs,
        "outcome_links": ctx.outcome_links,
        "confidence": 1.0,
        "reviewed": True,
        "memory_type": IDENTITY_MEMORY_TYPE,
        "source": "founder_constitution",
        "scope": "shared",
    }
