"""PR 5.6 — PATTERN benchmark against keyword/embedding baselines and human-labelled mechanisms."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from packages.pattern.mechanism import MechanismRepresentation
from packages.pattern.retriever import CrossDomainRetriever
from packages.pattern.simulation import TransferClassification, TransferSimulationResult


class BenchmarkCase(BaseModel):
    """A human-labelled cross-domain benchmark case for PATTERN evaluation."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(..., min_length=1)
    query: MechanismRepresentation
    expected_mechanism_ids: set[str] = Field(default_factory=set)
    simulation_results: list[TransferSimulationResult] = Field(default_factory=list)


class BaselineRetrievalResult(BaseModel):
    """Retrieval quality metrics for a single retrieval method."""

    model_config = ConfigDict(extra="forbid")

    method: str = Field(..., min_length=1)
    precision_at_k: float = Field(..., ge=0.0, le=1.0)
    recall_at_k: float = Field(..., ge=0.0, le=1.0)


class PatternBenchmarkReport(BaseModel):
    """Published benchmark report comparing PATTERN against baselines and transfer outcomes."""

    model_config = ConfigDict(extra="forbid")

    benchmark_id: str = Field(..., min_length=1)
    total_cases: int = Field(..., ge=0)
    top_k: int = Field(..., ge=1)
    pattern_retrieval: BaselineRetrievalResult
    keyword_baseline: BaselineRetrievalResult
    embedding_baseline: BaselineRetrievalResult
    transfer_test_success_rate: float = Field(..., ge=0.0, le=1.0)
    false_analogy_rate: float = Field(..., ge=0.0, le=1.0)
    outperforms_keyword_baseline: bool
    outperforms_embedding_baseline: bool
    summary: str = Field(..., min_length=1)


def _mechanism_text(mechanism: MechanismRepresentation) -> str:
    parts = [
        mechanism.name,
        mechanism.domain,
        mechanism.summary,
        *(step.name for step in mechanism.processes),
        *(c.name for c in mechanism.constraints),
        *(c.rule for c in mechanism.constraints),
    ]
    return " ".join(parts).lower()


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _trigram_vector(text: str) -> Counter[str]:
    cleaned = re.sub(r"\s+", " ", text.lower()).strip()
    if len(cleaned) < 3:
        return Counter({cleaned: 1}) if cleaned else Counter()
    return Counter(cleaned[i : i + 3] for i in range(len(cleaned) - 2))


