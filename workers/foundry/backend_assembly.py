"""PR 13.4 — Backend assembly: generate or integrate APIs, services, domain logic, and background jobs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Sequence

from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.foundry.reuse_first_assembly import (
    DEFAULT_L3_VERIFIED_CAPABILITIES,
    ReuseAssemblyResult,
    assemble_reuse_first,
)

DEFAULT_ERROR_CODES: tuple[str, ...] = (
    "VALIDATION_ERROR",
    "UNAUTHORIZED",
    "FORBIDDEN",
    "NOT_FOUND",
    "INTERNAL_ERROR",
)


@dataclass(frozen=True)
class ApiContract:
    """Typed request/response contract for an API endpoint."""

    request_schema: str
    response_schema: str
    status_codes: tuple[int, ...] = (200, 400, 401, 403, 500)


@dataclass(frozen=True)
class AuthPolicy:
    """Authorization policy for an API endpoint."""

    require_auth: bool = True
    required_roles: tuple[str, ...] = ("user",)


@dataclass(frozen=True)
class ApiEndpointSpec:
    """Assembled API endpoint specification."""

    name: str
    method: str
    path: str
    contract: ApiContract
    auth: AuthPolicy
    error_codes: tuple[str, ...] = DEFAULT_ERROR_CODES
    reused_capability: str | None = None


@dataclass(frozen=True)
class ServiceSpec:
    """Assembled backend service specification."""

    name: str
    domain_model: str
    dependencies: tuple[str, ...] = ()
    reused_capability: str | None = None
    error_handling: str = "structured_exception_boundary"


@dataclass(frozen=True)
class DomainLogicSpec:
    """Assembled domain logic specification."""

    name: str
    entities: tuple[str, ...]
    invariants: tuple[str, ...] = ()
    reused_capability: str | None = None


@dataclass(frozen=True)
class BackgroundJobSpec:
    """Assembled background job specification."""

    name: str
    trigger: str
    payload_schema: str
    max_retries: int = 3
    dead_letter_queue: bool = True
    reused_capability: str | None = None


@dataclass(frozen=True)
class BackendAssemblyResult:
    """Complete backend assembly output for PR 13.4."""

    project_name: str
    reuse_result: ReuseAssemblyResult
    apis: tuple[ApiEndpointSpec, ...]
    services: tuple[ServiceSpec, ...]
    domain_logic: tuple[DomainLogicSpec, ...]
    background_jobs: tuple[BackgroundJobSpec, ...]
    contracts_present: bool
    authorization_present: bool
    error_handling_present: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize the backend assembly result to a plain dictionary."""
        return {
            "project_name": self.project_name,
            "reuse_result": self.reuse_result.to_dict(),
            "apis": [asdict(api) for api in self.apis],
            "services": [asdict(svc) for svc in self.services],
            "domain_logic": [asdict(dom) for dom in self.domain_logic],
            "background_jobs": [asdict(job) for job in self.background_jobs],
            "contracts_present": self.contracts_present,
            "authorization_present": self.authorization_present,
            "error_handling_present": self.error_handling_present,
        }


def assemble_backend(
    project_name: str,
    required_capabilities: Sequence[str] | None = None,
    *,
    capabilities: Sequence[dict[str, Any]] = DEFAULT_L3_VERIFIED_CAPABILITIES,
) -> BackendAssemblyResult:
    """Assemble backend APIs, services, domain logic, and background jobs.

    Reuses L3-verified ENVIOR capabilities first via ``assemble_reuse_first``
    and attaches explicit contracts, authorization policies, and error handling.
    """
    validate_project_name(project_name)
    reqs = tuple(
        required_capabilities
        if required_capabilities is not None
        else (
            "instructor-api-subsystem",
            "instructor-data-models",
            "stripe-python-api-subsystem",
            "resend-python-container-blueprint",
        )
    )
    reuse_result = assemble_reuse_first(
        project_name=project_name,
        candidates=list(capabilities),
    )
    selected = {d.capability_name for d in reuse_result.selected_components}

    apis = (
        ApiEndpointSpec(
            name=validate_identifier("health_check"),
            method="GET",
            path="/api/v1/health",
            contract=ApiContract(request_schema="EmptyRequest", response_schema="HealthResponse"),
            auth=AuthPolicy(require_auth=False, required_roles=()),
            reused_capability="instructor-api-subsystem" if "instructor-api-subsystem" in selected else None,
        ),
        ApiEndpointSpec(
            name=validate_identifier("billing_checkout"),
            method="POST",
            path="/api/v1/billing/checkout",
            contract=ApiContract(request_schema="CheckoutRequest", response_schema="CheckoutResponse"),
            auth=AuthPolicy(require_auth=True, required_roles=("user", "admin")),
            reused_capability="stripe-python-api-subsystem" if "stripe-python-api-subsystem" in selected else None,
        ),
    )

    services = (
        ServiceSpec(
            name=validate_identifier("billing_service"),
            domain_model="BillingAccount",
            dependencies=("stripe-python-api-subsystem",) if "stripe-python-api-subsystem" in selected else (),
            reused_capability="stripe-python-api-subsystem" if "stripe-python-api-subsystem" in selected else None,
        ),
        ServiceSpec(
            name=validate_identifier("notification_service"),
            domain_model="NotificationMessage",
            dependencies=("resend-python-container-blueprint",) if "resend-python-container-blueprint" in selected else (),
            reused_capability="resend-python-container-blueprint" if "resend-python-container-blueprint" in selected else None,
        ),
    )

    domain_logic = (
        DomainLogicSpec(
            name=validate_identifier("core_domain"),
            entities=("User", "BillingAccount", "NotificationMessage"),
            invariants=("non_empty_id", "valid_email_format", "non_negative_amount"),
            reused_capability="instructor-data-models" if "instructor-data-models" in selected else None,
        ),
    )

    background_jobs = (
        BackgroundJobSpec(
            name=validate_identifier("send_transactional_email"),
            trigger="event:user.registered",
            payload_schema="EmailJobPayload",
            max_retries=3,
            dead_letter_queue=True,
            reused_capability="resend-python-container-blueprint" if "resend-python-container-blueprint" in selected else None,
        ),
    )

    contracts_present = all(
        bool(api.contract.request_schema and api.contract.response_schema) for api in apis
    ) and all(bool(job.payload_schema) for job in background_jobs)
    authorization_present = all(isinstance(api.auth, AuthPolicy) for api in apis)
    error_handling_present = all(bool(api.error_codes) for api in apis) and all(
        job.max_retries >= 1 and job.dead_letter_queue for job in background_jobs
    )

    return BackendAssemblyResult(
        project_name=project_name,
        reuse_result=reuse_result,
        apis=apis,
        services=services,
        domain_logic=domain_logic,
        background_jobs=background_jobs,
        contracts_present=contracts_present,
        authorization_present=authorization_present,
        error_handling_present=error_handling_present,
    )
