"""Batch parallel ingestion of the 20 core ENVIOR reference repositories."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.ingest_oss_repo import ingest_github_repo  # noqa: E402

REPOS: list[tuple[str, str, list[str]]] = [
    (
        "temporal",
        "temporalio/temporal",
        ["Durable Workflow Execution", "Retries & Timeouts", "State Management"],
    ),
    ("n8n", "n8n-io/n8n", ["Visual Workflow Construction", "Integrations", "Triggers & Webhooks"]),
    (
        "kestra",
        "kestra-io/kestra",
        ["Declarative Workflows", "Event-Driven Orchestration", "Scheduling"],
    ),
    (
        "openhands",
        "OpenHands/OpenHands",
        ["Autonomous Coding Agents", "Repo Exploration", "Terminal Execution"],
    ),
    (
        "litellm",
        "BerriAI/litellm",
        ["Unified Model Gateway", "Routing & Fallbacks", "Budget Tracking"],
    ),
    (
        "vllm",
        "vllm-project/vllm",
        ["High-Throughput Inference", "Continuous Batching", "OpenAI Serving"],
    ),
    ("langfuse", "langfuse/langfuse", ["LLM Observability", "Tracing", "Latency & Cost Analysis"]),
    ("promptfoo", "promptfoo/promptfoo", ["Prompt Testing", "Automated Evaluation", "Red-Teaming"]),
    (
        "ragas",
        "explodinggradients/ragas",
        ["RAG Evaluation", "Context Faithfulness", "Agent Evaluation"],
    ),
    (
        "guardrails",
        "guardrails-ai/guardrails",
        ["Schema Validation", "Structured AI Responses", "Correction Loops"],
    ),
    (
        "browser-use",
        "browser-use/browser-use",
        ["AI Browser Automation", "Navigation & Extraction", "Task Execution"],
    ),
    (
        "playwright",
        "microsoft/playwright",
        ["E2E Browser Testing", "UI Verification", "Traces & Screenshots"],
    ),
    (
        "e2b",
        "e2b-dev/E2B",
        ["Isolated Code Execution", "Sandboxed Environments", "Agent Infrastructure"],
    ),
    (
        "daytona",
        "daytonaio/daytona",
        ["Reproducible Workspaces", "Environment Provisioning", "Agent Dev Infra"],
    ),
    ("semgrep", "semgrep/semgrep", ["Static Code Analysis", "Custom Rules", "Security Checks"]),
    ("trivy", "aquasecurity/trivy", ["Dependency Scanning", "Container Scanning", "IaC Security"]),
    (
        "opentelemetry-collector",
        "open-telemetry/opentelemetry-collector",
        ["Metrics Logs Traces", "Telemetry Pipelines", "Observability"],
    ),
    (
        "dagger",
        "dagger/dagger",
        ["Programmable CI/CD", "Containerized Execution", "Portable Pipelines"],
    ),
    (
        "qdrant",
        "qdrant/qdrant",
        ["Vector Similarity Search", "Semantic Retrieval", "Hybrid Search"],
    ),
    (
        "neo4j",
        "neo4j/neo4j",
        ["Graph Knowledge Representation", "Dependency Mapping", "Graph Traversal"],
    ),
]


def _run_one(slug: str, gh_repo: str, areas: list[str]) -> dict[str, Any]:
    out_dir = ROOT / "knowledge" / "ingestion" / slug
    t0 = time.monotonic()
    try:
        summary = ingest_github_repo(
            repo_slug=slug,
            github_repo=gh_repo,
            output_dir=out_dir,
            focus_areas=areas,
        )
        summary["slug"] = slug
        summary["status"] = "ok"
        summary["duration_s"] = round(time.monotonic() - t0, 1)
        print(
            f"[OK] {slug:24s} ({gh_repo}) | files={summary['files']} caps={summary['capabilities']} lic={summary['license']} ({summary['duration_s']}s)",
            flush=True,
        )
        return summary
    except Exception as exc:
        err = {
            "slug": slug,
            "repo": gh_repo,
            "status": "error",
            "error": str(exc)[:400],
            "duration_s": round(time.monotonic() - t0, 1),
        }
        print(f"[ERR] {slug:24s} ({gh_repo}) | {err['error']}", flush=True)
        return err


def main() -> None:
    results: list[dict[str, Any]] = []
    out_file = ROOT / "knowledge" / "ingestion" / "batch_20_summary.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)

    for idx, (slug, gh, areas) in enumerate(REPOS, start=1):
        print(f"\n[{idx}/{len(REPOS)}] Ingesting {slug} ({gh})...", flush=True)
        res = _run_one(slug, gh, areas)
        results.append(res)
        ok_count = sum(1 for r in results if r["status"] == "ok")
        total_caps = sum(int(r.get("capabilities", 0)) for r in results if r["status"] == "ok")
        payload = {
            "total": len(REPOS),
            "completed": len(results),
            "succeeded": ok_count,
            "failed": len(results) - ok_count,
            "total_capabilities_extracted": total_caps,
            "results": results,
        }
        out_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print(
        f"\nDONE: {ok_count}/{len(REPOS)} succeeded | total_capabilities={total_caps}", flush=True
    )


if __name__ == "__main__":
    main()
