"""PR 11.1: Repository intelligence audit — explicit coverage, frameworks, and limits."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from workers.intelligence.dna_analyzer import (
    ANALYZER_VERSION,
    LANG_MAP,
    MAX_FILES,
    SECRET_FILENAMES,
    SKIP_DIRS,
    analyze_repository,
)
from workers.intelligence.language_adapters import LanguageAdapterRegistry


@dataclass(frozen=True)
class LanguageCoverageSpec:
    """Explicit coverage specification for a supported language."""

    language: str
    extensions: tuple[str, ...]
    parser_version: str | None
    analysis_mode: str  # ast | regex | inventory_only
    extracts_symbols: bool
    extracts_routes: bool
    extracts_models: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FrameworkSupportSpec:
    """Explicit framework/pattern detection capability."""

    name: str
    language: str
    detection_mechanism: str
    artifacts_extracted: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SUPPORTED_FRAMEWORKS: tuple[FrameworkSupportSpec, ...] = (
    FrameworkSupportSpec(
        name="FastAPI / Flask / HTTP Decorators",
        language="Python",
        detection_mechanism=(
            "Python AST decorator inspection (@*.get/post/put/patch/delete/options/head)"
        ),
        artifacts_extracted=("routes",),
    ),
    FrameworkSupportSpec(
        name="Pydantic / SQLModel / SQLAlchemy / Django Models",
        language="Python",
        detection_mechanism="Python AST class base inspection (Base, BaseModel, SQLModel, Model)",
        artifacts_extracted=("models",),
    ),
    FrameworkSupportSpec(
        name="Express / Fastify / Router",
        language="JavaScript/TypeScript",
        detection_mechanism="Regex route pattern matching (app|router|fastify.<method>)",
        artifacts_extracted=("routes",),
    ),
    FrameworkSupportSpec(
        name="TypeScript Interfaces & Classes",
        language="TypeScript",
        detection_mechanism="Regex declaration matching (interface|type|class)",
        artifacts_extracted=("models", "symbols"),
    ),
    FrameworkSupportSpec(
        name="SQL DDL",
        language="SQL",
        detection_mechanism="Regex CREATE TABLE matching",
        artifacts_extracted=("models",),
    ),
)

ANALYSIS_LIMITS: dict[str, Any] = {
    "analyzer_version": ANALYZER_VERSION,
    "max_files": MAX_FILES,
    "skipped_directories": sorted(SKIP_DIRS),
    "excluded_secret_filenames": sorted(SECRET_FILENAMES),
    "static_analysis_only": True,
    "unsupported_ast_languages": ["Rust", "Terraform/OpenTofu"],
    "notes": [
        f"Repository inventory truncates at {MAX_FILES} files.",
        (
            "JavaScript, TypeScript, SQL, and Go use regex-based extraction "
            "(partial coverage), not full AST."
        ),
        (
            "Rust and Terraform/OpenTofu are inventoried by extension only "
            "without symbol/route/model extraction."
        ),
        "No runtime code execution or dynamic import resolution is performed.",
    ],
}


def get_supported_languages(
    registry: LanguageAdapterRegistry | None = None,
) -> list[LanguageCoverageSpec]:
    """Return explicit language coverage specs combining adapters and DNA inventory."""
    reg = registry or LanguageAdapterRegistry()
    specs: list[LanguageCoverageSpec] = []
    seen_extensions: set[str] = set()

    seen_adapters: set[int] = set()
    for adapter in reg._by_ext.values():
        if id(adapter) in seen_adapters:
            continue
        seen_adapters.add(id(adapter))
        exts = tuple(sorted(adapter.extensions))
        seen_extensions.update(exts)
        mode = "ast" if adapter.language == "Python" else "regex"
        specs.append(
            LanguageCoverageSpec(
                language=adapter.language,
                extensions=exts,
                parser_version=adapter.parser_version,
                analysis_mode=mode,
                extracts_symbols=True,
                extracts_routes=adapter.language in {"Python", "TypeScript/JavaScript", "Go"},
                extracts_models=True,
            )
        )

    # Inventory-only languages from dna_analyzer.LANG_MAP not covered by an adapter
    inventory_only: dict[str, list[str]] = {}
    for ext, lang in sorted(LANG_MAP.items()):
        if ext not in seen_extensions:
            inventory_only.setdefault(lang, []).append(ext)

    for lang, exts in sorted(inventory_only.items()):
        specs.append(
            LanguageCoverageSpec(
                language=lang,
                extensions=tuple(sorted(exts)),
                parser_version=None,
                analysis_mode="inventory_only",
                extracts_symbols=False,
                extracts_routes=False,
                extracts_models=False,
            )
        )

    return specs


def audit_repository_intelligence(repo_path: Path | None = None) -> dict[str, Any]:
    """Audit repository analysis coverage, supported frameworks, and explicit limits."""
    registry = LanguageAdapterRegistry()
    languages = [spec.to_dict() for spec in get_supported_languages(registry)]
    frameworks = [fw.to_dict() for fw in SUPPORTED_FRAMEWORKS]

    result: dict[str, Any] = {
        "analyzer_version": ANALYZER_VERSION,
        "supported_languages": languages,
        "supported_frameworks": frameworks,
        "analysis_limits": ANALYSIS_LIMITS,
    }

    if repo_path is not None:
        dna = analyze_repository(repo_path, name=repo_path.name)
        coverage_counts: dict[str, int] = {
            "full": 0,
            "partial": 0,
            "unsupported": 0,
            "parse_error": 0,
        }
        detected_languages: set[str] = set()
        for path in sorted(repo_path.rglob("*")):
            if not path.is_file():
                continue
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            if path.name in SECRET_FILENAMES:
                continue
            rel = str(path.relative_to(repo_path)).replace("\\", "/")
            parsed = registry.analyze_file(path, rel)
            status = parsed.coverage_status
            coverage_counts[status] = coverage_counts.get(status, 0) + 1
            if status != "unsupported":
                detected_languages.add(parsed.language)

        result["repository_audit"] = {
            "repo_path": str(repo_path),
            "detected_languages": sorted(detected_languages),
            "files_inventoried": sum(coverage_counts.values()),
            "coverage_counts": coverage_counts,
            "limitations": dna.get("limitations", []),
        }

    return result
