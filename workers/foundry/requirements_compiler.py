"""Natural-language requirements compiler (P1-02).

Converts a natural-language project brief into a canonical, versioned
``ProjectContract`` with:
- Structured extraction (problem statement, roles, journeys, requirements)
- Requirement classification (functional vs non-functional) and MoSCoW prioritization
- Entity, workflow, and external integration extraction
- Non-functional requirement, SLO, budget, stack, and compliance detection
- Testable acceptance-criteria drafting linked to requirement IDs
- Assumption, uncertainty (unknowns), and contradiction extraction
- Confidence estimation with calibration against evaluation examples
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.project_contract import (
    AcceptanceCriterion,
    Assumption,
    AutonomyBoundary,
    AutonomyLevel,
    ContractValidationReport,
    Contradiction,
    ContradictionSeverity,
    ContradictionStatus,
    DataEntity,
    DataSensitivity,
    DeferredItem,
    ExternalIntegration,
    OperationalConstraints,
    ProblemStatement,
    ProjectContract,
    Requirement,
    RequirementKind,
    RequirementPriority,
    RequirementStatus,
    SecurityAndCompliance,
    UnknownItem,
    UserJourney,
    UserRole,
    detect_contradictions,
    validate_project_contract,
)

# ---------------------------------------------------------------------------
# Vocabulary & Pattern Tables
# ---------------------------------------------------------------------------

_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "fintech": (
        "payment",
        "billing",
        "invoice",
        "stripe",
        "ledger",
        "bank",
        "pci",
        "transaction",
        "fraud",
    ),
    "healthcare": (
        "patient",
        "clinical",
        "hipaa",
        "ehr",
        "medical",
        "diagnosis",
        "telehealth",
        "pharmacy",
    ),
    "ecommerce": (
        "cart",
        "checkout",
        "catalog",
        "order",
        "inventory",
        "warehouse",
        "shopify",
        "sku",
        "shipping",
    ),
    "saas": (
        "tenant",
        "multi-tenant",
        "subscription",
        "workspace",
        "onboarding",
        "seat",
        "sso",
        "rbac",
    ),
    "devops": (
        "deploy",
        "ci/cd",
        "pipeline",
        "kubernetes",
        "docker",
        "observability",
        "incident",
        "alert",
    ),
    "ai_platform": ("rag", "vector", "qdrant", "llm", "agent", "embedding", "prompt", "evaluation"),
    "crm_sales": (
        "lead",
        "deal",
        "pipeline",
        "crm",
        "salesforce",
        "hubspot",
        "prospect",
        "campaign",
    ),
    "support": ("ticket", "helpdesk", "sla", "triage", "escalation", "knowledge base", "chat"),
    "logistics": ("shipment", "fleet", "route", "carrier", "tracking", "supply chain", "customs"),
    "iot": ("sensor", "telemetry", "device", "mqtt", "edge", "firmware", "stream"),
}

# keyword -> (EntityName, DataSensitivity, description)
_ENTITY_PATTERNS: dict[str, tuple[str, DataSensitivity, str]] = {
    "user": ("User", DataSensitivity.PII, "Registered user account and profile"),
    "customer": ("Customer", DataSensitivity.PII, "Customer profile and contact record"),
    "patient": ("Patient", DataSensitivity.PII, "Patient clinical identity and record"),
    "donor": ("Donor", DataSensitivity.PII, "Donor profile and contribution history"),
    "employee": ("Employee", DataSensitivity.PII, "Employee directory and HR record"),
    "lead": ("Lead", DataSensitivity.PII, "Sales lead contact and qualification record"),
    "order": ("Order", DataSensitivity.CONFIDENTIAL, "Customer order and fulfillment state"),
    "invoice": ("Invoice", DataSensitivity.CONFIDENTIAL, "Billing invoice and line items"),
    "payment": ("Payment", DataSensitivity.RESTRICTED, "Payment transaction and settlement record"),
    "subscription": (
        "Subscription",
        DataSensitivity.CONFIDENTIAL,
        "Recurring billing subscription",
    ),
    "billing": ("Subscription", DataSensitivity.CONFIDENTIAL, "Recurring billing subscription"),
    "inventory": (
        "InventoryItem",
        DataSensitivity.INTERNAL,
        "Tracked inventory item and stock level",
    ),
    "warehouse": ("Warehouse", DataSensitivity.INTERNAL, "Warehouse location and capacity"),
    "shipment": ("Shipment", DataSensitivity.INTERNAL, "Shipment tracking and carrier metadata"),
    "ticket": ("Ticket", DataSensitivity.INTERNAL, "Support ticket and resolution history"),
    "document": ("Document", DataSensitivity.CONFIDENTIAL, "Uploaded or generated document"),
    "report": ("Report", DataSensitivity.INTERNAL, "Generated analytical or compliance report"),
    "notification": ("Notification", DataSensitivity.INTERNAL, "Outbound user notification"),
    "email": ("EmailAlert", DataSensitivity.INTERNAL, "Outbound email message record"),
    "workspace": ("Workspace", DataSensitivity.INTERNAL, "Isolated team or tenant workspace"),
    "audit": (
        "AuditLog",
        DataSensitivity.CONFIDENTIAL,
        "Immutable security and action audit trail",
    ),
    "sensor": ("SensorReading", DataSensitivity.INTERNAL, "Time-series IoT sensor telemetry"),
    "device": ("Device", DataSensitivity.INTERNAL, "Registered edge or IoT device"),
    "deal": ("Deal", DataSensitivity.CONFIDENTIAL, "Sales opportunity and stage"),
    "campaign": ("Campaign", DataSensitivity.INTERNAL, "Marketing or outreach campaign"),
    "agent": ("AgentRun", DataSensitivity.INTERNAL, "Autonomous agent execution trace"),
    "research": ("ResearchItem", DataSensitivity.INTERNAL, "Research artifact or brief"),
    "forecast": ("Forecast", DataSensitivity.INTERNAL, "Predictive model forecast"),
    "claim": ("Claim", DataSensitivity.CONFIDENTIAL, "Insurance or warranty claim"),
    "product": ("Product", DataSensitivity.PUBLIC, "Catalog product listing"),
    "search": ("SearchQuery", DataSensitivity.INTERNAL, "Indexed search query and results"),
}

# keyword -> (name, provider, kind, auth_method)
_INTEGRATION_PATTERNS: dict[str, tuple[str, str, str, str]] = {
    "stripe": ("Stripe", "Stripe", "payment_api", "api_key"),
    "resend": ("Resend", "Resend", "email_api", "api_key"),
    "sendgrid": ("SendGrid", "Twilio SendGrid", "email_api", "api_key"),
    "slack": ("Slack", "Slack", "messaging_api", "oauth2"),
    "github": ("GitHub", "GitHub", "scm_api", "oauth2"),
    "jira": ("Jira", "Atlassian", "issue_tracker", "oauth2"),
    "salesforce": ("Salesforce", "Salesforce", "crm_api", "oauth2"),
    "hubspot": ("HubSpot", "HubSpot", "crm_api", "oauth2"),
    "qdrant": ("Qdrant", "Qdrant", "vector_db", "api_key"),
    "openai": ("OpenAI", "OpenAI", "llm_api", "api_key"),
    "anthropic": ("Anthropic", "Anthropic", "llm_api", "api_key"),
    "twilio": ("Twilio", "Twilio", "sms_voice_api", "api_key"),
    "auth0": ("Auth0", "Okta Auth0", "identity_provider", "oauth2"),
    "okta": ("Okta", "Okta", "identity_provider", "saml_oidc"),
    "unleash": ("Unleash", "Unleash", "feature_flags", "api_key"),
    "datadog": ("Datadog", "Datadog", "observability", "api_key"),
    "sentry": ("Sentry", "Sentry", "error_tracking", "dsn"),
    "shopify": ("Shopify", "Shopify", "commerce_api", "oauth2"),
    "plaid": ("Plaid", "Plaid", "banking_api", "api_key"),
    "s3": ("Amazon S3", "AWS", "object_storage", "iam_role"),
    "webhook": ("Webhooks", "External", "webhook", "hmac_signature"),
    "sso": ("Enterprise SSO", "Identity Provider", "identity_provider", "saml_oidc"),
}

_ROLE_PATTERNS: dict[str, tuple[str, list[str]]] = {
    "admin": ("Admin", ["manage_users", "configure_system", "view_audit_logs"]),
    "operator": ("Operator", ["operate_workflows", "view_dashboards"]),
    "customer": ("Customer", ["self_service", "view_own_records"]),
    "tenant": ("Tenant Member", ["access_tenant_workspace"]),
    "auditor": ("Auditor", ["read_only_audit", "export_compliance_reports"]),
    "analyst": ("Analyst", ["run_queries", "export_reports"]),
    "support": ("Support Agent", ["triage_tickets", "respond_to_customers"]),
    "clinician": ("Clinician", ["view_patient_records", "update_clinical_notes"]),
    "manager": ("Manager", ["approve_requests", "view_team_metrics"]),
    "developer": ("Developer", ["manage_api_keys", "integrate_webhooks"]),
    "end user": ("End User", ["use_application"]),
}

_WORKFLOW_PATTERNS: tuple[tuple[str, str, list[str]], ...] = (
    (
        "onboarding",
        "User Onboarding",
        ["Register account", "Verify identity", "Complete initial setup"],
    ),
    ("checkout", "Checkout & Payment", ["Review cart", "Submit payment", "Receive confirmation"]),
    (
        "triage",
        "Ticket Triage & Escalation",
        ["Ingest ticket", "Classify priority", "Assign and resolve"],
    ),
    (
        "approval",
        "Approval Workflow",
        ["Submit request", "Review by approver", "Record decision and notify"],
    ),
    (
        "export",
        "Data Export",
        ["Select filters", "Generate export", "Download or deliver artifact"],
    ),
    (
        "sync",
        "External Data Sync",
        ["Authenticate provider", "Fetch delta records", "Reconcile and log"],
    ),
    (
        "alert",
        "Alerting & Notification",
        ["Detect threshold breach", "Dispatch alert", "Acknowledge incident"],
    ),
    (
        "search",
        "Search & Retrieval",
        ["Submit query", "Rank matching records", "Display filtered results"],
    ),
    (
        "report",
        "Scheduled Reporting",
        ["Aggregate metrics", "Render report", "Distribute to stakeholders"],
    ),
    (
        "ingest",
        "Document / Data Ingestion",
        ["Upload payload", "Validate schema", "Index and persist"],
    ),
)

_NFR_INDICATORS: dict[str, tuple[str, ...]] = {
    "performance": (
        "latency",
        "ms",
        "millisecond",
        "response time",
        "p95",
        "p99",
        "throughput",
        "rps",
        "qps",
        "fast",
    ),
    "availability": (
        "uptime",
        "availability",
        "sla",
        "99.",
        "high availability",
        "failover",
        "disaster recovery",
        "zero downtime",
    ),
    "security": (
        "rbac",
        "auth",
        "oauth",
        "sso",
        "mfa",
        "encrypt",
        "tls",
        "https",
        "rate limit",
        "audit log",
        "zero trust",
        "owasp",
        "secret",
    ),
    "privacy": (
        "pii",
        "gdpr",
        "ccpa",
        "redaction",
        "anonymize",
        "right to be forgotten",
        "consent",
        "data residency",
        "retention",
    ),
    "compliance": ("hipaa", "soc2", "soc 2", "pci", "pci-dss", "iso 27001", "fedramp", "ferpa"),
    "scalability": (
        "scale",
        "scalable",
        "concurrent",
        "multi-tenant",
        "horizontal",
        "auto-scaling",
    ),
    "accessibility": ("wcag", "accessibility", "a11y", "screen reader", "keyboard navigation"),
    "reliability": ("backup", "idempotent", "retry", "dead letter", "durable", "immutable"),
}

_TECH_STACK_TOKENS: tuple[str, ...] = (
    "python",
    "fastapi",
    "django",
    "flask",
    "node",
    "nodejs",
    "typescript",
    "javascript",
    "react",
    "nextjs",
    "next.js",
    "vue",
    "svelte",
    "go",
    "golang",
    "rust",
    "java",
    "spring",
    "postgres",
    "postgresql",
    "mysql",
    "sqlite",
    "mongodb",
    "redis",
    "kafka",
    "rabbitmq",
    "docker",
    "kubernetes",
    "k8s",
    "terraform",
    "aws",
    "gcp",
    "azure",
    "graphql",
    "grpc",
    "php",
)

_COMPLIANCE_MAP: dict[str, str] = {
    "soc2": "SOC2",
    "soc 2": "SOC2",
    "hipaa": "HIPAA",
    "gdpr": "GDPR",
    "pci-dss": "PCI-DSS",
    "pci": "PCI-DSS",
    "iso 27001": "ISO-27001",
    "fedramp": "FedRAMP",
    "ccpa": "CCPA",
}

_VAGUE_TERMS: tuple[str, ...] = (
    "fast",
    "scalable",
    "cheap",
    "modern",
    "clean",
    "nice",
    "soon",
    "asap",
    "etc",
    "tbd",
    "maybe",
    "possibly",
    "somehow",
    "stuff",
    "things",
    "good enough",
    "world-class",
    "enterprise-grade",
    "seamless",
    "intuitive",
)


# ---------------------------------------------------------------------------
# Output & Benchmark Models
# ---------------------------------------------------------------------------


class ExtractionConfidence(BaseModel):
    """Calibrated confidence estimate for a compiled project contract."""

    overall: float = Field(..., ge=0.0, le=1.0)
    raw_overall: float = Field(..., ge=0.0, le=1.0)
    by_category: dict[str, float] = Field(default_factory=dict)
    calibrated: bool = False
    rationale: list[str] = Field(default_factory=list)


class CompilationResult(BaseModel):
    """Full output of compiling a natural-language brief."""

    contract: ProjectContract
    confidence: ExtractionConfidence
    validation_report: ContractValidationReport
    extracted_workflows: list[str] = Field(default_factory=list)
    brief_signals: dict[str, Any] = Field(default_factory=dict)


class BenchmarkExample(BaseModel):
    """A single labeled evaluation brief for measuring precision, recall, and calibration."""

    id: str
    category: str  # clear | ambiguous | incomplete | contradictory | highly_constrained
    brief: str
    expected_functional_keywords: list[str] = Field(default_factory=list)
    expected_nfr_keywords: list[str] = Field(default_factory=list)
    expected_entities: list[str] = Field(default_factory=list)
    expected_integrations: list[str] = Field(default_factory=list)
    expect_contradiction: bool = False
    expect_ambiguous: bool = False


class TypeMetrics(BaseModel):
    """Precision, recall, and F1 for a single requirement/extraction type."""

    requirement_type: str
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float


class BenchmarkReport(BaseModel):
    """Aggregated benchmark evaluation report across varied briefs."""

    total_examples: int
    metrics_by_type: dict[str, TypeMetrics]
    macro_precision: float
    macro_recall: float
    macro_f1: float
    mean_confidence: float
    calibration_ece: float
    contradiction_detection_rate: float
    ambiguity_detection_rate: float


# ---------------------------------------------------------------------------
# Confidence Calibrator
# ---------------------------------------------------------------------------


class ConfidenceCalibrator:
    """Simple linear-clamped confidence calibrator fitted against evaluation examples.

    Adjusts raw confidence ``c`` via ``clamp(slope * c + intercept, 0.05, 0.98)``
    to minimize Expected Calibration Error (ECE) against empirical F1 accuracy.
    """

    def __init__(self, slope: float = 1.0, intercept: float = 0.0) -> None:
        self.slope = slope
        self.intercept = intercept
        self.is_fitted = False

    def fit(
        self, raw_confidences: list[float], empirical_accuracies: list[float]
    ) -> ConfidenceCalibrator:
        if not raw_confidences or len(raw_confidences) != len(empirical_accuracies):
            return self
        n = len(raw_confidences)
        mean_x = sum(raw_confidences) / n
        mean_y = sum(empirical_accuracies) / n
        var_x = sum((x - mean_x) ** 2 for x in raw_confidences)
        if var_x > 1e-6:
            cov_xy = sum(
                (x - mean_x) * (y - mean_y)
                for x, y in zip(raw_confidences, empirical_accuracies, strict=True)
            )
            self.slope = max(0.2, min(1.5, cov_xy / var_x))
            self.intercept = mean_y - self.slope * mean_x
        else:
            self.slope = 1.0
            self.intercept = mean_y - mean_x
        self.is_fitted = True
        return self

    def calibrate(self, raw_confidence: float) -> float:
        val = self.slope * raw_confidence + self.intercept
        return round(max(0.05, min(0.98, val)), 4)


# ---------------------------------------------------------------------------
# Compiler Implementation
# ---------------------------------------------------------------------------


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "compiled-project"


def _split_clauses(brief: str) -> list[str]:
    """Split a natural-language brief into meaningful requirement clauses."""
    normalized = brief.replace("\r\n", "\n").strip()
    if not normalized:
        return []
    # Split on newlines, bullet markers, semicolons, or sentence boundaries.
    raw_parts = re.split(r"(?:\n+|;\s+|(?<=[.!?])\s+)", normalized)
    clauses: list[str] = []
    for part in raw_parts:
        cleaned = re.sub(r"^[\-\*\u2022\d\.\)\s]+", "", part).strip()
        if len(cleaned) >= 4:
            clauses.append(cleaned)
    return clauses


def _detect_domain(lower: str) -> str:
    best_domain = "general"
    best_hits = 0
    for domain, keywords in _DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in lower)
        if hits > best_hits:
            best_hits = hits
            best_domain = domain
    return best_domain


def _classify_priority(clause_lower: str) -> tuple[RequirementPriority, bool]:
    """Return (priority, is_deferred) for a clause."""
    wont_markers = (
        "won't",
        "wont",
        "out of scope",
        "not in v1",
        "exclude",
        "do not build",
        "don't build",
        "defer",
        "phase 2",
        "post-mvp",
        "not required in v1",
    )
    if any(m in clause_lower for m in wont_markers):
        return RequirementPriority.WONT, True

    could_markers = ("could ", "nice to have", "optional", "stretch goal", "bonus")
    if any(m in clause_lower for m in could_markers):
        return RequirementPriority.COULD, False

    should_markers = ("should ", "ideally", "recommended", "prefer ")
    if any(m in clause_lower for m in should_markers):
        return RequirementPriority.SHOULD, False

    return RequirementPriority.MUST, False


def _classify_kind(clause_lower: str) -> tuple[RequirementKind, list[str]]:
    """Classify a clause as functional or non-functional and return matching tags."""
    matched_nfr_tags: list[str] = []
    for nfr_tag, indicators in _NFR_INDICATORS.items():
        if any(ind in clause_lower for ind in indicators):
            matched_nfr_tags.append(nfr_tag)

    # Check if clause is primarily non-functional.
    nfr_strong = (
        "latency",
        "uptime",
        "availability",
        "sla",
        "99.",
        "ms",
        "millisecond",
        "hipaa",
        "soc2",
        "soc 2",
        "gdpr",
        "pci",
        "wcag",
        "encrypt",
        "rbac",
        "rate limit",
        "audit log",
        "data residency",
        "budget",
        "must not use",
        "forbidden",
        "zero downtime",
        "failover",
        "backup",
        "retention",
    )
    if matched_nfr_tags and any(s in clause_lower for s in nfr_strong):
        return RequirementKind.NON_FUNCTIONAL, matched_nfr_tags
    if len(matched_nfr_tags) >= 2:
        return RequirementKind.NON_FUNCTIONAL, matched_nfr_tags
    return RequirementKind.FUNCTIONAL, matched_nfr_tags


def _extract_stack_constraints(lower: str) -> tuple[list[str], list[str]]:
    preferred: list[str] = []
    forbidden: list[str] = []

    for tech in _TECH_STACK_TOKENS:
        pattern = rf"\b{re.escape(tech)}\b"
        if not re.search(pattern, lower):
            continue
        # Check forbidden phrasing around the tech token.
        forbid_re = (
            rf"(?:no|not|never|avoid|forbid|forbidden|ban|without|must not use|do not use|don't use)"
            rf"\s+(?:any\s+)?{re.escape(tech)}\b"
        )
        prefer_re = (
            rf"(?:use|using|with|built on|build in|prefer|require|stack[:\s]+|on)"
            rf"\s+(?:a\s+)?{re.escape(tech)}\b"
        )
        if re.search(forbid_re, lower):
            forbidden.append(tech)
        if re.search(prefer_re, lower) or tech not in forbidden:
            preferred.append(tech)

    return list(dict.fromkeys(preferred)), list(dict.fromkeys(forbidden))


def _extract_constraints(lower: str) -> OperationalConstraints:
    preferred, forbidden = _extract_stack_constraints(lower)

    hosting = "unspecified"
    for target, label in (
        ("on-prem", "on-premises"),
        ("on premises", "on-premises"),
        ("air-gapped", "air-gapped"),
        ("aws", "aws"),
        ("ecs", "aws-ecs"),
        ("gcp", "gcp"),
        ("azure", "azure"),
        ("kubernetes", "kubernetes"),
        ("docker", "docker"),
        ("vercel", "vercel"),
        ("local", "local"),
    ):
        if target in lower:
            hosting = label
            break

    budget: float | None = None
    m_budget = re.search(
        r"(?:budget|under|max|<=?)\s*(?:of\s+)?\$\s*([\d,]+(?:\.\d+)?)\s*(?:/\s*mo|/\s*month|per\s+month|monthly)?",
        lower,
    )
    if not m_budget:
        m_budget = re.search(
            r"\$\s*([\d,]+(?:\.\d+)?)\s*(?:/\s*mo|/\s*month|per\s+month|monthly)", lower
        )
    if m_budget:
        budget = float(m_budget.group(1).replace(",", ""))
    elif "zero budget" in lower or "$0" in lower:
        budget = 0.0

    latency_ms: int | None = None
    m_ms = re.search(r"(\d+)\s*ms\b", lower)
    if m_ms:
        val = int(m_ms.group(1))
        if val > 0:
            latency_ms = val
    else:
        m_sec = re.search(r"(?:under|<|<=)\s*(\d+(?:\.\d+)?)\s*(?:s|sec|second|seconds)\b", lower)
        if m_sec:
            val = int(float(m_sec.group(1)) * 1000)
            if val > 0:
                latency_ms = val

    availability: float | None = None
    m_avail = re.search(r"(99(?:\.\d+)?)\s*%", lower)
    if m_avail:
        availability = float(m_avail.group(1))

    return OperationalConstraints(
        preferred_stack=preferred,
        forbidden_stack=forbidden,
        hosting_target=hosting,
        budget_usd_monthly=budget,
        latency_slo_ms=latency_ms,
        availability_slo_pct=availability,
    )


def _extract_security_compliance(lower: str) -> SecurityAndCompliance:
    sec_reqs: list[str] = []
    priv_reqs: list[str] = []
    frameworks: list[str] = []

    for token, canonical in _COMPLIANCE_MAP.items():
        if token in lower and canonical not in frameworks:
            frameworks.append(canonical)

    for marker, desc in (
        ("rbac", "Role-based access control (RBAC)"),
        ("sso", "Enterprise SSO authentication"),
        ("oauth", "OAuth2 authentication"),
        ("mfa", "Multi-factor authentication (MFA)"),
        ("encrypt", "Encryption at rest and in transit"),
        ("audit log", "Immutable audit logging"),
        ("rate limit", "API rate limiting"),
        ("https", "HTTPS/TLS enforced"),
    ):
        if marker in lower:
            sec_reqs.append(desc)

    for marker, desc in (
        ("gdpr", "GDPR data subject rights and consent"),
        ("ccpa", "CCPA privacy controls"),
        ("redact", "PII redaction in logs and exports"),
        ("anonymiz", "Data anonymization for analytics"),
        ("right to be forgotten", "User data deletion workflow"),
        ("consent", "Explicit user consent tracking"),
        ("privacy", "Privacy controls for sensitive data"),
    ):
        if marker in lower:
            priv_reqs.append(desc)

    residency = ""
    for region, label in (
        ("eu-only", "EU"),
        ("eu data residency", "EU"),
        ("european union", "EU"),
        ("us-only", "US"),
        ("us data residency", "US"),
    ):
        if region in lower:
            residency = label
            break

    a11y = "WCAG-2.1-AA"
    if "wcag 2.2" in lower or "wcag-2.2" in lower:
        a11y = "WCAG-2.2-AA"
    elif "wcag aaa" in lower or "wcag-2.1-aaa" in lower:
        a11y = "WCAG-2.1-AAA"

    return SecurityAndCompliance(
        security_requirements=list(dict.fromkeys(sec_reqs)),
        privacy_requirements=list(dict.fromkeys(priv_reqs)),
        accessibility_standard=a11y,
        compliance_frameworks=frameworks,
        data_residency=residency,
    )


def _extract_nl_contradictions(
    lower: str,
    constraints: OperationalConstraints,
    integrations: list[ExternalIntegration],
    security: SecurityAndCompliance,
) -> list[Contradiction]:
    """Detect natural-language contradictions beyond structural schema checks."""
    found: list[Contradiction] = []

    # 1. Air-gapped / no external APIs vs external cloud integrations.
    if (
        "air-gapped" in lower or "no external api" in lower or "fully offline" in lower
    ) and integrations:
        names = [i.name for i in integrations]
        found.append(
            Contradiction(
                code="OFFLINE_VS_EXTERNAL_INTEGRATIONS",
                description=(
                    f"Brief requires air-gapped/offline operation but also requests "
                    f"external integrations: {names}."
                ),
                severity=ContradictionSeverity.BLOCKING,
                status=ContradictionStatus.OPEN,
                related_ids=[i.id for i in integrations],
            )
        )

    # 2. Zero budget vs high availability / multi-region SLA.
    if (
        constraints.budget_usd_monthly is not None
        and constraints.budget_usd_monthly == 0.0
        and (
            (
                constraints.availability_slo_pct is not None
                and constraints.availability_slo_pct >= 99.9
            )
            or "multi-region" in lower
        )
    ):
        found.append(
            Contradiction(
                code="BUDGET_VS_HA_CONFLICT",
                description="Zero monthly budget ($0) conflicts with high-availability / multi-region SLA.",
                severity=ContradictionSeverity.BLOCKING,
                status=ContradictionStatus.OPEN,
            )
        )

    # 3. No authentication / public anonymous vs RBAC / HIPAA / strict access control.
    if ("no authentication" in lower or "no auth" in lower or "completely public" in lower) and (
        "rbac" in lower
        or "HIPAA" in security.compliance_frameworks
        or "SOC2" in security.compliance_frameworks
        or "role-based" in lower
    ):
        found.append(
            Contradiction(
                code="NO_AUTH_VS_ACCESS_CONTROL",
                description="Brief specifies no authentication while requiring RBAC or regulated compliance.",
                severity=ContradictionSeverity.BLOCKING,
                status=ContradictionStatus.OPEN,
            )
        )

    # 4. No database / stateless vs long-term data retention.
    if ("no database" in lower or "stateless only" in lower or "store no data" in lower) and (
        "retain" in lower or "retention" in lower or "audit log" in lower or "7 year" in lower
    ):
        found.append(
            Contradiction(
                code="STATELESS_VS_RETENTION",
                description="Brief requires stateless/no-database design while also requiring data retention.",
                severity=ContradictionSeverity.BLOCKING,
                status=ContradictionStatus.OPEN,
            )
        )

    # 5. Sub-100ms real-time vs batch-only overnight processing.
    if (
        constraints.latency_slo_ms is not None
        and constraints.latency_slo_ms <= 100
        and ("batch-only" in lower or "overnight batch" in lower)
    ):
        found.append(
            Contradiction(
                code="REALTIME_VS_BATCH_ONLY",
                description="Sub-100ms real-time latency SLO conflicts with batch-only processing.",
                severity=ContradictionSeverity.BLOCKING,
                status=ContradictionStatus.OPEN,
            )
        )

    return found


class NaturalLanguageRequirementsCompiler:
    """Compiles natural-language briefs into canonical ProjectContracts."""

    def __init__(self, calibrator: ConfidenceCalibrator | None = None) -> None:
        self.calibrator = calibrator or ConfidenceCalibrator()

    def compile(
        self,
        brief: str,
        *,
        project_name: str | None = None,
        slug: str | None = None,
        owner_team: str = "unassigned",
    ) -> CompilationResult:
        raw = (brief or "").strip()
        lower = raw.lower()
        clauses = _split_clauses(raw)
        word_count = len(re.findall(r"\w+", raw))

        # 1. Problem statement & naming
        domain = _detect_domain(lower)
        summary = clauses[0] if clauses else (raw or "Unspecified project brief")
        inferred_name = (
            project_name or " ".join(re.findall(r"[A-Za-z0-9]+", summary)[:5]) or "Untitled Project"
        )
        inferred_slug = slug or _slugify(inferred_name)

        success_metrics: list[str] = []
        for c in clauses:
            if any(
                k in c.lower()
                for k in ("kpi", "metric", "reduce ", "increase ", "achieve ", "target ", "%")
            ):
                success_metrics.append(c)

        problem = ProblemStatement(
            summary=summary,
            desired_outcome=clauses[-1] if len(clauses) > 1 else f"Deliver {inferred_name}",
            target_domain=domain,
            success_metrics=success_metrics[:5],
        )

        # 2. Roles & workflows (user journeys)
        users: list[UserRole] = []
        seen_roles: set[str] = set()
        for kw, (role_name, perms) in _ROLE_PATTERNS.items():
            if kw in lower and role_name not in seen_roles:
                seen_roles.add(role_name)
                users.append(UserRole(name=role_name, permissions=perms))
        if not users:
            users.append(UserRole(name="Operator", permissions=["operate_workflows"]))

        primary_role_id = users[0].id
        user_journeys: list[UserJourney] = []
        extracted_workflows: list[str] = []
        for kw, title, steps in _WORKFLOW_PATTERNS:
            if kw in lower:
                extracted_workflows.append(title)
                user_journeys.append(
                    UserJourney(
                        role_id=primary_role_id,
                        title=title,
                        steps=steps,
                        expected_outcome=f"{title} completes with verifiable state transition.",
                    )
                )

        # 3. Entities
        retention_days: int | None = None
        m_ret_days = re.search(r"retain(?:ed|ing)?\b[^.]{0,40}?\bfor\s+(\d+)\s*days?", lower)
        m_ret_years = re.search(r"retain(?:ed|ing)?\b[^.]{0,40}?\bfor\s+(\d+)\s*years?", lower)
        if m_ret_days:
            retention_days = int(m_ret_days.group(1))
        elif m_ret_years:
            retention_days = int(m_ret_years.group(1)) * 365

        data_entities: list[DataEntity] = []
        seen_entities: set[str] = set()
        for kw, (ent_name, sensitivity, desc) in _ENTITY_PATTERNS.items():
            if re.search(rf"\b{re.escape(kw)}s?\b", lower) and ent_name not in seen_entities:
                seen_entities.add(ent_name)
                data_entities.append(
                    DataEntity(
                        name=ent_name,
                        description=desc,
                        sensitivity=sensitivity,
                        retention_days=retention_days,
                    )
                )

        # 4. External integrations
        integrations: list[ExternalIntegration] = []
        seen_ints: set[str] = set()
        for kw, (int_name, provider, kind, auth) in _INTEGRATION_PATTERNS.items():
            if re.search(rf"\b{re.escape(kw)}\b", lower) and int_name not in seen_ints:
                seen_ints.add(int_name)
                integrations.append(
                    ExternalIntegration(
                        name=int_name,
                        provider=provider,
                        kind=kind,
                        auth_method=auth,
                        required="optional" not in lower,
                    )
                )

        # 5. Operational constraints & security/compliance
        constraints = _extract_constraints(lower)
        security = _extract_security_compliance(lower)

        # 6. Requirements & deferred items
        requirements: list[Requirement] = []
        deferred_scope: list[DeferredItem] = []
        for idx, clause in enumerate(clauses, start=1):
            c_lower = clause.lower()
            priority, is_deferred = _classify_priority(c_lower)
            if is_deferred:
                deferred_scope.append(
                    DeferredItem(
                        title=clause[:120],
                        reason="Explicitly marked out-of-scope or deferred in brief",
                        target_phase="post-mvp",
                    )
                )
            kind, tags = _classify_kind(c_lower)
            requirements.append(
                Requirement(
                    id=f"req-{idx:03d}",
                    kind=kind,
                    title=clause[:120],
                    description=clause,
                    priority=priority,
                    status=RequirementStatus.DEFERRED
                    if is_deferred
                    else RequirementStatus.PROPOSED,
                    tags=tags,
                )
            )

        # Synthesize explicit NFR requirements if constraints/security were detected but no NFR clause was tagged.
        has_nfr = any(r.kind == RequirementKind.NON_FUNCTIONAL for r in requirements)
        if not has_nfr and (
            constraints.latency_slo_ms
            or constraints.availability_slo_pct
            or security.compliance_frameworks
            or security.security_requirements
        ):
            nfr_parts: list[str] = []
            if constraints.latency_slo_ms:
                nfr_parts.append(f"latency <= {constraints.latency_slo_ms}ms")
            if constraints.availability_slo_pct:
                nfr_parts.append(f"availability >= {constraints.availability_slo_pct}%")
            if security.compliance_frameworks:
                nfr_parts.append("compliance: " + ", ".join(security.compliance_frameworks))
            if security.security_requirements:
                nfr_parts.append("security: " + ", ".join(security.security_requirements[:3]))
            requirements.append(
                Requirement(
                    id=f"req-{len(requirements) + 1:03d}",
                    kind=RequirementKind.NON_FUNCTIONAL,
                    title="Operational & Security Non-Functional Requirements",
                    description="; ".join(nfr_parts),
                    priority=RequirementPriority.MUST,
                    status=RequirementStatus.PROPOSED,
                    tags=["synthesized_nfr"],
                )
            )

        # 7. Acceptance criteria drafting (linked to requirement IDs)
        acceptance_criteria: list[AcceptanceCriterion] = []
        for req in requirements:
            if req.status == RequirementStatus.DEFERRED:
                continue
            if req.kind == RequirementKind.NON_FUNCTIONAL:
                method = (
                    "security_scan"
                    if any(t in req.tags for t in ("security", "privacy", "compliance"))
                    else "load_test"
                )
                evidence = (
                    ["security_report"] if method == "security_scan" else ["benchmark_report"]
                )
            else:
                method = "pytest"
                evidence = ["automated_test"]
            acceptance_criteria.append(
                AcceptanceCriterion(
                    requirement_ids=[req.id],
                    description=f"Verify: {req.title}",
                    required_evidence_types=evidence,
                    verification_method=method,
                )
            )

        # 8. Assumptions & uncertainties (unknowns)
        assumptions: list[Assumption] = []
        unknowns: list[UnknownItem] = []

        for clause in clauses:
            if any(m in clause.lower() for m in ("assume ", "assuming ", "assumption")):
                assumptions.append(Assumption(statement=clause, validated=False))

        if constraints.hosting_target == "unspecified":
            assumptions.append(
                Assumption(
                    statement="Default container-based deployment target assumed until confirmed."
                )
            )
            unknowns.append(
                UnknownItem(
                    question="What is the target hosting environment (e.g., AWS ECS, Kubernetes, on-prem)?",
                    blocking=False,
                )
            )

        vague_hits = [t for t in _VAGUE_TERMS if re.search(rf"\b{re.escape(t)}\b", lower)]
        if vague_hits:
            unknowns.append(
                UnknownItem(
                    question=f"Clarify ambiguous/vague terms in brief: {', '.join(vague_hits[:5])}.",
                    blocking=len(vague_hits) >= 2 or word_count < 15,
                )
            )

        if word_count < 15:
            unknowns.append(
                UnknownItem(
                    question="Brief is very short/incomplete; clarify core workflows, users, and constraints.",
                    blocking=True,
                )
            )

        if not data_entities:
            unknowns.append(
                UnknownItem(
                    question="No explicit domain data entities detected; confirm core data model.",
                    blocking=False,
                )
            )

        # 9. Contradictions (NL + structural)
        nl_contradictions = _extract_nl_contradictions(lower, constraints, integrations, security)

        contract = ProjectContract(
            slug=inferred_slug,
            name=inferred_name,
            owner_team=owner_team,
            problem=problem,
            users=users,
            user_journeys=user_journeys,
            requirements=requirements,
            data_entities=data_entities,
            integrations=integrations,
            constraints=constraints,
            security_compliance=security,
            acceptance_criteria=acceptance_criteria,
            assumptions=assumptions,
            unknowns=unknowns,
            contradictions=nl_contradictions,
            deferred_scope=deferred_scope,
            autonomy_boundary=AutonomyBoundary(level=AutonomyLevel.SUPERVISED),
        )

        # Run canonical validator & attach any structural contradictions.
        validation_report = validate_project_contract(contract, strict=False)
        structural_contradictions = detect_contradictions(contract)
        if structural_contradictions:
            existing_codes = {c.code for c in contract.contradictions}
            for sc in structural_contradictions:
                if sc.code not in existing_codes:
                    contract.contradictions.append(sc)

        # 10. Confidence estimation & calibration
        cat_conf = self._estimate_category_confidence(
            word_count=word_count,
            requirements=requirements,
            data_entities=data_entities,
            integrations=integrations,
            workflows=extracted_workflows,
            constraints=constraints,
            vague_hits=vague_hits,
            contradiction_count=len(contract.contradictions),
        )
        raw_overall = sum(cat_conf.values()) / max(len(cat_conf), 1)
        # Penalize overall confidence for blocking unknowns and contradictions.
        blocking_unknowns = sum(1 for u in unknowns if u.blocking)
        raw_overall = max(
            0.10,
            min(0.95, raw_overall - 0.10 * blocking_unknowns - 0.12 * len(contract.contradictions)),
        )
        overall = (
            self.calibrator.calibrate(raw_overall)
            if self.calibrator.is_fitted
            else round(raw_overall, 4)
        )

        rationale: list[str] = []
        if word_count < 15:
            rationale.append("Low word count reduces extraction certainty.")
        if vague_hits:
            rationale.append(f"Ambiguous terms detected: {', '.join(vague_hits[:4])}.")
        if contract.contradictions:
            rationale.append(f"{len(contract.contradictions)} contradiction(s) detected.")
        if not rationale:
            rationale.append("Brief contains clear, structured requirements and constraints.")

        confidence = ExtractionConfidence(
            overall=overall,
            raw_overall=round(raw_overall, 4),
            by_category=cat_conf,
            calibrated=self.calibrator.is_fitted,
            rationale=rationale,
        )

        return CompilationResult(
            contract=contract,
            confidence=confidence,
            validation_report=validation_report,
            extracted_workflows=extracted_workflows,
            brief_signals={
                "word_count": word_count,
                "clause_count": len(clauses),
                "vague_terms": vague_hits,
                "contradiction_count": len(contract.contradictions),
                "blocking_unknowns": blocking_unknowns,
            },
        )

    @staticmethod
    def _estimate_category_confidence(
        *,
        word_count: int,
        requirements: list[Requirement],
        data_entities: list[DataEntity],
        integrations: list[ExternalIntegration],
        workflows: list[str],
        constraints: OperationalConstraints,
        vague_hits: list[str],
        contradiction_count: int,
    ) -> dict[str, float]:
        length_factor = min(1.0, word_count / 35.0)
        vague_penalty = min(0.35, 0.08 * len(vague_hits))
        contra_penalty = min(0.40, 0.15 * contradiction_count)

        func_count = sum(1 for r in requirements if r.kind == RequirementKind.FUNCTIONAL)
        nfr_count = sum(1 for r in requirements if r.kind == RequirementKind.NON_FUNCTIONAL)

        def _clamp(v: float) -> float:
            return round(max(0.10, min(0.95, v)), 4)

        return {
            "functional": _clamp(
                0.45 + 0.35 * length_factor + (0.10 if func_count >= 2 else 0.0) - vague_penalty
            ),
            "non_functional": _clamp(
                0.40 + (0.35 if nfr_count > 0 else 0.0) + 0.15 * length_factor - vague_penalty
            ),
            "entities": _clamp(0.40 + min(0.45, 0.15 * len(data_entities))),
            "workflows": _clamp(0.35 + min(0.50, 0.20 * len(workflows))),
            "integrations": _clamp(0.50 + min(0.40, 0.15 * len(integrations))),
            "constraints": _clamp(
                0.45
                + (0.15 if constraints.preferred_stack else 0.0)
                + (0.15 if constraints.latency_slo_ms or constraints.availability_slo_pct else 0.0)
                - contra_penalty
            ),
        }


def compile_requirements_brief(
    brief: str,
    *,
    project_name: str | None = None,
    slug: str | None = None,
    owner_team: str = "unassigned",
    calibrator: ConfidenceCalibrator | None = None,
) -> CompilationResult:
    """Convenience function to compile a natural-language brief into a ProjectContract."""
    compiler = NaturalLanguageRequirementsCompiler(calibrator=calibrator)
    return compiler.compile(brief, project_name=project_name, slug=slug, owner_team=owner_team)


# ---------------------------------------------------------------------------
# Benchmark Evaluation & Calibration
# ---------------------------------------------------------------------------


def _compute_type_metrics(req_type: str, tp: int, fp: int, fn: int) -> TypeMetrics:
    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return TypeMetrics(
        requirement_type=req_type,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
    )


def evaluate_compiler_benchmark(
    examples: list[BenchmarkExample],
    compiler: NaturalLanguageRequirementsCompiler | None = None,
    *,
    fit_calibrator: bool = False,
) -> BenchmarkReport:
    """Evaluate precision, recall, F1 by requirement type, and confidence calibration."""
    comp = compiler or NaturalLanguageRequirementsCompiler()

    counts: dict[str, list[int]] = {
        "functional": [0, 0, 0],  # tp, fp, fn
        "non_functional": [0, 0, 0],
        "entity": [0, 0, 0],
        "integration": [0, 0, 0],
    }
    raw_confs: list[float] = []
    emp_accs: list[float] = []

    contra_expected = 0
    contra_detected = 0
    ambig_expected = 0
    ambig_detected = 0

    for ex in examples:
        res = comp.compile(ex.brief)
        c = res.contract

        func_text = " ".join(
            r.description.lower() for r in c.requirements if r.kind == RequirementKind.FUNCTIONAL
        )
        nfr_text = " ".join(
            r.description.lower()
            for r in c.requirements
            if r.kind == RequirementKind.NON_FUNCTIONAL
        )
        ent_names = {e.name.lower() for e in c.data_entities}
        int_names = {i.name.lower() for i in c.integrations}

        ex_tp = 0
        ex_total = 0

        # Functional keywords
        for kw in ex.expected_functional_keywords:
            ex_total += 1
            if kw.lower() in func_text:
                counts["functional"][0] += 1
                ex_tp += 1
            else:
                counts["functional"][2] += 1

        # NFR keywords
        for kw in ex.expected_nfr_keywords:
            ex_total += 1
            if kw.lower() in nfr_text:
                counts["non_functional"][0] += 1
                ex_tp += 1
            else:
                counts["non_functional"][2] += 1

        # Entities
        expected_ents = {e.lower() for e in ex.expected_entities}
        for e in expected_ents:
            ex_total += 1
            if e in ent_names:
                counts["entity"][0] += 1
                ex_tp += 1
            else:
                counts["entity"][2] += 1
        for _e in ent_names - expected_ents:
            if expected_ents:
                counts["entity"][1] += 1

        # Integrations
        expected_ints = {i.lower() for i in ex.expected_integrations}
        for i in expected_ints:
            ex_total += 1
            if i in int_names:
                counts["integration"][0] += 1
                ex_tp += 1
            else:
                counts["integration"][2] += 1
        for _i in int_names - expected_ints:
            if expected_ints:
                counts["integration"][1] += 1

        # Contradiction & ambiguity tracking
        if ex.expect_contradiction:
            contra_expected += 1
            if len(c.contradictions) > 0:
                contra_detected += 1
        if ex.expect_ambiguous:
            ambig_expected += 1
            if len(c.unknowns) > 0:
                ambig_detected += 1

        emp_acc = (
            (ex_tp / ex_total)
            if ex_total > 0
            else (1.0 if (not ex.expect_ambiguous or len(c.unknowns) > 0) else 0.0)
        )
        raw_confs.append(res.confidence.raw_overall)
        emp_accs.append(emp_acc)

    if fit_calibrator:
        comp.calibrator.fit(raw_confs, emp_accs)

    calibrated_confs = [
        comp.calibrator.calibrate(rc) if comp.calibrator.is_fitted else rc for rc in raw_confs
    ]

    # Expected Calibration Error (ECE) over 5 bins.
    ece = 0.0
    n = max(len(examples), 1)
    for b in range(5):
        lo, hi = b * 0.2, (b + 1) * 0.2
        idxs = [
            i for i, cf in enumerate(calibrated_confs) if lo <= cf < hi or (b == 4 and cf == 1.0)
        ]
        if idxs:
            avg_conf = sum(calibrated_confs[i] for i in idxs) / len(idxs)
            avg_acc = sum(emp_accs[i] for i in idxs) / len(idxs)
            ece += (len(idxs) / n) * abs(avg_conf - avg_acc)

    metrics_by_type = {
        t: _compute_type_metrics(t, tp, fp, fn) for t, (tp, fp, fn) in counts.items()
    }
    macro_p = sum(m.precision for m in metrics_by_type.values()) / len(metrics_by_type)
    macro_r = sum(m.recall for m in metrics_by_type.values()) / len(metrics_by_type)
    macro_f1 = sum(m.f1 for m in metrics_by_type.values()) / len(metrics_by_type)

    return BenchmarkReport(
        total_examples=len(examples),
        metrics_by_type=metrics_by_type,
        macro_precision=round(macro_p, 4),
        macro_recall=round(macro_r, 4),
        macro_f1=round(macro_f1, 4),
        mean_confidence=round(sum(calibrated_confs) / n, 4),
        calibration_ece=round(ece, 4),
        contradiction_detection_rate=round(contra_detected / contra_expected, 4)
        if contra_expected
        else 1.0,
        ambiguity_detection_rate=round(ambig_detected / ambig_expected, 4)
        if ambig_expected
        else 1.0,
    )
