"""P2-04: Unit tests for Repository Analysis Compiler v2."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.repo_analysis_compiler import (
    COMPILER_VERSION,
    RepositoryAnalysisCompiler,
    benchmark_compiler,
)


def _create_sample_repo(root: Path) -> None:
    (root / "services" / "billing").mkdir(parents=True, exist_ok=True)
    (root / "services" / "billing" / "__init__.py").write_text("", encoding="utf-8")
    (root / "services" / "billing" / "models.py").write_text(
        """from dataclasses import dataclass
from typing import Protocol
from pydantic import BaseModel

class Invoice(BaseModel):
    id: str
    amount_cents: int

@dataclass
class LineItem:
    sku: str
    qty: int

class PaymentGateway(Protocol):
    def charge(self, amount_cents: int) -> bool: ...
""",
        encoding="utf-8",
    )
    (root / "services" / "billing" / "api.py").write_text(
        """import os
from services.billing.models import Invoice

STRIPE_KEY = os.getenv("STRIPE_API_KEY")

def register_billing_plugin(plugin):
    return plugin

@require_permission("billing:write")
@app.post("/v1/invoices")
def create_invoice(invoice_payload, repo):
    repo.save(invoice_payload)
    bus.publish("invoice.created")
    return invoice_payload

if __name__ == "__main__":
    print("running billing service")
""",
        encoding="utf-8",
    )
    (root / "services" / "billing" / "generated_pb2.py").write_text(
        """# @generated DO NOT EDIT
class ProtoStub:
    pass
""",
        encoding="utf-8",
    )
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests" / "test_api.py").write_text(
        """from services.billing.api import create_invoice

def test_create_invoice():
    assert create_invoice is not None
""",
        encoding="utf-8",
    )
    (root / "web").mkdir(parents=True, exist_ok=True)
    (root / "web" / "package.json").write_text('{"name": "web"}', encoding="utf-8")
    (root / "web" / "types.ts").write_text(
        """export interface CustomerView {
  id: string;
}
const apiUrl = process.env.NEXT_PUBLIC_API_URL;
""",
        encoding="utf-8",
    )
    (root / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (root / "legacy").mkdir(parents=True, exist_ok=True)
    (root / "legacy" / "script.rb").write_text("puts 'hello ruby'\n", encoding="utf-8")


def test_full_compilation_extracts_all_evidence_linked_structures(tmp_path: Path) -> None:
    _create_sample_repo(tmp_path)
    compiler = RepositoryAnalysisCompiler()
    result = compiler.compile(tmp_path, repo_url="https://example.com/repo", commit_sha="abc123")

    assert result["compiler_version"] == COMPILER_VERSION
    assert result["incremental_stats"]["mode"] == "full"
    analysis = result["analysis"]

    # Package boundaries
    pkg_names = {p["package"] for p in analysis["packages"]}
    assert "services/billing" in pkg_names
    assert "web" in pkg_names

    # APIs with file:line evidence
    assert any(
        a["method"] == "POST" and a["path"] == "/v1/invoices" and ":" in a["evidence"]
        for a in analysis["apis"]
    )

    # Events
    assert any(e["event"] == "invoice.created" and ":" in e["evidence"] for e in analysis["events"])

    # Schemas (BaseModel + dataclass)
    schema_names = {s["name"] for s in analysis["schemas"]}
    assert {"Invoice", "LineItem"}.issubset(schema_names)
    assert all(":" in s["evidence"] for s in analysis["schemas"])

    # Interfaces (Python Protocol + TS interface)
    iface_names = {i["name"] for i in analysis["interfaces"]}
    assert {"PaymentGateway", "CustomerView"}.issubset(iface_names)
    assert all(":" in i["evidence"] for i in analysis["interfaces"])

    # Test-to-source mapping
    test_map = {m["test_file"]: m["targets"] for m in analysis["test_to_source_map"]}
    assert "tests/test_api.py" in test_map
    mapped_sources = {t["source"] for t in test_map["tests/test_api.py"]}
    assert "services/billing/api.py" in mapped_sources

    # Config & deployment
    env_names = {v["name"] for v in analysis["config_and_deployment"]["env_vars"]}
    assert {"STRIPE_API_KEY", "NEXT_PUBLIC_API_URL"}.issubset(env_names)
    deploy_paths = {f["path"] for f in analysis["config_and_deployment"]["files"]}
    assert "Dockerfile" in deploy_paths

    # Permissions & data flows
    assert any(
        "billing:write" in p["rule"] and ":" in p["evidence"] for p in analysis["permissions"]
    )
    assert any(
        df["function"] == "create_invoice"
        and df["source"] == "invoice_payload"
        and df["sink"] == "save"
        for df in analysis["data_flows"]
    )

    # Entrypoints, extension points, generated code
    assert any(ep["path"] == "services/billing/api.py" for ep in analysis["entrypoints"])
    ext_names = {ep["name"] for ep in analysis["extension_points"]}
    assert {"PaymentGateway", "register_billing_plugin"}.issubset(ext_names)
    assert any(
        g["path"] == "services/billing/generated_pb2.py" for g in analysis["generated_files"]
    )

    # Unsupported languages are reported, not guessed
    unsupported_exts = {u["extension"]: u["files"] for u in analysis["unsupported_languages"]}
    assert ".rb" in unsupported_exts
    assert "legacy/script.rb" in unsupported_exts[".rb"]
    module_paths = {m["path"] for m in analysis["modules"]}
    assert "legacy/script.rb" not in module_paths


def test_incremental_analysis_equals_full_analysis(tmp_path: Path) -> None:
    _create_sample_repo(tmp_path)
    compiler = RepositoryAnalysisCompiler()

    initial = compiler.compile(tmp_path, commit_sha="c1")

    # Mutate repo: modify one file, add one file, delete one file
    (tmp_path / "services" / "billing" / "api.py").write_text(
        """import os
API_SECRET = os.getenv("BILLING_SECRET")

@app.get("/v1/health")
def health():
    bus.emit("billing.health")
    return {"ok": True}
""",
        encoding="utf-8",
    )
    (tmp_path / "services" / "billing" / "webhooks.py").write_text(
        """@app.post("/v1/webhooks")
def handle_webhook(payload, store):
    store.insert(payload)
    return {"received": True}
""",
        encoding="utf-8",
    )
    (tmp_path / "legacy" / "script.rb").unlink()

    incremental = compiler.compile(tmp_path, commit_sha="c2", previous_result=initial)
    full = compiler.compile(tmp_path, commit_sha="c2")

    assert incremental["incremental_stats"]["mode"] == "incremental"
    assert incremental["incremental_stats"]["reused_files"] > 0
    assert incremental["incremental_stats"]["analyzed_files"] == 2
    assert incremental["incremental_stats"]["removed_files"] == 1
    assert incremental["analysis"] == full["analysis"]


def test_benchmark_compiler_validates_known_fixtures(tmp_path: Path) -> None:
    repo_a = tmp_path / "repo_a"
    _create_sample_repo(repo_a)

    report = benchmark_compiler(
        [
            (
                "billing-sample",
                repo_a,
                {
                    "packages": 2,
                    "apis": 1,
                    "events": 1,
                    "schemas": 2,
                    "interfaces": 2,
                    "test_to_source_map": 1,
                    "entrypoints": 1,
                    "extension_points": 2,
                    "generated_files": 1,
                    "unsupported_languages": 1,
                },
            )
        ]
    )
    assert report["total_fixtures"] == 1
    assert report["passed_fixtures"] == 1
    assert report["results"][0]["passed"] is True
