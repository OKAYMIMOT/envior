"""PR-V3-01: Repo-Aware Context Retriever, L3 Catalog Matcher & Rule 001 UI Integrity Verifier.

Shared across Local AI Bridge, Autonomous Runner, and Control Plane so every
planning, coding, and self-healing pass starts with grounded repo files,
Software DNA v2, permissive L3 capabilities (blocking copyleft AGPL/GPL),
relevant Engineering Memory lessons, and the ENVIOR Identity Constitution.
"""

from __future__ import annotations

import json
import re
import sqlite3
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.identity_memory import format_identity_prompt_block
from workers.intelligence.dna_analyzer import SECRET_FILENAMES, SKIP_DIRS, analyze_repository

_COPYLEFT_LICENSES: frozenset[str] = frozenset(
    {"agpl", "agpl-3.0", "gpl", "gpl-2.0", "gpl-3.0", "sspl"}
)
_PERMISSIVE_LICENSES: frozenset[str] = frozenset(
    {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "first-party", "unlicense"}
)
_CODE_SUFFIXES: frozenset[str] = frozenset(
    {".py", ".ts", ".tsx", ".js", ".jsx", ".md", ".toml", ".json", ".yaml", ".yml", ".sql"}
)
_WORD_RE = re.compile(r"[a-zA-Z0-9_]{3,}")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "your",
        "have",
        "will",
        "should",
        "must",
        "add",
        "fix",
        "update",
        "create",
        "make",
        "use",
    }
)


