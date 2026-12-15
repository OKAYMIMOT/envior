"""P3-03 — Source-aware composition engine.

Reuses real, commit-pinned source code safely and reproducibly:
- Resolves immutable source snapshots via `workers.foundry.source_resolver`
- Resolves exact files and AST symbols with SHA-256 digests
- Builds deterministic dependency-ordered assembly plans with cycle detection
- Enforces license policy BEFORE any workspace assembly begins
- Supports copy (untouched), configure, and extend operations with modification tracking
- Preserves upstream LICENSE/NOTICE files and generates PROVENANCE.md, CycloneDX SBOM,
  and a reproducible `assembly.manifest.json`
"""

from __future__ import annotations

import ast
import hashlib
import heapq
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.foundry.reuse_first_assembly import DEFAULT_L3_VERIFIED_CAPABILITIES
from workers.foundry.source_resolver import (
    ResolvedFile,
    ResolvedSourceBundle,
    SourceResolutionError,
    _sha256_bytes,
    resolve_capability_source,
)
from workers.intelligence.dna_analyzer import _detect_spdx_license
from workers.provisioning.builder import slugify

VALID_OPERATIONS = frozenset({"copy", "configure", "extend"})

_L3_CAPABILITY_INDEX: dict[str, dict[str, Any]] = {
    str(item["name"]): dict(item) for item in DEFAULT_L3_VERIFIED_CAPABILITIES
}


class CompositionError(ValueError):
    """Base error for source-aware composition failures."""


class LicensePolicyError(CompositionError):
    """Raised before assembly when a source violates the configured license policy."""


class SymbolResolutionError(SourceResolutionError):
    """Raised when a requested symbol cannot be resolved from a pinned source file."""


class DependencyCycleError(CompositionError):
    """Raised when the capability dependency graph has a cycle or missing dependency."""


class ReproducibilityError(CompositionError):
    """Raised when reproducing a build from a manifest does not match pinned digests."""


@dataclass(frozen=True)
class LicensePolicy:
    """License allow/block and attribution policy enforced prior to assembly."""

    allowed_licenses: frozenset[str] = frozenset(
        {
            "MIT",
            "APACHE-2.0",
            "BSD-2-CLAUSE",
            "BSD-3-CLAUSE",
            "ISC",
            "MPL-2.0",
            "UNLICENSE",
            "0BSD",
        }
    )
    blocked_licenses: frozenset[str] = frozenset(
        {
            "GPL-2.0",
            "GPL-3.0",
            "AGPL-3.0",
            "LGPL-3.0",
            "SSPL-1.0",
        }
    )
    require_notice_for: frozenset[str] = frozenset(
        {
            "MIT",
            "APACHE-2.0",
            "BSD-2-CLAUSE",
            "BSD-3-CLAUSE",
            "ISC",
        }
    )
    allow_unknown: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_licenses": sorted(self.allowed_licenses),
            "blocked_licenses": sorted(self.blocked_licenses),
            "require_notice_for": sorted(self.require_notice_for),
            "allow_unknown": self.allow_unknown,
        }


@dataclass(frozen=True)
class SourceCompositionSpec:
    """Pinned source specification for one capability in a composition plan."""

    capability_name: str
    repo_root: Path
    repo_url: str
    expected_commit: str
    source_paths: tuple[str, ...]
    expected_hashes: dict[str, str] = field(default_factory=dict)
    symbols: dict[str, tuple[str, ...]] = field(default_factory=dict)
    depends_on: tuple[str, ...] = field(default_factory=tuple)
    license_spdx: str | None = None
    operation: str = "copy"
    config_replacements: dict[str, str] = field(default_factory=dict)
    extension_code: str = ""
    modification_reason: str = ""


@dataclass(frozen=True)
class ResolvedSymbol:
    """Exact symbol resolved from a pinned source file."""

    symbol: str
    kind: str
    source_path: str
    lineno: int
    end_lineno: int
    sha256: str


