"""Unit and 32-brief benchmark tests for P1-02 Natural-language requirements compiler."""

from __future__ import annotations

from packages.common_models.project_contract import (
    DataSensitivity,
    RequirementPriority,
    RequirementStatus,
    validate_project_contract,
)
from workers.foundry.requirements_compiler import (
    BenchmarkExample,
    NaturalLanguageRequirementsCompiler,
    compile_requirements_brief,
    evaluate_compiler_benchmark,
)

# ---------------------------------------------------------------------------
# Focused Unit Tests
# ---------------------------------------------------------------------------


def test_structured_extraction_and_prioritization():
    brief = (
        "Build a multi-tenant SaaS billing portal for customers and admins. "
        "Users must manage subscriptions and invoices with Stripe. "
        "The system should send email alerts via Resend. "
        "Could include a dark mode theme as a nice to have. "
        "Mobile native app is out of scope for v1. "
        "Latency must stay under 200ms with 99.9% uptime and SOC2 compliance."
    )
    result = compile_requirements_brief(brief, project_name="Billing Portal")
    contract = result.contract

    assert contract.name == "Billing Portal"
    assert contract.slug == "billing-portal"
    assert contract.problem.target_domain in {"fintech", "saas"}

    priorities = {r.priority for r in contract.requirements}
    assert RequirementPriority.MUST in priorities
    assert RequirementPriority.SHOULD in priorities
    assert RequirementPriority.COULD in priorities
    assert RequirementPriority.WONT in priorities

    assert len(contract.deferred_scope) >= 1
    assert any(r.status == RequirementStatus.DEFERRED for r in contract.requirements)

    # Entities & sensitivity
    entity_map = {e.name: e for e in contract.data_entities}
    assert "Subscription" in entity_map
    assert "Invoice" in entity_map
    assert "Customer" in entity_map
    assert entity_map["Customer"].sensitivity == DataSensitivity.PII

    # Integrations
    int_names = {i.name for i in contract.integrations}
    assert {"Stripe", "Resend"}.issubset(int_names)

    # Operational & compliance
    assert contract.constraints.latency_slo_ms == 200
    assert contract.constraints.availability_slo_pct == 99.9
    assert "SOC2" in contract.security_compliance.compliance_frameworks

    # Acceptance criteria linked to valid requirement IDs
    req_ids = {r.id for r in contract.requirements}
    assert len(contract.acceptance_criteria) >= 3
    for ac in contract.acceptance_criteria:
        assert ac.requirement_ids
        assert set(ac.requirement_ids).issubset(req_ids)


def test_entity_workflow_and_retention_extraction():
    brief = (
        "Build a support helpdesk for support agents and customers. "
        "Support ticket triage workflow with approval and data export. "
        "Retain audit logs for 90 days. Integrate with Slack and Jira."
    )
    res = compile_requirements_brief(brief)
    c = res.contract

    assert "Ticket Triage & Escalation" in res.extracted_workflows
    assert "Approval Workflow" in res.extracted_workflows
    assert "Data Export" in res.extracted_workflows
    assert len(c.user_journeys) >= 3

    ent_map = {e.name: e for e in c.data_entities}
    assert "Ticket" in ent_map
    assert "AuditLog" in ent_map
    assert ent_map["AuditLog"].retention_days == 90

    int_names = {i.name for i in c.integrations}
    assert {"Slack", "Jira"}.issubset(int_names)


def test_contradiction_detection_stack_and_nl():
    # Stack conflict + air-gapped vs Stripe
    brief = (
        "Build an air-gapped payment gateway using Python and FastAPI. "
        "Must not use Python. Integrate with Stripe for checkout. "
        "Budget of $0/month with 99.99% uptime and multi-region failover."
    )
    res = compile_requirements_brief(brief)
    codes = {ct.code for ct in res.contract.contradictions}
    assert "STACK_CONFLICT" in codes
    assert "OFFLINE_VS_EXTERNAL_INTEGRATIONS" in codes
    assert "BUDGET_VS_HA_CONFLICT" in codes
    assert not res.validation_report.valid
    assert res.confidence.overall < 0.70


def test_ambiguous_and_incomplete_brief_flags_unknowns():
    brief = "Make a fast, modern, scalable app with stuff TBD."
    res = compile_requirements_brief(brief)
    assert len(res.contract.unknowns) >= 2
    assert any(u.blocking for u in res.contract.unknowns)
    assert res.confidence.overall < 0.65


