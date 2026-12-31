"""P2-02 — Hybrid retrieval and ranking for engineering assets.

Retrieves engineering assets based on requirements and constraints, not similarity alone:
1. Exact lexical and symbol search (BM25 + exact symbol match).
2. Semantic/vector retrieval (deterministic char/word n-gram embeddings or pluggable embedder).
3. Metadata & constraint filtering (language, framework, license, maturity, verification, staleness).
4. Graph neighborhood expansion (1-hop dependency/compatibility/relation expansion).
5. Multi-stage reranking (RRF fusion + constraint/maturity/verification adjustments).
6. Duplicate and near-duplicate suppression.
7. Structured query explanation and source citations.
8. Benchmark evaluation (precision@k, recall@k, MRR, nDCG@k, constraint_violation_rate)
   and comparison against the baseline ``search_capabilities`` retriever.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from workers.intelligence.capability_search import search_capabilities

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_MATURITY_ORDER: dict[str, int] = {
    "L0": 0,
    "L1": 1,
    "L2": 2,
    "L3": 3,
    "L4": 4,
    "L5": 5,
}
_PERMISSIVE_LICENSES = {
    "mit",
    "apache-2.0",
    "bsd-2-clause",
    "bsd-3-clause",
    "isc",
    "mpl-2.0",
    "unlicense",
}


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if len(t) >= 2]


def _normalize_symbol(symbol: str) -> str:
    return re.sub(r"[^a-z0-9_.:/-]+", "", symbol.strip().lower())


def _hash_embed(text: str, dim: int = 128) -> list[float]:
    """Deterministic local dense vector using word and character trigram hashing."""
    vec = [0.0] * dim
    tokens = _tokenize(text)
    if not tokens:
        return vec
    features: list[str] = list(tokens)
    for tok in tokens:
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                features.append(f"c3:{tok[i : i + 3]}")
    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "big")
        idx = val % dim
        sign = 1.0 if ((val >> 8) & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [v / norm for v in vec]
    return vec


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


@dataclass(frozen=True)
class RetrievalConstraints:
    """Explicit engineering constraints for asset retrieval."""

    language: str | None = None
    framework: str | None = None
    capability_type: str | None = None
    allowed_licenses: tuple[str, ...] = ()
    disallowed_licenses: tuple[str, ...] = ("gpl-3.0", "agpl-3.0", "proprietary", "unknown", "")
    min_maturity: str | None = None
    require_verified: bool = False
    max_staleness_days: int | None = 180
    required_dependencies: tuple[str, ...] = ()
    strict_filter: bool = True


@dataclass(frozen=True)
class SourceCitation:
    """Immutable provenance citation for a retrieved asset."""

    asset_id: str
    source_paths: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()
    commit_sha: str | None = None
    repo_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RetrievalExplanation:
    """Structured explanation of why an asset was selected and ranked."""

    summary: str
    lexical_score: float
    symbol_score: float
    semantic_score: float
    graph_boost: float
    rrf_score: float
    final_score: float
    matched_terms: tuple[str, ...] = ()
    matched_symbols: tuple[str, ...] = ()
    expanded_from: tuple[str, ...] = ()
    downgrades: tuple[str, ...] = ()
    constraint_notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RankedAsset:
    """A ranked engineering asset with explanation and source citations."""

    asset_id: str
    name: str
    score: float
    downgraded: bool
    downgrade_reasons: tuple[str, ...]
    explanation: RetrievalExplanation
    citations: SourceCitation
    asset: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "name": self.name,
            "score": self.score,
            "downgraded": self.downgraded,
            "downgrade_reasons": list(self.downgrade_reasons),
            "explanation": self.explanation.to_dict(),
            "citations": self.citations.to_dict(),
            "asset": self.asset,
        }


@dataclass(frozen=True)
class RetrievalResponse:
    """Full response from hybrid retrieval including filtered and suppressed records."""

    query: str
    results: tuple[RankedAsset, ...]
    filtered_out: tuple[dict[str, Any], ...]
    suppressed_duplicates: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "results": [r.to_dict() for r in self.results],
            "filtered_out": list(self.filtered_out),
            "suppressed_duplicates": list(self.suppressed_duplicates),
        }


class HybridRetriever:
    """Multi-stage hybrid retriever and ranker for ENVIOR engineering assets."""

    def __init__(
        self,
        assets: Iterable[dict[str, Any]],
        *,
        embedder: Callable[[str], list[float]] | None = None,
        near_duplicate_threshold: float = 0.88,
    ) -> None:
        self._assets: list[dict[str, Any]] = [dict(a) for a in assets]
        self._embedder = embedder or _hash_embed
        self._near_duplicate_threshold = near_duplicate_threshold

        self._by_id: dict[str, dict[str, Any]] = {}
        self._doc_tokens: dict[str, list[str]] = {}
        self._doc_tf: dict[str, Counter[str]] = {}
        self._doc_vectors: dict[str, list[float]] = {}
        self._doc_symbols: dict[str, set[str]] = {}
        self._graph_neighbors: dict[str, set[str]] = {}

        self._df: Counter[str] = Counter()
        self._avg_dl: float = 1.0
        self._build_index()

    @staticmethod
    def _asset_id(asset: dict[str, Any], idx: int) -> str:
        return str(asset.get("id") or asset.get("asset_id") or asset.get("name") or f"asset-{idx}")

    @staticmethod
    def _asset_text(asset: dict[str, Any]) -> str:
        parts = [
            str(asset.get("name", "")),
            str(asset.get("summary", "")),
            str(asset.get("description", "")),
            " ".join(str(x) for x in asset.get("languages", [])),
            " ".join(str(x) for x in asset.get("frameworks", [])),
            " ".join(str(x) for x in asset.get("interfaces", [])),
            " ".join(str(x) for x in asset.get("symbols", [])),
            " ".join(str(x) for x in asset.get("workflows", [])),
            " ".join(str(x) for x in asset.get("tags", [])),
            " ".join(str(x) for x in asset.get("dependency_closure", [])),
        ]
        return " ".join(p for p in parts if p)

    def _build_index(self) -> None:
        total_len = 0
        for idx, asset in enumerate(self._assets):
            aid = self._asset_id(asset, idx)
            self._by_id[aid] = asset
            text = self._asset_text(asset)
            tokens = _tokenize(text)
            self._doc_tokens[aid] = tokens
            tf = Counter(tokens)
            self._doc_tf[aid] = tf
            for tok in tf:
                self._df[tok] += 1
            total_len += len(tokens)
            self._doc_vectors[aid] = self._embedder(text)

            symbols = {
                _normalize_symbol(str(s))
                for s in (
                    list(asset.get("symbols", []))
                    + list(asset.get("interfaces", []))
                    + [asset.get("name", "")]
                )
                if str(s).strip()
            }
            self._doc_symbols[aid] = symbols
            self._graph_neighbors.setdefault(aid, set())

        self._avg_dl = (total_len / len(self._assets)) if self._assets else 1.0

        # Build bidirectional 1-hop graph neighborhood from explicit edges & dependency closure.
        known_ids = set(self._by_id.keys())
        for aid, asset in self._by_id.items():
            raw_neighbors = (
                list(asset.get("depends_on", []))
                + list(asset.get("compatible_with", []))
                + list(asset.get("related_to", []))
                + list(asset.get("dependency_closure", []))
            )
            for nb in raw_neighbors:
                nb_id = str(nb)
                if nb_id in known_ids and nb_id != aid:
                    self._graph_neighbors[aid].add(nb_id)
                    self._graph_neighbors[nb_id].add(aid)

    def _bm25_score(self, aid: str, q_tokens: list[str], k1: float = 1.5, b: float = 0.75) -> float:
        if not q_tokens or not self._assets:
            return 0.0
        tf = self._doc_tf[aid]
        dl = len(self._doc_tokens[aid]) or 1
        n_docs = len(self._assets)
        score = 0.0
        for tok in q_tokens:
            freq = tf.get(tok, 0)
            if freq == 0:
                continue
            df = self._df.get(tok, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / self._avg_dl))
            score += idf * (freq * (k1 + 1.0) / denom)
        return score

    def _symbol_score(
        self,
        aid: str,
        query: str,
        target_symbols: Iterable[str],
    ) -> tuple[float, list[str]]:
        doc_syms = self._doc_symbols[aid]
        matched: list[str] = []
        score = 0.0

        requested = [_normalize_symbol(s) for s in target_symbols if _normalize_symbol(s)]
        # Also extract identifier-like tokens from query (e.g., snake_case or hyphenated names)
        for raw in re.findall(r"[A-Za-z0-9_.:/-]{3,}", query):
            norm = _normalize_symbol(raw)
            if norm and norm in doc_syms and norm not in requested:
                requested.append(norm)

        for sym in requested:
            if sym in doc_syms:
                matched.append(sym)
                score += 2.0
            elif any(sym in ds for ds in doc_syms):
                matched.append(sym)
                score += 0.75
        return score, sorted(set(matched))

    def _evaluate_constraints(
        self,
        asset: dict[str, Any],
        constraints: RetrievalConstraints,
    ) -> tuple[list[str], list[str], float]:
        """Return (hard_violations, downgrade_reasons, penalty)."""
        hard_violations: list[str] = []
        downgrades: list[str] = []
        penalty = 0.0

        langs = {str(x).lower() for x in asset.get("languages", [])}
        frameworks = {str(x).lower() for x in asset.get("frameworks", [])}
        level = str(asset.get("level", asset.get("capability_type", ""))).lower()
        deps = {str(x).lower() for x in asset.get("dependency_closure", [])}
        cap_license = str(asset.get("license", "unknown")).strip().lower()
        maturity = str(asset.get("maturity", "L0")).upper()
        verified = bool(asset.get("verified", maturity in {"L3", "L4", "L5"}))
        age_days = asset.get("age_days")
        is_stale = bool(asset.get("stale", False)) or (
            constraints.max_staleness_days is not None
            and isinstance(age_days, (int, float))
            and age_days > constraints.max_staleness_days
        )

        if constraints.language and constraints.language.lower() not in langs:
            hard_violations.append(f"incompatible language: requires '{constraints.language}'")
        if constraints.framework and constraints.framework.lower() not in frameworks:
            hard_violations.append(f"incompatible framework: requires '{constraints.framework}'")
        if constraints.capability_type and constraints.capability_type.lower() != level:
            hard_violations.append(
                f"incompatible capability_type: requires '{constraints.capability_type}'"
            )
        for req_dep in constraints.required_dependencies:
            if req_dep.lower() not in deps:
                hard_violations.append(f"missing required dependency '{req_dep}'")

        allowed = {x.lower() for x in constraints.allowed_licenses}
        disallowed = {x.lower() for x in constraints.disallowed_licenses}
        if allowed and cap_license not in allowed:
            hard_violations.append(f"unlicensed or disallowed license '{cap_license or 'none'}'")
        elif cap_license in disallowed or not cap_license:
            hard_violations.append(f"unlicensed or restricted license '{cap_license or 'none'}'")

        if constraints.min_maturity:
            req_rank = _MATURITY_ORDER.get(constraints.min_maturity.upper(), 0)
            cur_rank = _MATURITY_ORDER.get(maturity, 0)
            if cur_rank < req_rank:
                msg = f"maturity {maturity} below required {constraints.min_maturity.upper()}"
                if constraints.strict_filter:
                    hard_violations.append(msg)
                else:
                    downgrades.append(msg)
                    penalty += 0.35

        if not verified:
            msg = "unverified capability (lacks L3+ verification evidence)"
            if constraints.require_verified and constraints.strict_filter:
                hard_violations.append(msg)
            else:
                downgrades.append(msg)
                penalty += 0.25

        if is_stale:
            msg = (
                f"stale asset (age_days={age_days})"
                if age_days is not None
                else "stale asset flagged"
            )
            if constraints.strict_filter and constraints.max_staleness_days is not None:
                hard_violations.append(msg)
            else:
                downgrades.append(msg)
                penalty += 0.25

        if not constraints.strict_filter and hard_violations:
            downgrades.extend(hard_violations)
            penalty += 0.45 * len(hard_violations)
            hard_violations = []

        return hard_violations, downgrades, penalty

    def _is_near_duplicate(self, aid_a: str, aid_b: str) -> tuple[bool, float]:
        asset_a = self._by_id[aid_a]
        asset_b = self._by_id[aid_b]

        # Exact canonical key match (same canonical_name or same commit + source_paths)
        canon_a = str(asset_a.get("canonical_name") or "").strip().lower()
        canon_b = str(asset_b.get("canonical_name") or "").strip().lower()
        if canon_a and canon_a == canon_b:
            return True, 1.0

        sim = _cosine_similarity(self._doc_vectors[aid_a], self._doc_vectors[aid_b])
        toks_a = set(self._doc_tokens[aid_a])
        toks_b = set(self._doc_tokens[aid_b])
        jaccard = (len(toks_a & toks_b) / len(toks_a | toks_b)) if (toks_a | toks_b) else 0.0
        combined = max(sim, jaccard)
        return combined >= self._near_duplicate_threshold, round(combined, 4)

    def retrieve(
        self,
        query: str,
        *,
        symbols: Iterable[str] = (),
        constraints: RetrievalConstraints | None = None,
        top_k: int = 10,
        expand_graph: bool = True,
        suppress_duplicates: bool = True,
        reranker: Callable[[str, list[dict[str, Any]]], dict[str, float]] | None = None,
    ) -> RetrievalResponse:
        """Execute multi-stage hybrid retrieval and ranking."""
        active_constraints = constraints or RetrievalConstraints()
        q_tokens = _tokenize(query)
        q_vec = self._embedder(query)
        target_symbols = list(symbols)

        filtered_out: list[dict[str, Any]] = []
        eligible: dict[str, tuple[list[str], float]] = {}

        # Stage 1: Metadata & constraint evaluation
        for aid, asset in self._by_id.items():
            hard_violations, downgrades, penalty = self._evaluate_constraints(
                asset, active_constraints
            )
            if hard_violations:
                filtered_out.append(
                    {
                        "asset_id": aid,
                        "name": str(asset.get("name", aid)),
                        "reasons": hard_violations,
                    }
                )
                continue
            eligible[aid] = (downgrades, penalty)

        # Stage 2: Lexical, symbol, and semantic scoring
        lex_scores: dict[str, float] = {}
        sym_scores: dict[str, float] = {}
        sym_matches: dict[str, list[str]] = {}
        sem_scores: dict[str, float] = {}
        term_matches: dict[str, list[str]] = {}

        for aid in eligible:
            lex_scores[aid] = self._bm25_score(aid, q_tokens)
            s_score, s_matched = self._symbol_score(aid, query, target_symbols)
            sym_scores[aid] = s_score
            sym_matches[aid] = s_matched
            sem_scores[aid] = _cosine_similarity(q_vec, self._doc_vectors[aid])
            doc_vocab = set(self._doc_tokens[aid])
            term_matches[aid] = sorted({t for t in q_tokens if t in doc_vocab})

        # Stage 3: Reciprocal Rank Fusion (RRF) across lexical, symbol, and semantic stages
        def _ranks(score_map: dict[str, float]) -> dict[str, int]:
            ordered = sorted(
                (aid for aid, sc in score_map.items() if sc > 0.0),
                key=lambda x: (-score_map[x], x),
            )
            return {aid: idx + 1 for idx, aid in enumerate(ordered)}

        r_lex = _ranks(lex_scores)
        r_sym = _ranks(sym_scores)
        r_sem = _ranks(sem_scores)

        rrf_k = 60.0
        rrf_scores: dict[str, float] = {}
        for aid in eligible:
            rrf = 0.0
            if aid in r_lex:
                rrf += 1.0 / (rrf_k + r_lex[aid])
            if aid in r_sym:
                rrf += 1.25 / (rrf_k + r_sym[aid])
            if aid in r_sem:
                rrf += 0.85 / (rrf_k + r_sem[aid])
            rrf_scores[aid] = rrf

        # Stage 4: Graph neighborhood expansion from top seed candidates
        graph_boost: dict[str, float] = {aid: 0.0 for aid in eligible}
        expanded_from: dict[str, list[str]] = {aid: [] for aid in eligible}
        if expand_graph and eligible:
            seeds = sorted(eligible.keys(), key=lambda x: (-rrf_scores[x], x))[:3]
            for seed in seeds:
                if rrf_scores[seed] <= 0.0:
                    continue
                for nb in sorted(self._graph_neighbors.get(seed, set())):
                    if nb in eligible and nb != seed:
                        boost = round(rrf_scores[seed] * 0.35, 6)
                        if boost > 0.0:
                            graph_boost[nb] += boost
                            expanded_from[nb].append(seed)

        # Stage 5: Multi-stage reranking (weighted fusion + maturity/verification bonus - penalties)
        custom_scores: dict[str, float] = {}
        if reranker is not None and eligible:
            custom_scores = reranker(query, [self._by_id[aid] for aid in eligible])

        scored_candidates: list[tuple[float, str, RetrievalExplanation]] = []
        for aid, (downgrades, penalty) in eligible.items():
            asset = self._by_id[aid]
            maturity = str(asset.get("maturity", "L0")).upper()
            maturity_bonus = _MATURITY_ORDER.get(maturity, 0) * 0.02
            verified_bonus = (
                0.05 if bool(asset.get("verified", maturity in {"L3", "L4", "L5"})) else 0.0
            )
            custom_bonus = float(
                custom_scores.get(aid, custom_scores.get(str(asset.get("name", "")), 0.0))
            )

            raw_score = (
                rrf_scores[aid] * 10.0
                + lex_scores[aid] * 0.25
                + sym_scores[aid] * 0.40
                + sem_scores[aid] * 0.60
                + graph_boost[aid] * 10.0
                + maturity_bonus
                + verified_bonus
                + custom_bonus
            )
            # Only keep candidates with some signal unless query is empty
            if query.strip() and raw_score <= (maturity_bonus + verified_bonus):
                continue

            final_score = round(max(0.0, raw_score - penalty), 4)
            reasons: list[str] = []
            if sym_matches[aid]:
                reasons.append(f"exact symbol match ({', '.join(sym_matches[aid])})")
            if term_matches[aid]:
                reasons.append(f"lexical terms ({', '.join(term_matches[aid][:6])})")
            if sem_scores[aid] > 0.05:
                reasons.append(f"semantic similarity ({sem_scores[aid]:.2f})")
            if expanded_from[aid]:
                reasons.append(f"graph neighbor of {', '.join(expanded_from[aid])}")
            if downgrades:
                reasons.append(f"downgraded: {'; '.join(downgrades)}")

            explanation = RetrievalExplanation(
                summary="; ".join(reasons) if reasons else "matched metadata constraints",
                lexical_score=round(lex_scores[aid], 4),
                symbol_score=round(sym_scores[aid], 4),
                semantic_score=round(sem_scores[aid], 4),
                graph_boost=round(graph_boost[aid], 4),
                rrf_score=round(rrf_scores[aid], 4),
                final_score=final_score,
                matched_terms=tuple(term_matches[aid]),
                matched_symbols=tuple(sym_matches[aid]),
                expanded_from=tuple(sorted(set(expanded_from[aid]))),
                downgrades=tuple(downgrades),
                constraint_notes=(
                    f"maturity={maturity}",
                    f"license={asset.get('license', 'unknown')}",
                    f"verified={bool(asset.get('verified', maturity in {'L3', 'L4', 'L5'}))}",
                ),
            )
            scored_candidates.append((final_score, aid, explanation))

        scored_candidates.sort(key=lambda item: (-item[0], item[1]))

        # Stage 6: Duplicate and near-duplicate suppression
        kept: list[RankedAsset] = []
        suppressed: list[dict[str, Any]] = []
        kept_ids: list[str] = []

        for final_score, aid, explanation in scored_candidates:
            if suppress_duplicates:
                dup_of: str | None = None
                dup_sim = 0.0
                for existing_id in kept_ids:
                    is_dup, sim = self._is_near_duplicate(aid, existing_id)
                    if is_dup:
                        dup_of = existing_id
                        dup_sim = sim
                        break
                if dup_of is not None:
                    suppressed.append(
                        {
                            "asset_id": aid,
                            "suppressed_by": dup_of,
                            "similarity": dup_sim,
                        }
                    )
                    continue

            asset = self._by_id[aid]
            provenance = (
                asset.get("provenance", {}) if isinstance(asset.get("provenance"), dict) else {}
            )
            citations = SourceCitation(
                asset_id=aid,
                source_paths=tuple(str(p) for p in asset.get("source_paths", [])),
                symbols=tuple(str(s) for s in asset.get("symbols", [])),
                commit_sha=provenance.get("commit_sha") or asset.get("commit_sha"),
                repo_url=provenance.get("repo_url") or asset.get("repo_url"),
            )
            downgrades = explanation.downgrades
            kept.append(
                RankedAsset(
                    asset_id=aid,
                    name=str(asset.get("name", aid)),
                    score=final_score,
                    downgraded=bool(downgrades),
                    downgrade_reasons=downgrades,
                    explanation=explanation,
                    citations=citations,
                    asset=asset,
                )
            )
            kept_ids.append(aid)
            if len(kept) >= top_k:
                break

        return RetrievalResponse(
            query=query,
            results=tuple(kept),
            filtered_out=tuple(filtered_out),
            suppressed_duplicates=tuple(suppressed),
        )


# ---------------------------------------------------------------------------
# Benchmark & Evaluation (precision@k, recall@k, MRR, nDCG@k, constraint_violation_rate)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BenchmarkTask:
    """Human-labelled ENVIOR retrieval benchmark task."""

    task_id: str
    query: str
    relevant_ids: tuple[str, ...]
    constraints: RetrievalConstraints = field(default_factory=RetrievalConstraints)
    symbols: tuple[str, ...] = ()


def _dcg(relevances: list[int]) -> float:
    return sum(rel / math.log2(idx + 2) for idx, rel in enumerate(relevances))


def evaluate_retrieval_metrics(
    ranked_ids: list[str],
    relevant_ids: set[str],
    violating_ids: set[str],
    k: int = 5,
) -> dict[str, float]:
    """Compute precision@k, recall@k, MRR, nDCG@k, and constraint_violation_rate."""
    top = ranked_ids[:k]
    if not top:
        return {
            "precision_at_k": 0.0,
            "recall_at_k": 0.0,
            "mrr": 0.0,
            "ndcg_at_k": 0.0,
            "constraint_violation_rate": 0.0,
        }

    hits = [1 if aid in relevant_ids else 0 for aid in top]
    precision = sum(hits) / len(top)
    recall = (sum(hits) / len(relevant_ids)) if relevant_ids else 0.0

    mrr = 0.0
    for idx, aid in enumerate(top):
        if aid in relevant_ids:
            mrr = 1.0 / (idx + 1)
            break

    dcg = _dcg(hits)
    ideal_hits = [1] * min(len(relevant_ids), k)
    idcg = _dcg(ideal_hits) if ideal_hits else 0.0
    ndcg = (dcg / idcg) if idcg > 0.0 else 0.0

    violations = sum(1 for aid in top if aid in violating_ids)
    violation_rate = violations / len(top)

    return {
        "precision_at_k": round(precision, 4),
        "recall_at_k": round(recall, 4),
        "mrr": round(mrr, 4),
        "ndcg_at_k": round(ndcg, 4),
        "constraint_violation_rate": round(violation_rate, 4),
    }


def compare_hybrid_vs_baseline(
    assets: list[dict[str, Any]],
    tasks: list[BenchmarkTask],
    *,
    k: int = 3,
) -> dict[str, Any]:
    """Evaluate HybridRetriever vs baseline ``search_capabilities`` on labelled ENVIOR tasks."""
    retriever = HybridRetriever(assets)
    hybrid_agg = Counter[str]()
    baseline_agg = Counter[str]()
    per_task: list[dict[str, Any]] = []

    for task in tasks:
        # Identify violating assets for this task's constraints
        violating_ids: set[str] = set()
        for idx, asset in enumerate(assets):
            aid = HybridRetriever._asset_id(asset, idx)
            hard_v, _, _ = retriever._evaluate_constraints(asset, task.constraints)
            if hard_v:
                violating_ids.add(aid)

        # Hybrid retrieval
        h_resp = retriever.retrieve(
            task.query,
            symbols=task.symbols,
            constraints=task.constraints,
            top_k=k,
        )
        h_ids = [r.asset_id for r in h_resp.results]
        h_metrics = evaluate_retrieval_metrics(h_ids, set(task.relevant_ids), violating_ids, k=k)

        # Baseline retrieval (workers.intelligence.capability_search.search_capabilities)
        b_resp = search_capabilities(
            assets,
            query=task.query,
            language=task.constraints.language,
            framework=task.constraints.framework,
            capability_type=task.constraints.capability_type,
        )
        b_ids = [str(r["name"]) for r in b_resp.get("selected", [])[:k]]
        b_metrics = evaluate_retrieval_metrics(b_ids, set(task.relevant_ids), violating_ids, k=k)

        for key, val in h_metrics.items():
            hybrid_agg[key] += val
        for key, val in b_metrics.items():
            baseline_agg[key] += val

        per_task.append(
            {
                "task_id": task.task_id,
                "hybrid": h_metrics,
                "baseline": b_metrics,
            }
        )

    n = max(1, len(tasks))
    hybrid_summary = {key: round(val / n, 4) for key, val in hybrid_agg.items()}
    baseline_summary = {key: round(val / n, 4) for key, val in baseline_agg.items()}

    return {
        "k": k,
        "task_count": len(tasks),
        "hybrid": hybrid_summary,
        "baseline": baseline_summary,
        "per_task": per_task,
    }
