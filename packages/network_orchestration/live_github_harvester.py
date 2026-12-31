"""Real-time GitHub Feature Harvester & User Command Intent Router for ENVIOR.

Routes natural-language user commands to the right real execution engine
(live GitHub feature harvesting, 7-specialist investigation, L3 app scaffolding,
or local Ollama/Tier-4 code editing) and enforces ENVIOR's clean-license gate.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

UserIntent = Literal["github_harvest", "investigate", "scaffold_app", "code_edit"]

PERMISSIVE_SPDX: frozenset[str] = frozenset(
    {
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MPL-2.0",
        "0BSD",
        "Unlicense",
        "CC0-1.0",
        "BSL-1.0",
    }
)

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "bunch",
        "can",
        "could",
        "do",
        "envior",
        "feature",
        "features",
        "find",
        "for",
        "from",
        "get",
        "github",
        "go",
        "grab",
        "harvest",
        "in",
        "into",
        "is",
        "it",
        "lot",
        "lots",
        "me",
        "more",
        "my",
        "new",
        "of",
        "on",
        "online",
        "open",
        "or",
        "please",
        "pull",
        "repo",
        "repos",
        "repositories",
        "repository",
        "search",
        "some",
        "source",
        "that",
        "the",
        "them",
        "this",
        "to",
        "useful",
        "web",
        "with",
        "you",
    }
)

_DEFAULT_BROAD_QUERIES: tuple[str, ...] = (
    "fastapi stars:>1000 archived:false",
    "react dashboard stars:>1000 archived:false",
    "workflow engine python stars:>500 archived:false",
)


class HarvestedFeature(BaseModel):
    model_config = ConfigDict(frozen=True)

    repo_full_name: str
    html_url: str
    stars: int = 0
    license_spdx: str
    language: str = "unknown"
    description: str = ""
    topics: list[str] = Field(default_factory=list)
    extracted_features: list[str] = Field(default_factory=list)
    capability_name: str
    capability_level: str = "module"
    default_branch: str = "main"
    pushed_at: str = ""


class BlockedRepo(BaseModel):
    model_config = ConfigDict(frozen=True)

    repo_full_name: str
    html_url: str
    license_spdx: str
    reason: str


class GitHubHarvestReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    prompt: str
    queries_executed: list[str] = Field(default_factory=list)
    live_network_used: bool = True
    admitted_features: list[HarvestedFeature] = Field(default_factory=list)
    blocked_repos: list[BlockedRepo] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    summary: str = ""
    harvested_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


GitHubQueryFetcher = Callable[[str, int], list[dict[str, Any]]]


def classify_user_intent(prompt: str) -> UserIntent:
    """Determine what the user is actually asking ENVIOR to do."""
    p = prompt.strip().lower()
    if not p:
        return "code_edit"

    # Explicit GitHub / online feature harvesting commands
    has_online_source = any(
        tok in p
        for tok in (
            "github",
            "online",
            "internet",
            "open source",
            "open-source",
            "oss",
            "harvest",
            "scrape",
        )
    )
    has_acquire_verb = any(
        tok in p
        for tok in (
            "get ",
            "fetch",
            "find",
            "search",
            "grab",
            "pull",
            "discover",
            "harvest",
            "import",
            "ingest",
            "collect",
            "browse",
            "look up",
        )
    )
    has_feature_noun = any(
        tok in p
        for tok in (
            "feature",
            "repo",
            "librar",
            "capabilit",
            "tool",
            "package",
            "plugin",
            "component",
            "module",
            "template",
            "integration",
        )
    )
    if (has_online_source and (has_acquire_verb or has_feature_noun)) or (
        p.startswith(("harvest ", "github ", "search github", "find on github"))
    ):
        return "github_harvest"

    # Explicit 7-specialist deep research / investigation commands
    if p.startswith(("investigate ", "research ", "compare ", "audit market")) or (
        any(tok in p for tok in ("7 specialists", "specialist", "deep research", "arxiv"))
    ):
        return "investigate"

    # Explicit new app / workspace scaffolding commands
    if any(
        phrase in p
        for phrase in (
            "scaffold ",
            "create a new app",
            "build a new app",
            "create new project",
            "build new project",
            "new workspace",
        )
    ):
        return "scaffold_app"

    return "code_edit"


def extract_github_queries(prompt: str) -> list[str]:
    """Turn a user prompt into concrete GitHub Search API queries."""
    cleaned = re.sub(r"[^a-zA-Z0-9\-\s/+]", " ", prompt).lower()
    tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in _STOP_WORDS]
    # Deduplicate preserving order
    unique_tokens: list[str] = []
    for tok in tokens:
        if tok not in unique_tokens:
            unique_tokens.append(tok)

    if not unique_tokens:
        return list(_DEFAULT_BROAD_QUERIES)

    # Focused primary query + secondary topic expansion if multiple keywords exist
    primary = " ".join(unique_tokens[:5])
    queries = [f"{primary} stars:>100 archived:false"]
    if len(unique_tokens) >= 2:
        queries.append(
            f"{unique_tokens[0]} {unique_tokens[-1]} python OR typescript stars:>100 archived:false"
        )
    return queries


def _default_github_search(query: str, per_page: int = 8) -> list[dict[str, Any]]:
    encoded = urllib.parse.quote(query, safe="")
    url = (
        f"https://api.github.com/search/repositories"
        f"?q={encoded}&sort=stars&order=desc&per_page={max(1, min(per_page, 15))}"
    )
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ENVIOR-Harvester/3.0",
    }
    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    items = data.get("items")
    return items if isinstance(items, list) else []


def _slugify_capability(full_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", full_name.lower()).strip("-")
    return f"gh-{slug}"[:72]


def _infer_level(topics: list[str], desc: str, language: str) -> str:
    blob = f"{' '.join(topics)} {desc} {language}".lower()
    if any(k in blob for k in ("ui", "component", "react", "css", "tailwind", "design-system")):
        return "component"
    if any(k in blob for k in ("server", "service", "daemon", "worker", "queue", "api", "gateway")):
        return "service"
    return "module"


def _extract_feature_bullets(item: dict[str, Any]) -> list[str]:
    bullets: list[str] = []
    desc = str(item.get("description") or "").strip()
    if desc:
        bullets.append(desc[:180])
    topics = [str(t) for t in (item.get("topics") or []) if t]
    if topics:
        bullets.append(f"Capabilities/Topics: {', '.join(topics[:8])}")
    lang = str(item.get("language") or "").strip()
    stars = int(item.get("stargazers_count") or 0)
    if lang:
        bullets.append(f"Primary stack: {lang} ({stars:,} GitHub stars)")
    return bullets


def harvest_github_features(
    prompt: str,
    *,
    max_repos: int = 10,
    fetcher: GitHubQueryFetcher | None = None,
    enable_live_network: bool = True,
) -> GitHubHarvestReport:
    """Go online to GitHub, discover real repositories matching the prompt, and filter by clean license."""
    queries = extract_github_queries(prompt)
    admitted: list[HarvestedFeature] = []
    blocked: list[BlockedRepo] = []
    errors: list[str] = []
    seen_repos: set[str] = set()

    if not enable_live_network and fetcher is None:
        return GitHubHarvestReport(
            prompt=prompt,
            queries_executed=queries,
            live_network_used=False,
            errors=["Live network harvesting is disabled (enable_live_network=False)."],
            summary="Live network disabled; no online GitHub queries executed.",
        )

    active_fetcher = fetcher or _default_github_search
    per_query = max(4, min(10, (max_repos // max(1, len(queries))) + 3))

    for query in queries:
        if len(admitted) >= max_repos:
            break
        try:
            items = active_fetcher(query, per_query)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, RuntimeError) as exc:
            errors.append(f"GitHub query '{query}' failed: {exc}")
            continue

        for item in items:
            if len(admitted) >= max_repos:
                break
            if not isinstance(item, dict):
                continue
            full_name = str(item.get("full_name") or "").strip()
            html_url = str(item.get("html_url") or "").strip()
            if not full_name or full_name in seen_repos:
                continue
            seen_repos.add(full_name)

            lic_obj = item.get("license")
            spdx = ""
            if isinstance(lic_obj, dict):
                spdx = str(lic_obj.get("spdx_id") or "").strip()
            elif isinstance(lic_obj, str):
                spdx = lic_obj.strip()

            if spdx not in PERMISSIVE_SPDX:
                blocked.append(
                    BlockedRepo(
                        repo_full_name=full_name,
                        html_url=html_url,
                        license_spdx=spdx or "UNKNOWN",
                        reason=f"Blocked by ENVIOR clean-license gate (license '{spdx or 'UNKNOWN'}' is not in permissive allowlist).",
                    )
                )
                continue

            topics = [str(t) for t in (item.get("topics") or []) if t][:10]
            desc = str(item.get("description") or "").strip()
            lang = str(item.get("language") or "unknown").strip() or "unknown"
            admitted.append(
                HarvestedFeature(
                    repo_full_name=full_name,
                    html_url=html_url,
                    stars=int(item.get("stargazers_count") or 0),
                    license_spdx=spdx,
                    language=lang,
                    description=desc[:300],
                    topics=topics,
                    extracted_features=_extract_feature_bullets(item),
                    capability_name=_slugify_capability(full_name),
                    capability_level=_infer_level(topics, desc, lang),
                    default_branch=str(item.get("default_branch") or "main"),
                    pushed_at=str(item.get("pushed_at") or ""),
                )
            )

    summary = (
        f"Harvested {len(admitted)} permissive GitHub feature repos across {len(queries)} live query(ies) "
        f"(blocked {len(blocked)} non-permissive/copyleft repo(s))."
        if admitted
        else (
            f"No permissive GitHub repos admitted across {len(queries)} query(ies) "
            f"(blocked {len(blocked)}, errors={len(errors)})."
        )
    )
    return GitHubHarvestReport(
        prompt=prompt,
        queries_executed=queries,
        live_network_used=True,
        admitted_features=admitted,
        blocked_repos=blocked,
        errors=errors,
        summary=summary,
    )
