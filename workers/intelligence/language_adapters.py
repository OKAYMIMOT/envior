"""Phase 1 PR G: Extensible Language Adapter Framework for Software DNA."""

from __future__ import annotations

import ast
import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class FileAnalysisResult:
    """Structured per-file analysis output with explicit parser version and coverage."""

    path: str
    language: str
    parser_version: str
    coverage_status: str  # full | partial | unsupported | parse_error
    imports: tuple[str, ...] = field(default_factory=tuple)
    symbols: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    routes: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    models: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    unsupported_syntax: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LanguageAdapter(ABC):
    """Common interface for pluggable language parsers/analyzers."""

    language: str
    extensions: frozenset[str]
    parser_version: str

    @abstractmethod
    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        """Analyze a single source file and return evidence-linked results."""


class PythonAstAdapter(LanguageAdapter):
    """AST-based Python analyzer using stdlib ast."""

    language = "Python"
    extensions = frozenset({".py"})
    parser_version = "python-ast-2.0"

    _HTTP_DECORATORS = frozenset({"get", "post", "put", "patch", "delete", "options", "head"})

    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        source = path.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(source, filename=rel_path)
        except SyntaxError as exc:
            return FileAnalysisResult(
                path=rel_path,
                language=self.language,
                parser_version=self.parser_version,
                coverage_status="parse_error",
                unsupported_syntax=(f"SyntaxError at line {exc.lineno}: {exc.msg}",),
            )

        imports: list[str] = []
        symbols: list[dict[str, Any]] = []
        routes: list[dict[str, Any]] = []
        models: list[dict[str, Any]] = []

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
            elif isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                symbols.append(
                    {"kind": "class", "name": node.name, "evidence": f"{rel_path}:{node.lineno}"}
                )
                if any(b in {"Base", "BaseModel", "SQLModel", "Model"} for b in bases):
                    models.append(
                        {"name": node.name, "bases": bases, "evidence": f"{rel_path}:{node.lineno}"}
                    )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.append(
                    {
                        "kind": "async_function"
                        if isinstance(node, ast.AsyncFunctionDef)
                        else "function",
                        "name": node.name,
                        "evidence": f"{rel_path}:{node.lineno}",
                    }
                )
                for dec in node.decorator_list:
                    if (
                        isinstance(dec, ast.Call)
                        and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr in self._HTTP_DECORATORS
                        and dec.args
                        and isinstance(dec.args[0], ast.Constant)
                        and isinstance(dec.args[0].value, str)
                    ):
                        routes.append(
                            {
                                "method": dec.func.attr.upper(),
                                "path": dec.args[0].value,
                                "handler": node.name,
                                "evidence": f"{rel_path}:{node.lineno}",
                            }
                        )

        return FileAnalysisResult(
            path=rel_path,
            language=self.language,
            parser_version=self.parser_version,
            coverage_status="full",
            imports=tuple(sorted(set(imports))),
            symbols=tuple(symbols),
            routes=tuple(routes),
            models=tuple(models),
        )


