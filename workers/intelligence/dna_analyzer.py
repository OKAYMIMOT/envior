"""Phase 3 (v2): Deep evidence-linked Software DNA analyzer (AST, deps, SPDX licenses)."""

from __future__ import annotations

import ast
import json
import re
import tomllib
from pathlib import Path
from typing import Any

ANALYZER_VERSION = "2.0.0"
MAX_FILES = 2000
SKIP_DIRS = {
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
}
SECRET_FILENAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"}
LANG_MAP = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".tf": "Terraform/OpenTofu",
    ".go": "Go",
    ".rs": "Rust",
}
_HTTP_DECORATORS = {"get", "post", "put", "patch", "delete", "options", "head"}
_JS_ROUTE_RE = re.compile(
    r"\b(?:app|router|fastify)\.(get|post|put|patch|delete)\s*\(\s*['\"`]([^'\"`]+)['\"`]",
    re.IGNORECASE,
)
_ELECTRON_IPC_RE = re.compile(
    r"\bipcMain\.(handle|on)\s*\(\s*['\"`]([^'\"`]+)['\"`]",
)
_TS_MODEL_RE = re.compile(
    r"^\s*(?:export\s+)?(?:interface|type|class)\s+([A-Z][A-Za-z0-9_]*)\b", re.MULTILINE
)