def test_assumptions_extracted_explicitly():
    brief = (
        "Build an inventory tracker for warehouses. "
        "Assuming all barcode scanners emit UTF-8 payloads over HTTPS."
    )
    res = compile_requirements_brief(brief)
    assert any("barcode scanners" in a.statement for a in res.contract.assumptions)


# ---------------------------------------------------------------------------
# 32-Brief Varied Benchmark Corpus (>= 30 required by P1-02 Acceptance)
# ---------------------------------------------------------------------------

BENCHMARK_CORPUS: list[BenchmarkExample] = [
    # --- Clear / well-specified briefs (12) ---
    BenchmarkExample(
        id="b01",
        category="clear",
        brief="Build a multi-tenant SaaS workspace app using Python and FastAPI on AWS. Users must manage workspaces and subscriptions via Stripe. Require RBAC, 99.9% uptime, and latency under 200ms.",
        expected_functional_keywords=["workspace", "subscription"],
        expected_nfr_keywords=["99.9%", "200ms"],
        expected_entities=["User", "Workspace", "Subscription"],
        expected_integrations=["Stripe"],
    ),
    BenchmarkExample(
        id="b02",
        category="clear",
        brief="Create a healthcare patient portal for clinicians and patients. Support onboarding and document ingestion. Must comply with HIPAA, encrypt data at rest, and retain audit logs for 7 years.",
        expected_functional_keywords=["patient", "onboarding"],
        expected_nfr_keywords=["hipaa", "encrypt"],
        expected_entities=["Patient", "Document", "AuditLog"],
        expected_integrations=[],
    ),
    BenchmarkExample(
        id="b03",
        category="clear",
        brief="Develop an e-commerce order and inventory service on Docker with PostgreSQL. Integrate with Shopify and Stripe for checkout. Support warehouse stock tracking and 99.95% availability.",
        expected_functional_keywords=["order", "inventory"],
        expected_nfr_keywords=["99.95%"],
        expected_entities=["Order", "InventoryItem", "Warehouse"],
        expected_integrations=["Shopify", "Stripe"],
    ),
    BenchmarkExample(
        id="b04",
        category="clear",
        brief="Build a customer support helpdesk with ticket triage and Slack notifications. Support agents must resolve tickets and export reports. Enforce OAuth2 authentication and rate limiting.",
        expected_functional_keywords=["ticket", "triage"],
        expected_nfr_keywords=["oauth2", "rate limit"],
        expected_entities=["Customer", "Ticket", "Notification", "Report"],
        expected_integrations=["Slack"],
    ),
    BenchmarkExample(
        id="b05",
        category="clear",
        brief="Create an AI RAG research assistant using Qdrant and OpenAI. Users upload documents and run search queries. Latency must be under 500ms with PII redaction.",
        expected_functional_keywords=["document", "search"],
        expected_nfr_keywords=["500ms", "pii"],
        expected_entities=["User", "Document", "ResearchItem", "SearchQuery"],
        expected_integrations=["Qdrant", "OpenAI"],
    ),
    BenchmarkExample(
        id="b06",
        category="clear",
        brief="Build a CRM sales pipeline tool integrating HubSpot and Salesforce. Track leads, deals, and campaigns. Must support GDPR data deletion and SSO.",
        expected_functional_keywords=["lead", "deal"],
        expected_nfr_keywords=["gdpr", "sso"],
        expected_entities=["Lead", "Deal", "Campaign"],
        expected_integrations=["HubSpot", "Salesforce", "Enterprise SSO"],
    ),
    BenchmarkExample(
        id="b07",
        category="clear",
        brief="Develop a logistics shipment tracking platform for operators. Ingest carrier webhooks, send email alerts via Resend, and generate scheduled reports. Require 99.9% uptime.",
        expected_functional_keywords=["shipment", "report"],
        expected_nfr_keywords=["99.9%"],
        expected_entities=["Shipment", "EmailAlert", "Report"],
        expected_integrations=["Webhooks", "Resend"],
    ),
    BenchmarkExample(
        id="b08",
        category="clear",
        brief="Build an IoT sensor telemetry collector on AWS. Devices stream sensor readings and trigger alerts via Twilio. Retain telemetry for 90 days and enforce TLS/HTTPS.",
        expected_functional_keywords=["sensor", "device"],
        expected_nfr_keywords=["90 days", "https"],
        expected_entities=["Device", "SensorReading"],
        expected_integrations=["Twilio"],
    ),
    BenchmarkExample(
        id="b09",
        category="clear",
        brief="Create a fintech invoice and payment ledger using Plaid and Stripe. Must comply with PCI-DSS and SOC2, with immutable audit logs and MFA.",
        expected_functional_keywords=["invoice", "payment"],
        expected_nfr_keywords=["pci-dss", "soc2"],
        expected_entities=["Invoice", "Payment", "AuditLog"],
        expected_integrations=["Plaid", "Stripe"],
    ),
    BenchmarkExample(
        id="b10",
        category="clear",
        brief="Build a DevOps incident alerting dashboard integrating GitHub, Jira, and Datadog. Support approval workflows for deployments. Enforce RBAC and audit logging.",
        expected_functional_keywords=["incident", "approval"],
        expected_nfr_keywords=["rbac", "audit log"],
        expected_entities=["AuditLog"],
        expected_integrations=["GitHub", "Jira", "Datadog"],
    ),
    BenchmarkExample(
        id="b11",
        category="clear",
        brief="Develop a nonprofit donor portal to manage donors and email campaigns via SendGrid. Store documents in S3. Must meet WCAG 2.2 accessibility and GDPR privacy controls.",
        expected_functional_keywords=["donor", "campaign"],
        expected_nfr_keywords=["wcag 2.2", "gdpr"],
        expected_entities=["Donor", "EmailAlert", "Campaign", "Document"],
        expected_integrations=["SendGrid", "Amazon S3"],
    ),
    BenchmarkExample(
        id="b12",
        category="clear",
        brief="Build an autonomous agent evaluation platform with Anthropic and Unleash feature flags. Track agent runs and forecasts. Require Sentry error tracking and 99.5% availability.",
        expected_functional_keywords=["agent", "forecast"],
        expected_nfr_keywords=["99.5%"],
        expected_entities=["AgentRun", "Forecast"],
        expected_integrations=["Anthropic", "Unleash", "Sentry"],
    ),
    # --- Ambiguous briefs (6) ---
    BenchmarkExample(
        id="b13",
        category="ambiguous",
        brief="Make a fast, modern, scalable platform for our team with nice UI and stuff TBD.",
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b14",
        category="ambiguous",
        brief="We need an intuitive, enterprise-grade app soon to handle things seamlessly.",
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b15",
        category="ambiguous",
        brief="Build a cheap, world-class tool for customers, maybe with AI or something, etc.",
        expected_entities=["Customer"],
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b16",
        category="ambiguous",
        brief="Create a clean dashboard asap that is good enough for managers.",
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b17",
        category="ambiguous",
        brief="Possibly build a notification service that is fast and somehow integrates with other systems.",
        expected_entities=["Notification"],
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b18",
        category="ambiguous",
        brief="Need a scalable backend for reports, details TBD.",
        expected_entities=["Report"],
        expect_ambiguous=True,
    ),
    # --- Incomplete briefs (4) ---
    BenchmarkExample(
        id="b19",
        category="incomplete",
        brief="Track orders.",
        expected_entities=["Order"],
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b20",
        category="incomplete",
        brief="User login page.",
        expected_entities=["User"],
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b21",
        category="incomplete",
        brief="Invoice PDF export.",
        expected_entities=["Invoice"],
        expect_ambiguous=True,
    ),
    BenchmarkExample(
        id="b22",
        category="incomplete",
        brief="Claim intake form.",
        expected_entities=["Claim"],
        expect_ambiguous=True,
    ),
    # --- Contradictory briefs (5) ---
    BenchmarkExample(
        id="b23",
        category="contradictory",
        brief="Build an air-gapped offline analytics app that integrates with Stripe and Slack.",
        expected_integrations=["Stripe", "Slack"],
        expect_contradiction=True,
    ),
    BenchmarkExample(
        id="b24",
        category="contradictory",
        brief="Build a backend using Python and PostgreSQL. Must not use Python or MongoDB.",
        expect_contradiction=True,
    ),
    BenchmarkExample(
        id="b25",
        category="contradictory",
        brief="Deploy a global multi-region service with 99.99% uptime on a zero budget ($0/month).",
        expect_contradiction=True,
    ),
    BenchmarkExample(
        id="b26",
        category="contradictory",
        brief="Create a completely public app with no authentication that enforces HIPAA and RBAC.",
        expect_contradiction=True,
    ),
    BenchmarkExample(
        id="b27",
        category="contradictory",
        brief="Build a stateless only system with no database that must retain audit logs for 7 years.",
        expected_entities=["AuditLog"],
        expect_contradiction=True,
    ),
    # --- Highly constrained briefs (5) ---
    BenchmarkExample(
        id="b28",
        category="highly_constrained",
        brief="Build a Go and PostgreSQL payment API on AWS ECS under $300/month. Avoid MongoDB and PHP. Latency must be under 100ms, 99.95% uptime, PCI-DSS, EU data residency, and Stripe integration.",
        expected_functional_keywords=["payment"],
        expected_nfr_keywords=["100ms", "pci-dss"],
        expected_entities=["Payment"],
        expected_integrations=["Stripe"],
    ),
    BenchmarkExample(
        id="b29",
        category="highly_constrained",
        brief="Create a Python FastAPI claims portal on GCP with budget of $500/month. No Kubernetes. Enforce SOC2, HIPAA, MFA, RBAC, encryption at rest, and Okta SSO. Latency under 250ms.",
        expected_functional_keywords=["claims"],
        expected_nfr_keywords=["soc2", "hipaa", "250ms"],
        expected_entities=["Claim"],
        expected_integrations=["Okta", "Enterprise SSO"],
    ),
    BenchmarkExample(
        id="b30",
        category="highly_constrained",
        brief="Develop an on-prem Rust search engine for documents. Forbidden: AWS, OpenAI. Must achieve 50ms latency, 99.9% availability, GDPR compliance, and WCAG-2.1-AAA accessibility.",
        expected_functional_keywords=["search", "document"],
        expected_nfr_keywords=["50ms", "gdpr"],
        expected_entities=["Document", "SearchQuery"],
        expected_integrations=[],
    ),
    BenchmarkExample(
        id="b31",
        category="highly_constrained",
        brief="Build a TypeScript React employee directory on Azure under $150/month. Auth0 OAuth2 required, PII redaction, US data residency, 99.9% uptime. Mobile app is out of scope.",
        expected_functional_keywords=["employee"],
        expected_nfr_keywords=["99.9%", "pii"],
        expected_entities=["Employee"],
        expected_integrations=["Auth0"],
    ),
    BenchmarkExample(
        id="b32",
        category="highly_constrained",
        brief="Create a Python inventory and product catalog API on Docker under $100/month. Never use MySQL. Require 150ms p95 latency, rate limiting, audit logs retained for 365 days, and Resend email alerts.",
        expected_functional_keywords=["inventory", "product"],
        expected_nfr_keywords=["150ms", "rate limit"],
        expected_entities=["InventoryItem", "Product", "AuditLog", "EmailAlert"],
        expected_integrations=["Resend"],
    ),
]