class JsTsAdapter(LanguageAdapter):
    """JavaScript/TypeScript structural analyzer with explicit partial-coverage reporting."""

    language = "TypeScript/JavaScript"
    extensions = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})
    parser_version = "jsts-regex-2.0"

    _IMPORT_RE = re.compile(
        r"""(?:import\s+.*?\s+from\s+['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\))"""
    )
    _ROUTE_RE = re.compile(
        r"""\b(?:app|router|fastify)\.(get|post|put|patch|delete)\s*\(\s*['"`]([^'"`]+)['"`]""",
        re.IGNORECASE,
    )
    _MODEL_RE = re.compile(
        r"""^\s*(?:export\s+)?(?:interface|type|class)\s+([A-Z][A-Za-z0-9_]*)\b""",
        re.MULTILINE,
    )
    _FUNC_RE = re.compile(
        r"""^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(""",
        re.MULTILINE,
    )

    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        text = path.read_text(encoding="utf-8", errors="ignore")
        imports = sorted({m.group(1) or m.group(2) for m in self._IMPORT_RE.finditer(text)})
        routes = [
            {
                "method": m.group(1).upper(),
                "path": m.group(2),
                "handler": "js-route",
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._ROUTE_RE.finditer(text)
        ]
        models = [
            {
                "name": m.group(1),
                "bases": ["ts-type"],
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._MODEL_RE.finditer(text)
        ]
        symbols = [
            {
                "kind": "function",
                "name": m.group(1),
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._FUNC_RE.finditer(text)
        ]
        unsupported: list[str] = []
        if "decorator" in text or re.search(r"^\s*@[A-Za-z_]", text, re.MULTILINE):
            unsupported.append("TS/JS decorators are not fully parsed by regex adapter")
        return FileAnalysisResult(
            path=rel_path,
            language="TypeScript" if path.suffix in {".ts", ".tsx"} else "JavaScript",
            parser_version=self.parser_version,
            coverage_status="partial",
            imports=tuple(imports),
            symbols=tuple(symbols),
            routes=tuple(routes),
            models=tuple(models),
            unsupported_syntax=tuple(unsupported),
        )


class SqlAdapter(LanguageAdapter):
    """SQL schema/migration analyzer extracting CREATE TABLE definitions."""

    language = "SQL"
    extensions = frozenset({".sql"})
    parser_version = "sql-ddl-1.0"

    _TABLE_RE = re.compile(
        r"""CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["`]?([A-Za-z_][A-Za-z0-9_.]*)["`]?""",
        re.IGNORECASE,
    )

    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        text = path.read_text(encoding="utf-8", errors="ignore")
        models = [
            {
                "name": m.group(1),
                "bases": ["sql-table"],
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._TABLE_RE.finditer(text)
        ]
        return FileAnalysisResult(
            path=rel_path,
            language=self.language,
            parser_version=self.parser_version,
            coverage_status="partial",
            models=tuple(models),
        )


class GoAdapter(LanguageAdapter):
    """Go structural analyzer extracting imports, structs/interfaces, functions, and routes."""

    language = "Go"
    extensions = frozenset({".go"})
    parser_version = "go-regex-1.0"

    _SINGLE_IMPORT_RE = re.compile(r"""^\s*import\s+"([^"]+)"\s*$""", re.MULTILINE)
    _BLOCK_IMPORT_RE = re.compile(r"""import\s*\((.*?)\)""", re.DOTALL)
    _QUOTED_RE = re.compile(r'"([^"]+)"')
    _FUNC_RE = re.compile(
        r"""^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(""", re.MULTILINE
    )
    _TYPE_RE = re.compile(
        r"""^\s*type\s+([A-Z][A-Za-z0-9_]*)\s+(struct|interface)\b""", re.MULTILINE
    )
    _ROUTE_RE = re.compile(
        r"""\.(GET|POST|PUT|PATCH|DELETE)\s*\(\s*"([^"]+)"\s*,""",
        re.IGNORECASE,
    )

    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        text = path.read_text(encoding="utf-8", errors="ignore")
        imports: set[str] = set(self._SINGLE_IMPORT_RE.findall(text))
        for block in self._BLOCK_IMPORT_RE.findall(text):
            imports.update(self._QUOTED_RE.findall(block))

        symbols = [
            {
                "kind": "function",
                "name": m.group(1),
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._FUNC_RE.finditer(text)
        ]
        models = [
            {
                "name": m.group(1),
                "bases": [f"go-{m.group(2)}"],
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._TYPE_RE.finditer(text)
        ]
        routes = [
            {
                "method": m.group(1).upper(),
                "path": m.group(2),
                "handler": "go-route",
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._ROUTE_RE.finditer(text)
        ]
        return FileAnalysisResult(
            path=rel_path,
            language=self.language,
            parser_version=self.parser_version,
            coverage_status="partial",
            imports=tuple(sorted(imports)),
            symbols=tuple(symbols),
            routes=tuple(routes),
            models=tuple(models),
        )


class RustAdapter(LanguageAdapter):
    """Rust structural analyzer extracting use-imports, structs/enums/traits, and functions."""

    language = "Rust"
    extensions = frozenset({".rs"})
    parser_version = "rust-regex-1.0"

    _USE_RE = re.compile(r"""^\s*(?:pub\s+)?use\s+([^;]+);""", re.MULTILINE)
    _FUNC_RE = re.compile(
        r"""^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*[<(]""",
        re.MULTILINE,
    )
    _TYPE_RE = re.compile(
        r"""^\s*(?:pub\s+)?(struct|enum|trait)\s+([A-Z][A-Za-z0-9_]*)\b""",
        re.MULTILINE,
    )

    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        text = path.read_text(encoding="utf-8", errors="ignore")
        imports = sorted({m.group(1).strip() for m in self._USE_RE.finditer(text)})
        symbols = [
            {
                "kind": "function",
                "name": m.group(1),
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._FUNC_RE.finditer(text)
        ]
        models = [
            {
                "name": m.group(2),
                "bases": [f"rust-{m.group(1)}"],
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._TYPE_RE.finditer(text)
        ]
        return FileAnalysisResult(
            path=rel_path,
            language=self.language,
            parser_version=self.parser_version,
            coverage_status="partial",
            imports=tuple(imports),
            symbols=tuple(symbols),
            models=tuple(models),
        )


class YamlConfigAdapter(LanguageAdapter):
    """YAML configuration detector for Compose, Kubernetes, CI, and OpenAPI manifests."""

    language = "YAML"
    extensions = frozenset({".yml", ".yaml"})
    parser_version = "yaml-detector-1.0"

    _TOP_KEY_RE = re.compile(r"""^([A-Za-z_][A-Za-z0-9_-]*):""", re.MULTILINE)

    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        text = path.read_text(encoding="utf-8", errors="ignore")
        symbols = [
            {
                "kind": "yaml_key",
                "name": m.group(1),
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._TOP_KEY_RE.finditer(text)
        ]
        return FileAnalysisResult(
            path=rel_path,
            language=self.language,
            parser_version=self.parser_version,
            coverage_status="partial",
            symbols=tuple(symbols),
        )


class DockerfileAdapter(LanguageAdapter):
    """Dockerfile analyzer extracting base images and exposed ports/commands."""

    language = "Dockerfile"
    extensions = frozenset({".dockerfile"})
    filenames = frozenset({"dockerfile"})
    parser_version = "dockerfile-1.0"

    _FROM_RE = re.compile(r"""^\s*FROM\s+([^\s]+)""", re.IGNORECASE | re.MULTILINE)
    _EXPOSE_RE = re.compile(r"""^\s*EXPOSE\s+([0-9/a-zA-Z\s]+)""", re.IGNORECASE | re.MULTILINE)

    def parse_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        text = path.read_text(encoding="utf-8", errors="ignore")
        imports = sorted({m.group(1) for m in self._FROM_RE.finditer(text)})
        symbols = [
            {
                "kind": "expose_port",
                "name": m.group(1).strip(),
                "evidence": f"{rel_path}:{text.count(chr(10), 0, m.start()) + 1}",
            }
            for m in self._EXPOSE_RE.finditer(text)
        ]
        return FileAnalysisResult(
            path=rel_path,
            language=self.language,
            parser_version=self.parser_version,
            coverage_status="partial",
            imports=tuple(imports),
            symbols=tuple(symbols),
        )


class LanguageAdapterRegistry:
    """Registry of language adapters with coverage and parser-version tracking."""

    def __init__(self, adapters: list[LanguageAdapter] | None = None) -> None:
        self._by_ext: dict[str, LanguageAdapter] = {}
        self._by_name: dict[str, LanguageAdapter] = {}
        default_adapters = [
            PythonAstAdapter(),
            JsTsAdapter(),
            SqlAdapter(),
            GoAdapter(),
            RustAdapter(),
            YamlConfigAdapter(),
            DockerfileAdapter(),
        ]
        for adapter in adapters or default_adapters:
            self.register(adapter)

    def register(self, adapter: LanguageAdapter) -> None:
        for ext in adapter.extensions:
            self._by_ext[ext.lower()] = adapter
        for name in getattr(adapter, "filenames", ()):
            self._by_name[name.lower()] = adapter

    def get_adapter(self, path: Path) -> LanguageAdapter | None:
        by_name = self._by_name.get(path.name.lower())
        if by_name is not None:
            return by_name
        return self._by_ext.get(path.suffix.lower())

    def analyze_file(self, path: Path, rel_path: str) -> FileAnalysisResult:
        adapter = self.get_adapter(path)
        if adapter is None:
            label = path.suffix or path.name
            return FileAnalysisResult(
                path=rel_path,
                language="Unknown",
                parser_version="none",
                coverage_status="unsupported",
                unsupported_syntax=(f"No language adapter registered for '{label}'",),
            )
        return adapter.parse_file(path, rel_path)
