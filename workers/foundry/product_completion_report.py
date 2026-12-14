"""Load Built Product Preview & Product Completion Report Publisher (PR 12).

Publishes a verified, completed application into ENVIOR's Load Built preview
experience with a structured Product Completion Report answering all 9 required
stakeholder & engineering questions. Refuses to publish any failed or
unverified project.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from packages.envior_integration.handoff_contract import DiscoveryHandoffContract
from workers.foundry.project_aware_builder import ProjectBuildEvidence
from workers.testing.independent_product_verifier import IndependentVerificationReport


class LoadBuiltPreviewPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_slug: str
    preview_url: str
    auto_select_project: bool = True
    is_live_application: bool = True
    artifact_manifest_path: str
    published_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ProductCompletionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_slug: str
    investigation_id: str
    opportunity_id: str
    discovery_findings: str
    problem_solved: str
    beneficiaries: list[str]
    how_it_works: str
    what_envior_built: list[str]
    reused_capabilities: list[str]
    executed_tests_and_gates: list[str]
    passed_gates: list[str]
    failed_gates: list[str]
    limitations_and_incomplete: list[str]
    preview: LoadBuiltPreviewPayload
    markdown_report: str


class ProductCompletionPublisher:
    """Publishes verified projects to Load Built and generates completion reports."""

    def publish(
        self,
        *,
        handoff: DiscoveryHandoffContract,
        build_evidence: ProjectBuildEvidence,
        verification: IndependentVerificationReport,
        preview_url: str,
        output_dir: Path | None = None,
    ) -> ProductCompletionReport:
        if not verification.approved:
            raise ValueError(
                f"Refusing to publish unverified/incomplete project '{build_evidence.project_slug}': "
                f"{verification.verdict_reason}"
            )
        if not preview_url.startswith(("http://", "https://")):
            raise ValueError(f"Preview URL must be a live HTTP(S) endpoint: {preview_url!r}")

        ws = Path(build_evidence.workspace_path)
        manifest_path = str(ws / "assembly.manifest.json")
        preview = LoadBuiltPreviewPayload(
            project_slug=build_evidence.project_slug,
            preview_url=preview_url,
            auto_select_project=True,
            is_live_application=True,
            artifact_manifest_path=manifest_path,
        )

        reused_names = [r.capability_name for r in build_evidence.reused_capabilities]
        limitations = list(handoff.validation.uncertainty_notes) + [
            f"Missing catalog capability built/stubbed: {m}"
            for m in build_evidence.missing_capabilities
        ]
        discovery_findings = (
            f"Investigation {handoff.investigation_id} triangulated "
            f"{handoff.validation.triangulated_sources} source(s) "
            f"(confidence={handoff.validation.confidence_score:.2f})."
        )
        how_it_works = (
            f"Live application served at {preview_url}, assembled from "
            f"{len(reused_names)} verified L3 capabilities with manifest SHA-256 "
            f"`{build_evidence.manifest_sha256[:12]}`."
        )

        md = (
            f"# Product Completion Report — {build_evidence.project_slug}\n\n"
            f"- **Live Preview (Load Built):** `{preview_url}`\n"
            f"- **Investigation / Opportunity:** `{handoff.investigation_id}` / `{handoff.opportunity_id}`\n\n"
            f"## 1. What did Discovery find?\n{discovery_findings}\n\n"
            f"## 2. What problem does this product solve?\n{handoff.problem_statement}\n\n"
            f"## 3. Who benefits from it?\n"
            + "\n".join(f"- {u}" for u in handoff.affected_users)
            + f"\n\n## 4. How does the product work?\n{how_it_works}\n\n"
            f"## 5. What did ENVIOR build?\n"
            + "\n".join(f"- {pr}" for pr in build_evidence.executed_prs)
            + "\n\n## 6. What existing capabilities were reused?\n"
            + ("\n".join(f"- `{c}`" for c in reused_names) if reused_names else "- None")
            + "\n\n## 7. What tests and gates were executed?\n"
            + "\n".join(f"- `{g}`: PASSED" for g in verification.passed_gates)
            + f"\n\n## 8. What passed and failed?\n"
            f"- Passed: {len(verification.passed_gates)} | Failed: {len(verification.failed_gates)}\n\n"
            f"## 9. What remains incomplete / limitations?\n"
            + ("\n".join(f"- {lim}" for lim in limitations) if limitations else "- None")
            + "\n"
        )

        report = ProductCompletionReport(
            project_slug=build_evidence.project_slug,
            investigation_id=handoff.investigation_id,
            opportunity_id=handoff.opportunity_id,
            discovery_findings=discovery_findings,
            problem_solved=handoff.problem_statement,
            beneficiaries=list(handoff.affected_users),
            how_it_works=how_it_works,
            what_envior_built=list(build_evidence.executed_prs),
            reused_capabilities=reused_names,
            executed_tests_and_gates=list(verification.passed_gates)
            + list(verification.failed_gates),
            passed_gates=list(verification.passed_gates),
            failed_gates=list(verification.failed_gates),
            limitations_and_incomplete=limitations,
            preview=preview,
            markdown_report=md,
        )

        target_dir = output_dir or ws
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "PRODUCT_COMPLETION_REPORT.md").write_text(md, encoding="utf-8")
        (target_dir / "load_built_launch.json").write_text(
            json.dumps(preview.model_dump(mode="json"), indent=2), encoding="utf-8"
        )
        return report