def _cosine_similarity(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    dot = sum(a[k] * b[k] for k in a if k in b)
    if dot == 0:
        return 0.0
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class PatternBenchmarkRunner:
    """Evaluates PATTERN retrieval and transfer testing against baselines."""

    def __init__(
        self,
        retriever: CrossDomainRetriever,
        corpus: Sequence[MechanismRepresentation],
    ) -> None:
        self._retriever = retriever
        self._corpus = list(corpus)

    def run(
        self,
        cases: Sequence[BenchmarkCase],
        *,
        benchmark_id: str = "pattern-bench-1",
        top_k: int = 3,
        exclude_same_domain: bool = True,
    ) -> PatternBenchmarkReport:
        """Run the PATTERN benchmark and publish retrieval, transfer, and false-analogy metrics."""
        if top_k < 1:
            raise ValueError("top_k must be >= 1")

        pattern_p, pattern_r = self._evaluate_method(
            cases,
            lambda q: [
                m.mechanism_id
                for m in self._retriever.retrieve(
                    q, top_k=top_k, exclude_same_domain=exclude_same_domain
                )
            ],
        )
        keyword_p, keyword_r = self._evaluate_method(
            cases,
            lambda q: self._keyword_retrieve(
                q, top_k=top_k, exclude_same_domain=exclude_same_domain
            ),
        )
        embedding_p, embedding_r = self._evaluate_method(
            cases,
            lambda q: self._embedding_retrieve(
                q, top_k=top_k, exclude_same_domain=exclude_same_domain
            ),
        )

        all_sims = [sim for case in cases for sim in case.simulation_results]
        if all_sims:
            demonstrated = sum(
                1
                for sim in all_sims
                if sim.classification == TransferClassification.DEMONSTRATED_TRANSFER
            )
            false_analogies = len(all_sims) - demonstrated
            transfer_success_rate = demonstrated / len(all_sims)
            false_analogy_rate = false_analogies / len(all_sims)
        else:
            transfer_success_rate = 0.0
            false_analogy_rate = 0.0

        pattern_res = BaselineRetrievalResult(
            method="pattern_structural",
            precision_at_k=round(pattern_p, 4),
            recall_at_k=round(pattern_r, 4),
        )
        keyword_res = BaselineRetrievalResult(
            method="keyword_baseline",
            precision_at_k=round(keyword_p, 4),
            recall_at_k=round(keyword_r, 4),
        )
        embedding_res = BaselineRetrievalResult(
            method="embedding_baseline",
            precision_at_k=round(embedding_p, 4),
            recall_at_k=round(embedding_r, 4),
        )

        outperforms_kw = pattern_res.precision_at_k >= keyword_res.precision_at_k
        outperforms_emb = pattern_res.precision_at_k >= embedding_res.precision_at_k

        summary = (
            f"PATTERN P@{top_k}={pattern_res.precision_at_k:.2f} "
            f"(kw={keyword_res.precision_at_k:.2f}, emb={embedding_res.precision_at_k:.2f}); "
            f"transfer_success={transfer_success_rate:.2f}, false_analogy={false_analogy_rate:.2f}."
        )

        return PatternBenchmarkReport(
            benchmark_id=benchmark_id,
            total_cases=len(cases),
            top_k=top_k,
            pattern_retrieval=pattern_res,
            keyword_baseline=keyword_res,
            embedding_baseline=embedding_res,
            transfer_test_success_rate=round(transfer_success_rate, 4),
            false_analogy_rate=round(false_analogy_rate, 4),
            outperforms_keyword_baseline=outperforms_kw,
            outperforms_embedding_baseline=outperforms_emb,
            summary=summary,
        )

    def _evaluate_method(
        self,
        cases: Sequence[BenchmarkCase],
        retrieve_fn: object,
    ) -> tuple[float, float]:
        if not cases:
            return 0.0, 0.0
        precisions: list[float] = []
        recalls: list[float] = []
        for case in cases:
            predicted_ids = retrieve_fn(case.query)  # type: ignore[operator]
            expected = case.expected_mechanism_ids
            if not predicted_ids:
                precisions.append(0.0)
            else:
                hits = sum(1 for mid in predicted_ids if mid in expected)
                precisions.append(hits / len(predicted_ids))
            if not expected:
                recalls.append(0.0)
            else:
                hits = sum(1 for mid in predicted_ids if mid in expected)
                recalls.append(hits / len(expected))
        return sum(precisions) / len(precisions), sum(recalls) / len(recalls)

    def _candidates(
        self, query: MechanismRepresentation, *, exclude_same_domain: bool
    ) -> list[MechanismRepresentation]:
        return [
            m
            for m in self._corpus
            if m.mechanism_id != query.mechanism_id
            and (not exclude_same_domain or m.domain != query.domain)
        ]

    def _keyword_retrieve(
        self,
        query: MechanismRepresentation,
        *,
        top_k: int,
        exclude_same_domain: bool,
    ) -> list[str]:
        q_tokens = _tokenize(_mechanism_text(query))
        scored: list[tuple[float, str]] = []
        for cand in self._candidates(query, exclude_same_domain=exclude_same_domain):
            c_tokens = _tokenize(_mechanism_text(cand))
            union = q_tokens | c_tokens
            score = (len(q_tokens & c_tokens) / len(union)) if union else 0.0
            scored.append((score, cand.mechanism_id))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [mid for _, mid in scored[:top_k]]

    def _embedding_retrieve(
        self,
        query: MechanismRepresentation,
        *,
        top_k: int,
        exclude_same_domain: bool,
    ) -> list[str]:
        q_vec = _trigram_vector(_mechanism_text(query))
        scored: list[tuple[float, str]] = []
        for cand in self._candidates(query, exclude_same_domain=exclude_same_domain):
            c_vec = _trigram_vector(_mechanism_text(cand))
            score = _cosine_similarity(q_vec, c_vec)
            scored.append((score, cand.mechanism_id))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [mid for _, mid in scored[:top_k]]