class RetrievedFileSnippet(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    score: int
    excerpt: str


class MatchedCapability(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    source_repo: str
    license: str
    maturity: str
    summary: str


class RepoContextBundle(BaseModel):
    model_config = ConfigDict(frozen=True)

    repo_name: str
    languages: list[str] = Field(default_factory=list)
    route_count: int = 0
    model_count: int = 0
    test_frameworks: list[str] = Field(default_factory=list)
    license_spdx: str = "unknown"
    retrieved_files: list[RetrievedFileSnippet] = Field(default_factory=list)
    matched_capabilities: list[MatchedCapability] = Field(default_factory=list)
    blocked_copyleft_repos: list[str] = Field(default_factory=list)
    memory_lessons: list[str] = Field(default_factory=list)
    prompt_context: str = ""


class Rule001CheckResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    checked_files: list[str] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)


def _extract_keywords(text: str) -> set[str]:
    tokens = {w.lower() for w in _WORD_RE.findall(text)}
    return {t for t in tokens if t not in _STOPWORDS}


def _score_repo_files(
    repo_dir: Path,
    keywords: set[str],
    *,
    max_files: int = 6,
    max_chars_per_file: int = 2200,
) -> list[RetrievedFileSnippet]:
    scored: list[tuple[int, str, str]] = []
    files_checked = 0
    for path in sorted(repo_dir.rglob("*")):
        rel_parts = path.relative_to(repo_dir).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if not path.is_file() or path.suffix.lower() not in _CODE_SUFFIXES:
            continue
        if path.name in SECRET_FILENAMES or path.suffix.lower() in {".pem", ".key", ".db"}:
            continue
        files_checked += 1
        if files_checked > 800:
            break
        try:
            size = path.stat().st_size
            if size == 0 or size > 250_000:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        rel = "/".join(rel_parts)
        rel_lower = rel.lower()
        sample_lower = content[:4000].lower()
        score = 0
        for kw in keywords:
            if kw in rel_lower:
                score += 6
            if kw in sample_lower:
                score += 2
        if rel_lower in {"app/main.py", "app/models.py", "app/store.py", "readme.md", "design.md"}:
            score += 2
        if score > 0:
            excerpt = content[:max_chars_per_file]
            if len(content) > max_chars_per_file:
                excerpt += "\n... [truncated]"
            scored.append((score, rel, excerpt))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [
        RetrievedFileSnippet(path=rel, score=sc, excerpt=exc)
        for sc, rel, exc in scored[: max(1, max_files)]
    ]


def search_l3_catalog_capabilities(
    query: str,
    *,
    catalog_root: Path | None = None,
    limit: int = 8,
) -> tuple[list[MatchedCapability], list[str]]:
    """Search knowledge/ingestion/*/capabilities.json for permissive L3 capabilities."""
    root = catalog_root or (Path(__file__).resolve().parents[2] / "knowledge" / "ingestion")
    if not root.is_dir():
        return [], []

    keywords = _extract_keywords(query)
    matches: list[tuple[int, MatchedCapability]] = []
    blocked_copyleft: set[str] = set()

    for repo_dir in sorted(root.iterdir()):
        if not repo_dir.is_dir():
            continue
        cap_file = repo_dir / "capabilities.json"
        if not cap_file.is_file():
            continue
        try:
            raw = json.loads(cap_file.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue

        items: list[dict[str, Any]]
        if isinstance(raw, list):
            items = [x for x in raw if isinstance(x, dict)]
        elif isinstance(raw, dict):
            nested = raw.get("capabilities", [])
            items = [x for x in nested if isinstance(x, dict)] if isinstance(nested, list) else []
        else:
            continue

        repo_license = "unknown"
        snap_file = repo_dir / "snapshot.json"
        if snap_file.is_file():
            try:
                snap = json.loads(snap_file.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(snap, dict) and snap.get("license"):
                    repo_license = str(snap["license"])
            except Exception:
                pass

        for item in items[:250]:
            lic = str(item.get("license") or repo_license or "unknown").strip()
            lic_low = lic.lower()
            if any(cp in lic_low for cp in _COPYLEFT_LICENSES):
                blocked_copyleft.add(f"{repo_dir.name} ({lic})")
                continue
            if (
                lic_low not in _PERMISSIVE_LICENSES
                and "apache" not in lic_low
                and "mit" not in lic_low
                and "bsd" not in lic_low
                and repo_dir.name not in {"envior-uiux-system", "google-stitch"}
            ):
                continue

            name = str(item.get("name") or item.get("id") or "").strip()
            summary = str(item.get("summary") or item.get("description") or "").strip()
            maturity = str(item.get("maturity") or "L3").strip()
            if not name:
                continue
            blob = f"{repo_dir.name} {name} {summary}".lower()
            score = sum(3 if kw in name.lower() else 1 for kw in keywords if kw in blob)
            if not keywords:
                score = 1
            if score > 0:
                matches.append(
                    (
                        score,
                        MatchedCapability(
                            name=name,
                            source_repo=repo_dir.name,
                            license=lic if lic != "unknown" else "first-party",
                            maturity=maturity,
                            summary=summary[:180],
                        ),
                    )
                )

    matches.sort(key=lambda pair: (-pair[0], pair[1].source_repo, pair[1].name))
    deduped: list[MatchedCapability] = []
    seen: set[str] = set()
    for _, cap in matches:
        key = f"{cap.source_repo}:{cap.name}"
        if key not in seen:
            seen.add(key)
            deduped.append(cap)
        if len(deduped) >= limit:
            break
    return deduped, sorted(blocked_copyleft)


def load_relevant_engineering_memory(
    query: str,
    *,
    db_path: Path | None = None,
    extra_lessons: list[str] | None = None,
    limit: int = 5,
) -> list[str]:
    """Load matching shared engineering memory lessons from local SQLite DB if present."""
    lessons: list[str] = list(extra_lessons or [])
    candidate_db = db_path or (Path(__file__).resolve().parents[2] / "envior_app.db")
    if candidate_db.is_file():
        keywords = _extract_keywords(query)
        try:
            conn = sqlite3.connect(candidate_db)
            try:
                rows = conn.execute(
                    "SELECT title, summary FROM engineering_memory WHERE status = 'ACTIVE' ORDER BY created_at DESC LIMIT 80"
                ).fetchall()
            finally:
                conn.close()
            scored: list[tuple[int, str]] = []
            for title, summary in rows:
                t_str = str(title or "")
                s_str = str(summary or "")
                blob = f"{t_str} {s_str}".lower()
                hits = sum(1 for kw in keywords if kw in blob)
                if hits > 0 or "constitution" in t_str.lower():
                    scored.append(
                        (
                            hits + (2 if "constitution" in t_str.lower() else 0),
                            f"{t_str}: {s_str[:220]}",
                        )
                    )
            scored.sort(key=lambda x: -x[0])
            for _, text in scored[:limit]:
                if text not in lessons:
                    lessons.append(text)
        except Exception:
            pass
    return lessons[:limit]


def gather_repo_intelligence_context(
    repo_dir: Path,
    prompt: str,
    *,
    envior_root: Path | None = None,
    catalog_root: Path | None = None,
    memory_db_path: Path | None = None,
    extra_memory_lessons: list[str] | None = None,
    max_files: int = 6,
    max_chars_per_file: int = 2000,
) -> RepoContextBundle:
    """Build a grounded, token-budgeted context pack for planning, editing, and repair."""
    repo_path = repo_dir.resolve()
    dna = analyze_repository(repo_path, name=repo_path.name)
    keywords = _extract_keywords(prompt)
    retrieved = _score_repo_files(
        repo_path, keywords, max_files=max_files, max_chars_per_file=max_chars_per_file
    )
    caps, blocked = search_l3_catalog_capabilities(prompt, catalog_root=catalog_root, limit=6)
    lessons = load_relevant_engineering_memory(
        prompt, db_path=memory_db_path, extra_lessons=extra_memory_lessons, limit=5
    )

    identity_block = format_identity_prompt_block(envior_root)
    languages = list(dna["technology"].get("languages", []))
    routes = list(dna["interfaces"].get("routes", []))
    models = list(dna["data"].get("models", []))
    test_fws = list(dna["quality"].get("test_frameworks", []))
    lic = str(dna["identity"].get("license", "unknown"))

    sections: list[str] = [
        identity_block,
        (
            f"\nTARGET REPO SOFTWARE DNA ({repo_path.name}):\n"
            f"- Languages: {', '.join(languages) or 'unknown'} | License: {lic}\n"
            f"- Routes detected: {len(routes)} | Models detected: {len(models)} | "
            f"Test frameworks: {', '.join(test_fws) or 'none'}"
        ),
    ]
    if caps:
        cap_lines = "\n".join(
            f"  * [{c.maturity}] {c.source_repo}/{c.name} ({c.license}): {c.summary}" for c in caps
        )
        sections.append(f"\nMATCHING PERMISSIVE L3 CAPABILITIES (REUSE FIRST):\n{cap_lines}")
    if blocked:
        sections.append(f"\nBLOCKED COPYLEFT REPOS (DO NOT COPY SOURCE): {', '.join(blocked[:8])}")
    if lessons:
        mem_lines = "\n".join(f"  * {lesson}" for lesson in lessons)
        sections.append(f"\nRELEVANT ENGINEERING MEMORY LESSONS:\n{mem_lines}")
    if retrieved:
        file_blocks = "\n\n".join(
            f"--- FILE: {f.path} (relevance={f.score}) ---\n{f.excerpt}" for f in retrieved
        )
        sections.append(f"\nRELEVANT EXISTING REPOSITORY FILES:\n{file_blocks}")

    return RepoContextBundle(
        repo_name=repo_path.name,
        languages=languages,
        route_count=len(routes),
        model_count=len(models),
        test_frameworks=test_fws,
        license_spdx=lic,
        retrieved_files=retrieved,
        matched_capabilities=caps,
        blocked_copyleft_repos=blocked,
        memory_lessons=lessons,
        prompt_context="\n".join(sections),
    )


class _Rule001HTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.buttons: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self.scripts: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag.lower() == "button":
            self.buttons.append(attr_map)
        elif tag.lower() == "a":
            self.links.append(attr_map)
        elif tag.lower() == "script":
            self._in_script = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.scripts.append(data)


def verify_rule001_html_files(repo_dir: Path, changed_files: list[str]) -> Rule001CheckResult:
    """Enforce Rule 001 (UI Button & Link Integrity) on created/edited HTML or ui.py files."""
    checked: list[str] = []
    violations: list[str] = []
    route_paths: set[str] = set()

    # Collect backend routes from app/*.py if present
    app_dir = repo_dir / "app"
    if app_dir.is_dir():
        for py in app_dir.glob("*.py"):
            txt = py.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(
                r"""@(?:app|router)\.(?:get|post|put|patch|delete)\(\s*["']([^"']+)["']""", txt
            ):
                route_paths.add(m.group(1))

    repo_root = repo_dir.resolve()
    for rel in changed_files:
        norm = rel.replace("\\", "/")
        if not (norm.endswith(".html") or norm.endswith("ui.py")):
            continue
        full_path = (repo_root / norm).resolve()
        if repo_root not in full_path.parents and full_path != repo_root:
            violations.append(f"{norm}: path traversal outside repository root blocked")
            continue
        if not full_path.is_file():
            continue
        raw = full_path.read_text(encoding="utf-8", errors="ignore")
        html_blob = raw
        if norm.endswith("ui.py"):
            blocks = re.findall(r'"""(.*?)"""|\'\'\'(.*?)\'\'\'', raw, flags=re.S)
            html_candidates = [
                (b1 or b2)
                for b1, b2 in blocks
                if any(
                    tok in (b1 or b2).lower()
                    for tok in ("<!doctype", "<html", "<button", "<a ", "<form", "fetch(")
                )
            ]
            if not html_candidates:
                continue
            html_blob = "\n".join(html_candidates)
        checked.append(norm)

        parser = _Rule001HTMLParser()
        parser.feed(html_blob)
        script_text = "\n".join(parser.scripts)

        for idx, btn in enumerate(parser.buttons):
            has_onclick = bool(btn.get("onclick", "").strip())
            is_submit = btn.get("type", "").strip().lower() == "submit"
            btn_id = btn.get("id", "").strip()
            wired_in_js = bool(btn_id and btn_id in script_text)
            if not (has_onclick or is_submit or wired_in_js):
                violations.append(
                    f"{norm}: button #{idx + 1} has no onclick, type='submit', or JS listener"
                )

        for idx, link in enumerate(parser.links):
            href = link.get("href", "").strip()
            if not href or href == "#":
                violations.append(f"{norm}: <a> #{idx + 1} has empty or '#' href")

        if route_paths:
            for fm in re.finditer(r"""fetch\(\s*["'`](/api/[^"'`?]+)["'`]""", script_text):
                called = fm.group(1)
                called_norm = re.sub(r"\$\{[^}]+\}", "sample", called)
                matched = False
                for rp in route_paths:
                    pat = "^" + re.sub(r"\{[^}]+\}", "[^/]+", rp) + "$"
                    if re.match(pat, called_norm):
                        matched = True
                        break
                if not matched:
                    violations.append(f"{norm}: fetch('{called}') does not match any backend route")

    return Rule001CheckResult(
        passed=len(violations) == 0, checked_files=checked, violations=violations
    )