def test_benchmark_32_varied_briefs_and_calibration():
    assert len(BENCHMARK_CORPUS) >= 30

    compiler = NaturalLanguageRequirementsCompiler()
    # First pass fits the calibrator; second pass evaluates calibrated confidence.
    report_raw = evaluate_compiler_benchmark(
        BENCHMARK_CORPUS, compiler=compiler, fit_calibrator=True
    )
    report_cal = evaluate_compiler_benchmark(
        BENCHMARK_CORPUS, compiler=compiler, fit_calibrator=False
    )

    assert report_cal.total_examples == 32
    assert compiler.calibrator.is_fitted

    # Precision and recall by requirement type
    for req_type in ("functional", "non_functional", "entity", "integration"):
        m = report_cal.metrics_by_type[req_type]
        assert m.precision >= 0.75, f"{req_type} precision too low: {m}"
        assert m.recall >= 0.75, f"{req_type} recall too low: {m}"

    assert report_cal.macro_f1 >= 0.80
    assert report_cal.contradiction_detection_rate == 1.0
    assert report_cal.ambiguity_detection_rate == 1.0
    assert 0.0 <= report_cal.calibration_ece <= 0.25
    assert report_cal.calibration_ece <= report_raw.calibration_ece + 0.05

    # Every single compiled contract must pass structural validation cleanly.
    for ex in BENCHMARK_CORPUS:
        res = compiler.compile(ex.brief)
        val = validate_project_contract(res.contract, strict=False)
        if ex.expect_contradiction:
            assert len(res.contract.contradictions) > 0
        else:
            assert val.valid, f"Unexpected blocking contradiction in {ex.id}: {val.errors}"