def _extract_js_ts(path: Path, rel: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    routes: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []
    text = path.read_text(encoding="utf-8", errors="ignore")
    for m in _JS_ROUTE_RE.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        routes.append(
            {
                "method": m.group(1).upper(),
                "path": m.group(2),
                "handler": "js-route",
                "evidence": f"{rel}:{line}",
            }
        )
    for m in _ELECTRON_IPC_RE.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        routes.append(
            {
                "method": "IPC",
                "path": m.group(2),
                "handler": f"ipcMain.{m.group(1)}",
                "evidence": f"{rel}:{line}",
            }
        )
    for m in _TS_MODEL_RE.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        models.append(
            {
                "name": m.group(1),
                "bases": ["ts-type"],
                "evidence": f"{rel}:{line}",
            }
        )
    return routes, models


def _detect_spdx_license(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="ignore").lower()
    if "affero general public license" in text or "agpl" in text:
        return "AGPL-3.0"
    if "gnu general public license" in text or "gpl-3.0" in text:
        return "GPL-3.0"
    if "apache license" in text and "2.0" in text:
        return "Apache-2.0"
    if "mit license" in text or "permission is hereby granted, free of charge" in text:
        return "MIT"
    if "redistribution and use in source and binary forms" in text:
        return "BSD-3-Clause"
    if "isc license" in text:
        return "ISC"
    return "detected"


def _parse_dependencies(path: Path) -> list[str]:
    try:
        if path.name == "pyproject.toml":
            data = tomllib.loads(path.read_text(encoding="utf-8", errors="ignore"))
            deps = data.get("project", {}).get("dependencies", [])
            return [str(d) for d in deps] if isinstance(deps, list) else []
        if path.name == "package.json":
            data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            out: list[str] = []
            for section in ("dependencies", "devDependencies"):
                block = data.get(section, {})
                if isinstance(block, dict):
                    out.extend(f"{k}@{v}" for k, v in block.items())
            return out
    except Exception:
        return []
    return []


def _extract_python_ast(path: Path, rel: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    routes: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"), filename=rel)
    except SyntaxError:
        return routes, models

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                    method = dec.func.attr.lower()
                    if method in _HTTP_DECORATORS:
                        route_path = ""
                        if dec.args and isinstance(dec.args[0], ast.Constant):
                            route_path = str(dec.args[0].value)
                        routes.append(
                            {
                                "method": method.upper(),
                                "path": route_path,
                                "handler": node.name,
                                "evidence": f"{rel}:{node.lineno}",
                            }
                        )
        elif isinstance(node, ast.ClassDef):
            bases = [ast.unparse(b) for b in node.bases]
            if any(b in {"Base", "BaseModel"} for b in bases):
                models.append(
                    {
                        "name": node.name,
                        "bases": bases,
                        "evidence": f"{rel}:{node.lineno}",
                    }
                )
    return routes, models


def analyze_repository(
    repo_path: Path,
    *,
    name: str,
    source_url: str = "",
    commit_sha: str = "HEAD",
) -> dict[str, Any]:
    """Statically analyze a repository directory and return evidence-linked Software DNA v2."""
    if not repo_path.is_dir():
        raise ValueError(f"Repository path does not exist: {repo_path}")

    languages: set[str] = set()
    manifests: list[str] = []
    dependencies: list[str] = []
    dockerfiles: list[str] = []
    test_files: list[str] = []
    test_frameworks: set[str] = set()
    api_files: list[str] = []
    ast_routes: list[dict[str, Any]] = []
    ast_models: list[dict[str, Any]] = []
    license_file: str | None = None
    license_spdx = "unknown"
    file_count = 0
    truncated = False

    for path in sorted(repo_path.rglob("*")):
        rel_parts = path.relative_to(repo_path).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if not path.is_file():
            continue
        if path.name in SECRET_FILENAMES or path.suffix in {".pem", ".key"}:
            continue

        file_count += 1
        if file_count > MAX_FILES:
            truncated = True
            break

        rel = "/".join(rel_parts)
        lang = LANG_MAP.get(path.suffix.lower())
        if lang:
            languages.add(lang)
        if path.name in {"pyproject.toml", "package.json", "requirements.txt", "go.mod"}:
            manifests.append(rel)
            dependencies.extend(_parse_dependencies(path))
        if "dockerfile" in path.name.lower() or path.name == "docker-compose.yml":
            dockerfiles.append(rel)
        if path.name.lower().startswith("license"):
            license_file = rel
            license_spdx = _detect_spdx_license(path)
        if (
            "tests" in rel_parts
            or "__tests__" in rel_parts
            or path.name.startswith("test_")
            or ".test." in path.name
            or ".spec." in path.name
        ):
            test_files.append(rel)
            if path.suffix == ".py":
                test_frameworks.add("pytest")
            elif ".spec." in path.name:
                test_frameworks.add("playwright")
            elif ".test." in path.name:
                test_frameworks.add("vitest/jest")
        if path.name.startswith("playwright.config."):
            test_frameworks.add("playwright")
        elif path.name.startswith("vitest.config."):
            test_frameworks.add("vitest")
        elif path.name.startswith("jest.config."):
            test_frameworks.add("jest")
        if path.name.endswith("_routes.py") or path.name == "main.py":
            api_files.append(rel)
        if path.suffix == ".py" and "tests" not in rel_parts:
            r, m = _extract_python_ast(path, rel)
            ast_routes.extend(r)
            ast_models.extend(m)
        elif (
            path.suffix.lower() in {".js", ".jsx", ".ts", ".tsx"}
            and ".test." not in path.name
            and ".spec." not in path.name
        ):
            r, m = _extract_js_ts(path, rel)
            ast_routes.extend(r)
            ast_models.extend(m)

    limitations: list[str] = []
    if not license_file:
        limitations.append("No LICENSE file detected; reuse requires manual license review.")
    if not test_files:
        limitations.append("No automated test files detected.")
    if truncated:
        limitations.append(f"Static inventory truncated at {MAX_FILES} files.")

    return {
        "schema_version": "2.0",
        "analyzer_version": ANALYZER_VERSION,
        "identity": {
            "name": name,
            "source_url": source_url,
            "commit_sha": commit_sha,
            "license": license_spdx,
            "license_evidence": license_file,
            "confidence": "observed",
        },
        "technology": {
            "languages": sorted(languages),
            "manifests": manifests,
            "dependencies": sorted(set(dependencies))[:100],
            "confidence": "observed",
        },
        "structure": {
            "files_scanned": min(file_count, MAX_FILES),
            "truncated": truncated,
            "confidence": "observed",
        },
        "interfaces": {
            "api_files": api_files[:50],
            "routes": ast_routes[:100],
            "confidence": "observed" if ast_routes else "inferred",
        },
        "data": {
            "models": ast_models[:100],
            "confidence": "observed" if ast_models else "inferred",
        },
        "quality": {
            "test_file_count": len(test_files),
            "sample_tests": test_files[:20],
            "test_frameworks": sorted(test_frameworks),
            "confidence": "observed",
        },
        "deployment": {
            "container_files": dockerfiles[:20],
            "confidence": "observed",
        },
        "limitations": limitations,
    }