@dataclass(frozen=True)
class AssemblyStep:
    """Single step in a dependency-ordered assembly plan."""

    order: int
    capability_name: str
    origin_repo: str
    origin_commit: str
    depends_on: tuple[str, ...]
    operation: str
    license_spdx: str
    source_paths: tuple[str, ...]
    resolved_symbols: tuple[ResolvedSymbol, ...]
    config_replacements: dict[str, str] = field(default_factory=dict)
    extension_code: str = ""
    modification_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "capability_name": self.capability_name,
            "origin_repo": self.origin_repo,
            "origin_commit": self.origin_commit,
            "depends_on": list(self.depends_on),
            "operation": self.operation,
            "license_spdx": self.license_spdx,
            "source_paths": list(self.source_paths),
            "resolved_symbols": [asdict(sym) for sym in self.resolved_symbols],
            "config_replacements": dict(self.config_replacements),
            "extension_code": self.extension_code,
            "modification_reason": self.modification_reason,
        }


def get_l3_capability_metadata(capability_name: str) -> dict[str, Any] | None:
    """Return metadata for a known L3-verified ENVIOR capability if registered."""
    entry = _L3_CAPABILITY_INDEX.get(capability_name)
    return dict(entry) if entry is not None else None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_json_sha256(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _normalize_spdx(license_id: str | None) -> str:
    if not license_id or not license_id.strip():
        return "UNKNOWN"
    return license_id.strip().upper()


def _detect_bundle_license(
    spec: SourceCompositionSpec,
    bundle: ResolvedSourceBundle,
) -> str:
    """Resolve effective SPDX license from notice files, spec, or L3 catalog metadata."""
    detected: str | None = None
    for notice in bundle.license_notices:
        # Use ENVIOR's existing SPDX detector on the source notice file when available.
        notice_path = spec.repo_root.resolve() / notice.rel_path
        if notice_path.is_file():
            candidate = _detect_spdx_license(notice_path)
            if candidate and candidate.lower() != "unknown":
                detected = candidate
                break

    if spec.license_spdx and spec.license_spdx.strip():
        declared = spec.license_spdx.strip()
        if detected and _normalize_spdx(detected) != _normalize_spdx(declared):
            raise LicensePolicyError(
                f"License mismatch for '{spec.capability_name}': declared {declared!r} "
                f"but notice file indicates {detected!r}."
            )
        return declared

    if detected:
        return detected

    l3_meta = get_l3_capability_metadata(spec.capability_name)
    if l3_meta and l3_meta.get("license"):
        return str(l3_meta["license"])

    return "UNKNOWN"


def resolve_symbols_in_file(
    rf: ResolvedFile,
    symbol_names: tuple[str, ...],
) -> tuple[ResolvedSymbol, ...]:
    """Resolve exact symbols (functions, classes, assignments) from a resolved file."""
    if not symbol_names:
        return ()

    text = rf.content.decode("utf-8")
    lines = text.splitlines(keepends=True)

    if rf.rel_path.endswith(".py"):
        try:
            tree = ast.parse(text, filename=rf.rel_path)
        except SyntaxError as exc:
            raise SymbolResolutionError(
                f"Cannot parse Python file '{rf.rel_path}' for symbol resolution: {exc}"
            ) from exc

        symbol_index: dict[str, tuple[str, int, int]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                symbol_index.setdefault(
                    node.name,
                    ("function", node.lineno, node.end_lineno or node.lineno),
                )
            elif isinstance(node, ast.AsyncFunctionDef):
                symbol_index.setdefault(
                    node.name,
                    ("async_function", node.lineno, node.end_lineno or node.lineno),
                )
            elif isinstance(node, ast.ClassDef):
                symbol_index.setdefault(
                    node.name,
                    ("class", node.lineno, node.end_lineno or node.lineno),
                )
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        symbol_index.setdefault(
                            target.id,
                            ("assignment", node.lineno, node.end_lineno or node.lineno),
                        )
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                symbol_index.setdefault(
                    node.target.id,
                    ("assignment", node.lineno, node.end_lineno or node.lineno),
                )

        resolved: list[ResolvedSymbol] = []
        for sym in symbol_names:
            if sym not in symbol_index:
                raise SymbolResolutionError(
                    f"Symbol '{sym}' not found in pinned source file '{rf.rel_path}' "
                    f"({rf.origin_repo}@{rf.origin_commit})."
                )
            kind, lineno, end_lineno = symbol_index[sym]
            snippet = "".join(lines[lineno - 1 : end_lineno]).encode("utf-8")
            resolved.append(
                ResolvedSymbol(
                    symbol=sym,
                    kind=kind,
                    source_path=rf.rel_path,
                    lineno=lineno,
                    end_lineno=end_lineno,
                    sha256=_sha256_bytes(snippet),
                )
            )
        return tuple(resolved)

    # Non-Python fallback: exact symbol substring match with line span and digest.
    resolved_non_py: list[ResolvedSymbol] = []
    for sym in symbol_names:
        matched_line: int | None = None
        for idx, line in enumerate(lines, start=1):
            if sym in line:
                matched_line = idx
                break
        if matched_line is None:
            raise SymbolResolutionError(
                f"Symbol '{sym}' not found in pinned source file '{rf.rel_path}'."
            )
        snippet = lines[matched_line - 1].encode("utf-8")
        resolved_non_py.append(
            ResolvedSymbol(
                symbol=sym,
                kind="text_match",
                source_path=rf.rel_path,
                lineno=matched_line,
                end_lineno=matched_line,
                sha256=_sha256_bytes(snippet),
            )
        )
    return tuple(resolved_non_py)


def evaluate_license_policy(
    specs_and_bundles: list[tuple[SourceCompositionSpec, ResolvedSourceBundle]],
    policy: LicensePolicy,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Enforce license policy across all resolved bundles BEFORE any workspace write."""
    allowed_norm = {_normalize_spdx(lic) for lic in policy.allowed_licenses}
    blocked_norm = {_normalize_spdx(lic) for lic in policy.blocked_licenses}
    notice_norm = {_normalize_spdx(lic) for lic in policy.require_notice_for}

    license_map: dict[str, str] = {}
    audit_records: list[dict[str, Any]] = []

    for spec, bundle in specs_and_bundles:
        effective = _detect_bundle_license(spec, bundle)
        norm = _normalize_spdx(effective)

        if norm in blocked_norm:
            raise LicensePolicyError(
                f"License policy blocked '{spec.capability_name}': "
                f"license '{effective}' is in blocked set."
            )
        if norm == "UNKNOWN" and not policy.allow_unknown:
            raise LicensePolicyError(
                f"License policy rejected '{spec.capability_name}': "
                "unknown license is not permitted."
            )
        if allowed_norm and norm != "UNKNOWN" and norm not in allowed_norm:
            raise LicensePolicyError(
                f"License policy rejected '{spec.capability_name}': "
                f"license '{effective}' is not in allowed set."
            )
        if norm in notice_norm and not bundle.license_notices:
            raise LicensePolicyError(
                f"License policy rejected '{spec.capability_name}': "
                f"license '{effective}' requires upstream LICENSE/NOTICE attribution file."
            )

        license_map[spec.capability_name] = effective
        audit_records.append(
            {
                "capability_name": spec.capability_name,
                "origin_repo": bundle.origin_repo,
                "origin_commit": bundle.origin_commit,
                "license_spdx": effective,
                "notice_files": [n.rel_path for n in bundle.license_notices],
                "policy_status": "allowed",
            }
        )

    return license_map, audit_records


def build_dependency_ordered_plan(
    specs_and_bundles: list[tuple[SourceCompositionSpec, ResolvedSourceBundle]],
    resolved_symbols_map: dict[str, tuple[ResolvedSymbol, ...]],
    license_map: dict[str, str],
) -> list[AssemblyStep]:
    """Build a deterministic topological assembly plan (dependencies assembled first)."""
    by_name: dict[str, tuple[SourceCompositionSpec, ResolvedSourceBundle]] = {
        spec.capability_name: (spec, bundle) for spec, bundle in specs_and_bundles
    }
    in_degree: dict[str, int] = {name: 0 for name in by_name}
    dependents: dict[str, list[str]] = {name: [] for name in by_name}

    for name, (spec, _) in by_name.items():
        seen_deps: set[str] = set()
        for dep in spec.depends_on:
            if dep == name:
                raise DependencyCycleError(f"Capability '{name}' cannot depend on itself.")
            if dep not in by_name:
                raise DependencyCycleError(
                    f"Capability '{name}' depends on unknown capability '{dep}'."
                )
            if dep in seen_deps:
                continue
            seen_deps.add(dep)
            dependents[dep].append(name)
            in_degree[name] += 1

    ready_heap: list[str] = [name for name, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    ordered_names: list[str] = []

    while ready_heap:
        current = heapq.heappop(ready_heap)
        ordered_names.append(current)
        for nxt in sorted(dependents[current]):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)

    if len(ordered_names) != len(by_name):
        remaining = sorted(name for name, deg in in_degree.items() if deg > 0)
        raise DependencyCycleError(
            f"Circular dependency detected among capabilities: {', '.join(remaining)}"
        )

    plan: list[AssemblyStep] = []
    for order_idx, name in enumerate(ordered_names, start=1):
        spec, bundle = by_name[name]
        plan.append(
            AssemblyStep(
                order=order_idx,
                capability_name=name,
                origin_repo=bundle.origin_repo,
                origin_commit=bundle.origin_commit,
                depends_on=tuple(sorted(set(spec.depends_on))),
                operation=spec.operation,
                license_spdx=license_map[name],
                source_paths=tuple(rf.rel_path for rf in bundle.files),
                resolved_symbols=resolved_symbols_map.get(name, ()),
                config_replacements=dict(spec.config_replacements),
                extension_code=spec.extension_code,
                modification_reason=spec.modification_reason,
            )
        )
    return plan


def _apply_source_operation(
    rf: ResolvedFile,
    spec: SourceCompositionSpec,
) -> tuple[bytes, str, str]:
    """Apply copy/configure/extend operation and return (bytes, modification_status, reason)."""
    if spec.operation == "copy":
        return rf.content, "untouched", ""

    if spec.operation == "configure":
        text = rf.content.decode("utf-8")
        updated = text
        for key in sorted(spec.config_replacements):
            updated = updated.replace(key, spec.config_replacements[key])
        out_bytes = updated.encode("utf-8")
        if out_bytes == rf.content:
            return out_bytes, "untouched", spec.modification_reason
        reason = spec.modification_reason or (
            f"Configured placeholders: {', '.join(sorted(spec.config_replacements))}"
        )
        return out_bytes, "modified", reason

    if spec.operation == "extend":
        if not spec.extension_code.strip():
            raise CompositionError(
                f"Operation 'extend' for '{spec.capability_name}' requires non-empty extension_code."
            )
        base_text = rf.content.decode("utf-8")
        if base_text and not base_text.endswith("\n"):
            base_text += "\n"
        banner = f"\n# --- ENVIOR EXTENSION ({spec.capability_name}) ---\n"
        ext = spec.extension_code
        if not ext.endswith("\n"):
            ext += "\n"
        out_bytes = (base_text + banner + ext).encode("utf-8")
        reason = spec.modification_reason or f"Extended '{rf.rel_path}' for {spec.capability_name}"
        return out_bytes, "modified", reason

    raise CompositionError(f"Unsupported source operation: {spec.operation!r}")


def _build_sbom(
    project_name: str,
    plan: list[AssemblyStep],
    fragments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Generate a deterministic CycloneDX 1.5 SBOM from the composed plan and fragments."""
    frags_by_cap: dict[str, list[dict[str, Any]]] = {}
    for frag in fragments:
        frags_by_cap.setdefault(str(frag["capability_name"]), []).append(frag)

    components: list[dict[str, Any]] = []
    for step in plan:
        cap_frags = frags_by_cap.get(step.capability_name, [])
        combined_hash = _canonical_json_sha256(
            {
                "capability_name": step.capability_name,
                "origin_commit": step.origin_commit,
                "files": [
                    {"path": f["origin_path"], "sha256": f["assembled_sha256"]} for f in cap_frags
                ],
            }
        )
        components.append(
            {
                "type": "library",
                "name": step.capability_name,
                "version": step.origin_commit,
                "licenses": [{"license": {"id": step.license_spdx}}],
                "hashes": [{"alg": "SHA-256", "content": combined_hash}],
                "externalReferences": [{"type": "vcs", "url": step.origin_repo}],
                "properties": [
                    {"name": "envior:assembly_order", "value": str(step.order)},
                    {"name": "envior:operation", "value": step.operation},
                    {"name": "envior:depends_on", "value": ",".join(step.depends_on)},
                ],
            }
        )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "component": {
                "name": project_name,
                "type": "application",
            }
        },
        "components": components,
    }


def _render_provenance_markdown(
    project_name: str,
    fragments: list[dict[str, Any]],
    notice_records: list[dict[str, Any]],
) -> str:
    """Render human-readable PROVENANCE.md tracing every fragment and notice."""
    lines = [
        f"# Source Provenance & Attribution — {project_name}",
        "",
        "## Reused Source Fragments",
        "",
        "| Order | Fragment ID | Capability | Origin Repo | Commit | Origin Path | Dest Path | Symbols | License | Operation | Status | Origin SHA-256 | Assembled SHA-256 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for frag in fragments:
        sym_list = ", ".join(s["symbol"] for s in frag["symbols"]) or "-"
        lines.append(
            f"| {frag['assembly_order']} | `{frag['fragment_id']}` | `{frag['capability_name']}` "
            f"| `{frag['origin_repo']}` | `{frag['origin_commit']}` | `{frag['origin_path']}` "
            f"| `{frag['dest_path']}` | `{sym_list}` | `{frag['license_spdx']}` "
            f"| `{frag['operation']}` | `{frag['modification_status']}` "
            f"| `{frag['origin_sha256'][:12]}` | `{frag['assembled_sha256'][:12]}` |"
        )
    lines.extend(
        [
            "",
            "## Preserved License Notices",
            "",
            "| Capability | Origin Path | Dest Path | SHA-256 |",
            "| :--- | :--- | :--- | :--- |",
        ]
    )
    for notice in notice_records:
        lines.append(
            f"| `{notice['capability_name']}` | `{notice['origin_path']}` "
            f"| `{notice['dest_path']}` | `{notice['sha256'][:12]}` |"
        )
    return "\n".join(lines) + "\n"


def compose_from_sources(
    *,
    project_name: str,
    specs: list[SourceCompositionSpec],
    output_root: Path,
    license_policy: LicensePolicy | None = None,
    require_multi_repo: bool = False,
) -> dict[str, Any]:
    """Compose a workspace safely and reproducibly from pinned source snapshots.

    Enforces commit pinning, hash verification, symbol resolution, dependency ordering,
    and license policy BEFORE writing any files to `output_root`.
    """
    safe_project = validate_project_name(project_name)
    if not specs:
        raise CompositionError("At least one SourceCompositionSpec is required.")

    policy = license_policy or LicensePolicy()
    seen_caps: set[str] = set()
    specs_and_bundles: list[tuple[SourceCompositionSpec, ResolvedSourceBundle]] = []
    resolved_symbols_map: dict[str, tuple[ResolvedSymbol, ...]] = {}

    # 1. Resolve immutable snapshots, exact files, and exact symbols BEFORE touching disk.
    for spec in specs:
        cap_name = validate_identifier(spec.capability_name, field="capability_name")
        if cap_name in seen_caps:
            raise CompositionError(f"Duplicate capability in composition plan: '{cap_name}'.")
        if spec.operation not in VALID_OPERATIONS:
            raise CompositionError(
                f"Invalid operation '{spec.operation}' for '{cap_name}'. "
                f"Expected one of {sorted(VALID_OPERATIONS)}."
            )
        seen_caps.add(cap_name)

        bundle = resolve_capability_source(
            capability_name=cap_name,
            repo_root=spec.repo_root,
            repo_url=spec.repo_url,
            expected_commit=spec.expected_commit,
            source_paths=list(spec.source_paths),
            expected_hashes=dict(spec.expected_hashes),
        )

        # Verify every requested symbol exists in its resolved file.
        files_by_rel = {rf.rel_path: rf for rf in bundle.files}
        cap_symbols: list[ResolvedSymbol] = []
        for rel_path, sym_names in sorted(spec.symbols.items()):
            norm_rel = Path(rel_path).as_posix()
            if norm_rel not in files_by_rel:
                raise SymbolResolutionError(
                    f"Requested symbol file '{rel_path}' is not in source_paths for '{cap_name}'."
                )
            cap_symbols.extend(resolve_symbols_in_file(files_by_rel[norm_rel], tuple(sym_names)))

        resolved_symbols_map[cap_name] = tuple(cap_symbols)
        specs_and_bundles.append((spec, bundle))

    # 2. Enforce license policy BEFORE assembly (fail closed with zero workspace side effects).
    license_map, license_audit = evaluate_license_policy(specs_and_bundles, policy)

    # 3. Verify multi-repo constraint when requested.
    distinct_repos = sorted({bundle.origin_repo for _, bundle in specs_and_bundles})
    if require_multi_repo and len(distinct_repos) < 2:
        raise CompositionError(
            "Multi-repository composition requires pinned source from at least 2 independent repositories."
        )

    # 4. Build deterministic dependency-ordered assembly plan.
    plan = build_dependency_ordered_plan(specs_and_bundles, resolved_symbols_map, license_map)
    bundle_by_cap = {spec.capability_name: (spec, bundle) for spec, bundle in specs_and_bundles}

    # 5. Assemble workspace in dependency order.
    ws = (output_root.resolve() / slugify(safe_project)).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    reused_root = ws / "reused"
    reused_root.mkdir(parents=True, exist_ok=True)
    (reused_root / "__init__.py").write_text("", encoding="utf-8")

    fragments: list[dict[str, Any]] = []
    notice_records: list[dict[str, Any]] = []
    fragment_counter = 0

    for step in plan:
        spec, bundle = bundle_by_cap[step.capability_name]
        cap_slug = slugify(step.capability_name).replace("-", "_")
        cap_root = reused_root / cap_slug
        cap_root.mkdir(parents=True, exist_ok=True)
        init_file = cap_root / "__init__.py"
        if not init_file.exists():
            init_file.write_text("", encoding="utf-8")

        syms_by_file: dict[str, list[dict[str, Any]]] = {}
        for sym in step.resolved_symbols:
            syms_by_file.setdefault(sym.source_path, []).append(asdict(sym))

        for rf in bundle.files:
            fragment_counter += 1
            dest = (cap_root / rf.rel_path).resolve()
            if not dest.is_relative_to(cap_root.resolve()):
                raise CompositionError(f"Refusing path escape in reused file: {rf.rel_path}")
            dest.parent.mkdir(parents=True, exist_ok=True)

            out_bytes, mod_status, mod_reason = _apply_source_operation(rf, spec)
            dest.write_bytes(out_bytes)
            written_sha = _sha256_file(dest)
            expected_written = _sha256_bytes(out_bytes)
            if written_sha != expected_written:
                raise CompositionError(f"Written hash verification failed for {rf.rel_path}")
            if mod_status == "untouched" and written_sha != rf.sha256:
                raise CompositionError(
                    f"Untouched file hash mismatch for {rf.rel_path}: "
                    f"expected {rf.sha256}, got {written_sha}"
                )

            fragments.append(
                {
                    "fragment_id": f"frag-{fragment_counter:03d}",
                    "assembly_order": step.order,
                    "capability_name": step.capability_name,
                    "origin_repo": rf.origin_repo,
                    "origin_commit": rf.origin_commit,
                    "origin_path": rf.rel_path,
                    "dest_path": dest.relative_to(ws).as_posix(),
                    "symbols": syms_by_file.get(rf.rel_path, []),
                    "license_spdx": step.license_spdx,
                    "operation": step.operation,
                    "modification_status": mod_status,
                    "modification_reason": mod_reason,
                    "origin_sha256": rf.sha256,
                    "assembled_sha256": written_sha,
                }
            )

        for notice in bundle.license_notices:
            ndest = (ws / "LICENSES" / cap_slug / notice.rel_path).resolve()
            if not ndest.is_relative_to((ws / "LICENSES").resolve()):
                raise CompositionError(f"Refusing license notice path escape: {notice.rel_path}")
            ndest.parent.mkdir(parents=True, exist_ok=True)
            ndest.write_bytes(notice.content)
            notice_sha = _sha256_file(ndest)
            if notice_sha != notice.sha256:
                raise CompositionError(
                    f"License notice hash verification failed for {notice.rel_path}"
                )
            notice_records.append(
                {
                    "capability_name": step.capability_name,
                    "origin_repo": notice.origin_repo,
                    "origin_commit": notice.origin_commit,
                    "origin_path": notice.rel_path,
                    "dest_path": ndest.relative_to(ws).as_posix(),
                    "sha256": notice_sha,
                }
            )

    # 6. Generate CycloneDX SBOM and PROVENANCE.md.
    sbom = _build_sbom(safe_project, plan, fragments)
    sbom_path = ws / "sbom.cdx.json"
    sbom_path.write_text(json.dumps(sbom, indent=2) + "\n", encoding="utf-8")

    provenance_md = _render_provenance_markdown(safe_project, fragments, notice_records)
    provenance_path = ws / "PROVENANCE.md"
    provenance_path.write_text(provenance_md, encoding="utf-8")

    untouched_fragments = [f for f in fragments if f["modification_status"] == "untouched"]
    modified_fragments = [f for f in fragments if f["modification_status"] == "modified"]

    # 7. Compute deterministic reproducibility digest (excluding host-dependent paths).
    reproducible_payload = {
        "schema_version": "3.0",
        "project_name": safe_project,
        "independent_source_repos": distinct_repos,
        "license_policy": policy.to_dict(),
        "assembly_plan": [step.to_dict() for step in plan],
        "fragments": fragments,
        "license_notices": notice_records,
        "sbom": sbom,
    }
    reproducibility_digest = _canonical_json_sha256(reproducible_payload)

    manifest: dict[str, Any] = {
        **reproducible_payload,
        "reproducibility_digest": reproducibility_digest,
        "license_audit": license_audit,
        "summary": {
            "capability_count": len(plan),
            "independent_repo_count": len(distinct_repos),
            "fragment_count": len(fragments),
            "untouched_count": len(untouched_fragments),
            "modified_count": len(modified_fragments),
            "notice_count": len(notice_records),
        },
        "workspace_path": str(ws),
        "sbom_path": "sbom.cdx.json",
        "provenance_path": "PROVENANCE.md",
    }
    (ws / "assembly.manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def verify_workspace_provenance(workspace_dir: Path) -> dict[str, Any]:
    """Verify every reused fragment, license notice, and modification status in a workspace."""
    ws = workspace_dir.resolve()
    manifest_path = ws / "assembly.manifest.json"
    if not manifest_path.is_file():
        raise CompositionError(f"Missing assembly manifest: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    missing_files: list[str] = []
    tampered_files: list[dict[str, Any]] = []
    untouched_files: list[str] = []
    modified_files: list[str] = []

    for frag in manifest.get("fragments", []):
        dest_rel = str(frag["dest_path"])
        dest = (ws / dest_rel).resolve()
        if not dest.is_relative_to(ws) or not dest.is_file():
            missing_files.append(dest_rel)
            continue
        actual_sha = _sha256_file(dest)
        expected_assembled = str(frag["assembled_sha256"])
        expected_origin = str(frag["origin_sha256"])
        if actual_sha != expected_assembled:
            tampered_files.append(
                {
                    "dest_path": dest_rel,
                    "expected_sha256": expected_assembled,
                    "actual_sha256": actual_sha,
                }
            )
            continue
        if actual_sha == expected_origin and frag.get("modification_status") == "untouched":
            untouched_files.append(dest_rel)
        else:
            modified_files.append(dest_rel)

    notice_checks_passed = True
    for notice in manifest.get("license_notices", []):
        ndest_rel = str(notice["dest_path"])
        ndest = (ws / ndest_rel).resolve()
        if not ndest.is_relative_to(ws) or not ndest.is_file():
            missing_files.append(ndest_rel)
            notice_checks_passed = False
            continue
        if _sha256_file(ndest) != str(notice["sha256"]):
            tampered_files.append(
                {
                    "dest_path": ndest_rel,
                    "expected_sha256": str(notice["sha256"]),
                    "actual_sha256": _sha256_file(ndest),
                }
            )
            notice_checks_passed = False

    sbom_exists = (ws / str(manifest.get("sbom_path", "sbom.cdx.json"))).is_file()
    provenance_exists = (ws / str(manifest.get("provenance_path", "PROVENANCE.md"))).is_file()
    if not sbom_exists:
        missing_files.append(str(manifest.get("sbom_path", "sbom.cdx.json")))
    if not provenance_exists:
        missing_files.append(str(manifest.get("provenance_path", "PROVENANCE.md")))

    verified = not missing_files and not tampered_files and notice_checks_passed
    return {
        "verified": verified,
        "reproducibility_digest": manifest.get("reproducibility_digest"),
        "untouched_count": len(untouched_files),
        "modified_count": len(modified_files),
        "untouched_files": untouched_files,
        "modified_files": modified_files,
        "missing_files": missing_files,
        "tampered_files": tampered_files,
        "notice_checks_passed": notice_checks_passed,
        "sbom_exists": sbom_exists,
        "provenance_exists": provenance_exists,
    }


def reproduce_from_manifest(
    *,
    manifest_path: Path,
    repo_roots: dict[str, Path],
    output_root: Path,
    license_policy: LicensePolicy | None = None,
) -> dict[str, Any]:
    """Reproduce a composed workspace deterministically from a manifest and pinned repo roots."""
    if not manifest_path.is_file():
        raise ReproducibilityError(f"Manifest not found: {manifest_path}")

    original = json.loads(manifest_path.read_text(encoding="utf-8"))
    fragments_by_cap: dict[str, list[dict[str, Any]]] = {}
    for frag in original.get("fragments", []):
        fragments_by_cap.setdefault(str(frag["capability_name"]), []).append(frag)

    reconstructed_specs: list[SourceCompositionSpec] = []
    for step in original.get("assembly_plan", []):
        origin_repo = str(step["origin_repo"])
        if origin_repo not in repo_roots:
            raise ReproducibilityError(
                f"Missing pinned repo_root mapping for origin repository '{origin_repo}'."
            )
        cap_name = str(step["capability_name"])
        cap_frags = fragments_by_cap.get(cap_name, [])
        expected_hashes = {
            str(f["origin_path"]): str(f["origin_sha256"]) for f in cap_frags
        }
        symbols_by_path: dict[str, list[str]] = {}
        for sym in step.get("resolved_symbols", []):
            symbols_by_path.setdefault(str(sym["source_path"]), []).append(str(sym["symbol"]))

        reconstructed_specs.append(
            SourceCompositionSpec(
                capability_name=cap_name,
                repo_root=repo_roots[origin_repo],
                repo_url=origin_repo,
                expected_commit=str(step["origin_commit"]),
                source_paths=tuple(str(p) for p in step["source_paths"]),
                expected_hashes=expected_hashes,
                symbols={k: tuple(v) for k, v in symbols_by_path.items()},
                depends_on=tuple(str(d) for d in step.get("depends_on", [])),
                license_spdx=str(step["license_spdx"]),
                operation=str(step["operation"]),
                config_replacements=dict(step.get("config_replacements", {})),
                extension_code=str(step.get("extension_code", "")),
                modification_reason=str(step.get("modification_reason", "")),
            )
        )

    effective_policy = license_policy
    if effective_policy is None and "license_policy" in original:
        lp = original["license_policy"]
        effective_policy = LicensePolicy(
            allowed_licenses=frozenset(lp.get("allowed_licenses", ())),
            blocked_licenses=frozenset(lp.get("blocked_licenses", ())),
            require_notice_for=frozenset(lp.get("require_notice_for", ())),
            allow_unknown=bool(lp.get("allow_unknown", False)),
        )

    reproduced = compose_from_sources(
        project_name=str(original["project_name"]),
        specs=reconstructed_specs,
        output_root=output_root,
        license_policy=effective_policy,
    )

    if reproduced["reproducibility_digest"] != original["reproducibility_digest"]:
        raise ReproducibilityError(
            "Reproduced build digest does not match original manifest: "
            f"expected {original['reproducibility_digest']}, got {reproduced['reproducibility_digest']}"
        )

    reproduced["reproduced_from"] = str(manifest_path.resolve())
    reproduced["digest_match"] = True
    return reproduced
