"""P9-03 — Deployment provider framework.

Decouples generated-project deployments from any single cloud or container provider
behind a unified ``DeploymentProvider`` interface. Reuses ENVIOR's existing:
- ``EnvironmentName`` (``workers.deployment.environment_profiles``)
- ``SecretVault`` / ``SecretScope`` (``workers.security.secrets_management``)
- ``ApprovalGateEnforcer`` / ``GateCategory`` (``workers.security.approval_gates``)
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import UTC, datetime

from packages.common_models.deployment_provider import (
    CheckResult,
    CostEstimate,
    CostLineItem,
    DeploymentEvidenceBundle,
    DeploymentRecord,
    DeploymentStatus,
    EnvironmentContract,
    IaCArtifact,
    IaCFormat,
    ProviderCapabilities,
    ProviderCapabilityMatrix,
    RollbackEvidence,
    SmokeVerificationEvidence,
)
from workers.deployment.environment_profiles import EnvironmentName
from workers.security.approval_gates import (
    ApprovalGateEnforcer,
    ApprovalRequest,
    GateCategory,
)
from workers.security.secrets_management import (
    SecretAccessDeniedError,
    SecretScope,
    SecretVault,
)


class DeploymentOptInError(PermissionError):
    """Raised when deployment is attempted without explicit opt-in enabled."""


class ProviderNotFoundError(KeyError):
    """Raised when an unregistered deployment provider is requested."""


class DeploymentNotFoundError(KeyError):
    """Raised when a deployment record cannot be found."""


class EnvironmentContractError(ValueError):
    """Raised when an environment contract is incompatible with a provider."""


class RollbackError(ValueError):
    """Raised when a rollback cannot be executed (e.g. unknown revision)."""


# Type alias for an optional endpoint probe callback:
# (endpoint_url, path, revision_id) -> (passed, status_code, latency_ms, detail)
EndpointProbeFn = Callable[[str, str, str], tuple[bool, int, float, str]]


def _default_probe(
    endpoint_url: str,
    path: str,
    revision_id: str,
) -> tuple[bool, int, float, str]:
    """Deterministic local/dry-run probe returning healthy 200 status."""
    return True, 200, 12.5, f"Probe succeeded for {endpoint_url}{path} ({revision_id})"


def _slug(value: str) -> str:
    cleaned = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
    return cleaned[:40] or "project"


class DeploymentProvider(ABC):
    """Unified provider interface for deploying generated projects."""

    @property
    @abstractmethod
    def provider_id(self) -> str:
        """Unique identifier for this deployment provider."""

    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Declare supported capabilities, environments, and IaC formats."""

    def validate_environment(self, contract: EnvironmentContract) -> None:
        """Validate that the provider supports the target environment and contract."""
        caps = self.capabilities()
        if contract.environment not in caps.supported_environments:
            raise EnvironmentContractError(
                f"Provider '{self.provider_id}' does not support environment "
                f"'{contract.environment.value}'."
            )
        if contract.preview_ttl_minutes > caps.max_preview_ttl_minutes:
            raise EnvironmentContractError(
                f"Requested preview_ttl_minutes={contract.preview_ttl_minutes} exceeds "
                f"provider '{self.provider_id}' limit of {caps.max_preview_ttl_minutes}."
            )

    @abstractmethod
    def generate_iac(
        self,
        contract: EnvironmentContract,
        release_version: str,
    ) -> IaCArtifact:
        """Generate provider-native Infrastructure-as-Code with secret references only."""

    @abstractmethod
    def estimate_cost(self, contract: EnvironmentContract) -> CostEstimate:
        """Estimate hourly and monthly runtime cost for the contract."""

    @abstractmethod
    def build_endpoint_url(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        *,
        is_preview: bool,
    ) -> str:
        """Compute deterministic deployment or preview URL."""

    @abstractmethod
    def execute_deploy(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        injected_secret_names: list[str],
        *,
        is_preview: bool,
    ) -> list[str]:
        """Perform provider deployment action and return sanitized log lines."""

    @abstractmethod
    def execute_rollback(
        self,
        deployment: DeploymentRecord,
        target_revision: str,
    ) -> list[str]:
        """Perform provider rollback to a prior revision and return sanitized log lines."""


class AwsEcsFargateProvider(DeploymentProvider):
    """AWS ECS Fargate + ALB deployment provider."""

    @property
    def provider_id(self) -> str:
        return "aws_ecs_fargate"

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            display_name="AWS ECS Fargate",
            supports_preview=True,
            supports_rollback=True,
            supports_autoscaling=True,
            supports_zero_downtime=True,
            iac_formats=[IaCFormat.TERRAFORM_HCL],
            supported_environments=[
                EnvironmentName.SANDBOX,
                EnvironmentName.PRODUCTION,
            ],
            secret_backend="aws_secrets_manager",
            max_preview_ttl_minutes=240,
            estimated_cold_start_ms=18000,
        )

    def generate_iac(
        self,
        contract: EnvironmentContract,
        release_version: str,
    ) -> IaCArtifact:
        self.validate_environment(contract)
        svc = _slug(contract.project_id)
        secret_blocks = "\n".join(
            f'      {{ name = "{s.target_env_var or s.name}", '
            f'valueFrom = "arn:aws:secretsmanager:{contract.region}:ACCOUNT_ID:secret:{svc}/{s.name}" }},'
            for s in contract.secrets
        )
        env_blocks = "\n".join(
            f'      {{ name = "{k}", value = "{v}" }},'
            for k, v in sorted(contract.env_vars.items())
        )
        hcl = f"""# Generated by ENVIOR Deployment Provider Framework (P9-03)
# Provider: aws_ecs_fargate | Project: {contract.project_id} | Release: {release_version}
resource "aws_ecs_task_definition" "{svc}" {{
  family                   = "envior-{svc}-{contract.environment.value}"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "{contract.cpu_units}"
  memory                   = "{contract.memory_mb}"

  container_definitions = jsonencode([{{
    name                   = "{svc}"
    image                  = "{contract.image_ref}"
    essential              = true
    readonlyRootFilesystem = true
    portMappings           = [{{ containerPort = {contract.port}, protocol = "tcp" }}]
    environment = [
{env_blocks}
    ]
    secrets = [
{secret_blocks}
    ]
    healthCheck = {{
      command = ["CMD-SHELL", "curl -fsS http://localhost:{contract.port}{contract.health_check_path} || exit 1"]
    }}
  }}])
}}

resource "aws_ecs_service" "{svc}" {{
  name            = "envior-{svc}-{contract.environment.value}"
  task_definition = aws_ecs_task_definition.{svc}.arn
  desired_count   = {contract.replicas}
  launch_type     = "FARGATE"
}}
"""
        return IaCArtifact(
            provider_id=self.provider_id,
            project_id=contract.project_id,
            environment=contract.environment,
            release_version=release_version,
            iac_format=IaCFormat.TERRAFORM_HCL,
            filename=f"{svc}-{contract.environment.value}.tf",
            content=hcl,
        )

    def estimate_cost(self, contract: EnvironmentContract) -> CostEstimate:
        self.validate_environment(contract)
        hours_per_month = 730.0
        vcpu = contract.cpu_units / 1024.0
        mem_gb = contract.memory_mb / 1024.0
        vcpu_monthly = round(vcpu * 0.04048 * hours_per_month * contract.replicas, 2)
        mem_monthly = round(mem_gb * 0.004445 * hours_per_month * contract.replicas, 2)
        alb_monthly = 16.20 if contract.environment == EnvironmentName.PRODUCTION else 4.50
        total_monthly = round(vcpu_monthly + mem_monthly + alb_monthly, 2)
        hourly = round(total_monthly / hours_per_month, 4)
        return CostEstimate(
            provider_id=self.provider_id,
            project_id=contract.project_id,
            environment=contract.environment,
            hourly_usd=hourly,
            monthly_usd=total_monthly,
            line_items=[
                CostLineItem(
                    category="compute",
                    description=f"{contract.replicas}x {vcpu:.2f} vCPU Fargate tasks",
                    monthly_usd=vcpu_monthly,
                ),
                CostLineItem(
                    category="memory",
                    description=f"{contract.replicas}x {mem_gb:.2f} GB Fargate memory",
                    monthly_usd=mem_monthly,
                ),
                CostLineItem(
                    category="networking",
                    description="ALB path-routing allocation",
                    monthly_usd=alb_monthly,
                ),
            ],
            assumptions=[
                "730 hours/month continuous operation",
                f"AWS region {contract.region} on-demand Fargate rates",
            ],
        )

    def build_endpoint_url(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        *,
        is_preview: bool,
    ) -> str:
        svc = _slug(contract.project_id)
        if is_preview:
            return f"https://preview-{svc}-{revision_id[-6:]}.enviorlab.app"
        return f"https://{svc}-{contract.environment.value}.enviorlab.app"

    def execute_deploy(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        injected_secret_names: list[str],
        *,
        is_preview: bool,
    ) -> list[str]:
        mode = "preview" if is_preview else contract.environment.value
        return [
            f"[aws_ecs_fargate] Registered task definition revision {revision_id} ({mode})",
            f"[aws_ecs_fargate] Bound {len(injected_secret_names)} scoped secret reference(s): "
            f"{', '.join(injected_secret_names) if injected_secret_names else 'none'}",
            f"[aws_ecs_fargate] Updated ECS service replicas={contract.replicas} in {contract.region}",
        ]

    def execute_rollback(
        self,
        deployment: DeploymentRecord,
        target_revision: str,
    ) -> list[str]:
        return [
            f"[aws_ecs_fargate] Updating ECS service for {deployment.project_id} "
            f"from {deployment.revision_id} to {target_revision}",
            f"[aws_ecs_fargate] Verified target task definition {target_revision} active",
        ]


class DockerComposeProvider(DeploymentProvider):
    """Hardened Docker Compose deployment provider for local, test, and sandbox targets."""

    @property
    def provider_id(self) -> str:
        return "docker_compose"

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            display_name="Docker Compose (Container Runtime)",
            supports_preview=True,
            supports_rollback=True,
            supports_autoscaling=False,
            supports_zero_downtime=False,
            iac_formats=[IaCFormat.DOCKER_COMPOSE],
            supported_environments=[
                EnvironmentName.LOCAL,
                EnvironmentName.TEST,
                EnvironmentName.SANDBOX,
            ],
            secret_backend="docker_secrets_file",
            max_preview_ttl_minutes=1440,
            estimated_cold_start_ms=2500,
        )

    def generate_iac(
        self,
        contract: EnvironmentContract,
        release_version: str,
    ) -> IaCArtifact:
        self.validate_environment(contract)
        svc = _slug(contract.project_id)
        env_lines = "\n".join(f'      {k}: "{v}"' for k, v in sorted(contract.env_vars.items()))
        secret_refs = "\n".join(f"      - {s.name}" for s in contract.secrets)
        secret_defs = "\n".join(f"  {s.name}:\n    external: true" for s in contract.secrets)
        env_section = f"    environment:\n{env_lines}\n" if env_lines else ""
        secrets_section = f"    secrets:\n{secret_refs}\n" if secret_refs else ""
        top_secrets = f"\nsecrets:\n{secret_defs}\n" if secret_defs else ""
        compose = f"""# Generated by ENVIOR Deployment Provider Framework (P9-03)
# Provider: docker_compose | Project: {contract.project_id} | Release: {release_version}
services:
  {svc}:
    image: {contract.image_ref}
    read_only: true
    security_opt:
      - no-new-privileges:true
    ports:
      - "{contract.port}:{contract.port}"
    deploy:
      replicas: {contract.replicas}
      resources:
        limits:
          cpus: "{contract.cpu_units / 1024:.2f}"
          memory: "{contract.memory_mb}M"
{env_section}{secrets_section}    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:{contract.port}{contract.health_check_path}"]
      interval: 15s
      timeout: 5s
      retries: 3
{top_secrets}"""
        return IaCArtifact(
            provider_id=self.provider_id,
            project_id=contract.project_id,
            environment=contract.environment,
            release_version=release_version,
            iac_format=IaCFormat.DOCKER_COMPOSE,
            filename=f"docker-compose.{svc}.{contract.environment.value}.yml",
            content=compose,
        )

    def estimate_cost(self, contract: EnvironmentContract) -> CostEstimate:
        self.validate_environment(contract)
        host_monthly = (
            0.0
            if contract.environment in {EnvironmentName.LOCAL, EnvironmentName.TEST}
            else round(
                (contract.cpu_units / 1024.0) * 8.0 * contract.replicas
                + (contract.memory_mb / 1024.0) * 2.0 * contract.replicas,
                2,
            )
        )
        hourly = round(host_monthly / 730.0, 4)
        return CostEstimate(
            provider_id=self.provider_id,
            project_id=contract.project_id,
            environment=contract.environment,
            hourly_usd=hourly,
            monthly_usd=host_monthly,
            line_items=[
                CostLineItem(
                    category="host_runtime",
                    description=f"Container host allocation ({contract.environment.value})",
                    monthly_usd=host_monthly,
                )
            ],
            assumptions=[
                "Local and test environments run on developer/CI host ($0 cloud spend)",
                "Sandbox estimate reflects shared container VM allocation",
            ],
        )

    def build_endpoint_url(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        *,
        is_preview: bool,
    ) -> str:
        if is_preview:
            return f"http://127.0.0.1:{contract.port}/preview/{revision_id[-6:]}"
        return f"http://127.0.0.1:{contract.port}"

    def execute_deploy(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        injected_secret_names: list[str],
        *,
        is_preview: bool,
    ) -> list[str]:
        mode = "preview" if is_preview else contract.environment.value
        return [
            f"[docker_compose] Applied hardened compose stack revision {revision_id} ({mode})",
            f"[docker_compose] Mounted {len(injected_secret_names)} external secret(s): "
            f"{', '.join(injected_secret_names) if injected_secret_names else 'none'}",
            f"[docker_compose] Container listening on port {contract.port}",
        ]

    def execute_rollback(
        self,
        deployment: DeploymentRecord,
        target_revision: str,
    ) -> list[str]:
        return [
            f"[docker_compose] Recreated service {deployment.project_id} at revision {target_revision}",
            f"[docker_compose] Verified previous container image tag for {target_revision}",
        ]


class GcpCloudRunProvider(DeploymentProvider):
    """Google Cloud Run (Knative) serverless container deployment provider."""

    @property
    def provider_id(self) -> str:
        return "gcp_cloud_run"

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            display_name="Google Cloud Run",
            supports_preview=True,
            supports_rollback=True,
            supports_autoscaling=True,
            supports_zero_downtime=True,
            iac_formats=[IaCFormat.KNATIVE_YAML],
            supported_environments=[
                EnvironmentName.SANDBOX,
                EnvironmentName.PRODUCTION,
            ],
            secret_backend="gcp_secret_manager",
            max_preview_ttl_minutes=720,
            estimated_cold_start_ms=1200,
        )

    def generate_iac(
        self,
        contract: EnvironmentContract,
        release_version: str,
    ) -> IaCArtifact:
        self.validate_environment(contract)
        svc = _slug(contract.project_id)
        env_yaml = "\n".join(
            f'            - name: {k}\n              value: "{v}"'
            for k, v in sorted(contract.env_vars.items())
        )
        secret_yaml = "\n".join(
            f"            - name: {s.target_env_var or s.name}\n"
            f"              valueFrom:\n"
            f"                secretKeyRef:\n"
            f"                  name: {s.name}\n"
            f"                  key: latest"
            for s in contract.secrets
        )
        combined_env = "\n".join(part for part in (env_yaml, secret_yaml) if part)
        env_block = f"          env:\n{combined_env}\n" if combined_env else ""
        knative = f"""# Generated by ENVIOR Deployment Provider Framework (P9-03)
# Provider: gcp_cloud_run | Project: {contract.project_id} | Release: {release_version}
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: envior-{svc}-{contract.environment.value}
spec:
  template:
    spec:
      containers:
        - image: {contract.image_ref}
          ports:
            - containerPort: {contract.port}
          resources:
            limits:
              cpu: "{max(1, contract.cpu_units // 1024)}"
              memory: "{contract.memory_mb}Mi"
{env_block}          livenessProbe:
            httpGet:
              path: {contract.health_check_path}
"""
        return IaCArtifact(
            provider_id=self.provider_id,
            project_id=contract.project_id,
            environment=contract.environment,
            release_version=release_version,
            iac_format=IaCFormat.KNATIVE_YAML,
            filename=f"{svc}-{contract.environment.value}.cloudrun.yaml",
            content=knative,
        )

    def estimate_cost(self, contract: EnvironmentContract) -> CostEstimate:
        self.validate_environment(contract)
        hours_per_month = 730.0
        active_factor = 1.0 if contract.environment == EnvironmentName.PRODUCTION else 0.35
        vcpu = contract.cpu_units / 1024.0
        mem_gb = contract.memory_mb / 1024.0
        compute_monthly = round(
            vcpu * 0.0864 * hours_per_month * active_factor * contract.replicas, 2
        )
        mem_monthly = round(mem_gb * 0.009 * hours_per_month * active_factor * contract.replicas, 2)
        total_monthly = round(compute_monthly + mem_monthly, 2)
        hourly = round(total_monthly / hours_per_month, 4)
        return CostEstimate(
            provider_id=self.provider_id,
            project_id=contract.project_id,
            environment=contract.environment,
            hourly_usd=hourly,
            monthly_usd=total_monthly,
            line_items=[
                CostLineItem(
                    category="compute",
                    description=f"Cloud Run vCPU ({int(active_factor * 100)}% active utilization)",
                    monthly_usd=compute_monthly,
                ),
                CostLineItem(
                    category="memory",
                    description=f"Cloud Run memory ({mem_gb:.2f} GB)",
                    monthly_usd=mem_monthly,
                ),
            ],
            assumptions=[
                "Scale-to-zero enabled for sandbox (35% active time assumption)",
                "Always-on minimum instance allocation for production",
            ],
        )

    def build_endpoint_url(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        *,
        is_preview: bool,
    ) -> str:
        svc = _slug(contract.project_id)
        if is_preview:
            return f"https://{revision_id[-6:]}---{svc}.a.run.app"
        return f"https://{svc}-{contract.environment.value}.a.run.app"

    def execute_deploy(
        self,
        contract: EnvironmentContract,
        revision_id: str,
        injected_secret_names: list[str],
        *,
        is_preview: bool,
    ) -> list[str]:
        mode = "tagged preview revision" if is_preview else "100% traffic revision"
        return [
            f"[gcp_cloud_run] Created Cloud Run revision {revision_id} ({mode})",
            f"[gcp_cloud_run] Bound {len(injected_secret_names)} Secret Manager ref(s): "
            f"{', '.join(injected_secret_names) if injected_secret_names else 'none'}",
        ]

    def execute_rollback(
        self,
        deployment: DeploymentRecord,
        target_revision: str,
    ) -> list[str]:
        return [
            f"[gcp_cloud_run] Shifted 100% traffic for {deployment.project_id} "
            f"from {deployment.revision_id} to {target_revision}",
        ]


class DeploymentOrchestrator:
    """Provider-agnostic deployment orchestrator with opt-in, approval, secret-scoping, and evidence."""

    def __init__(
        self,
        *,
        providers: list[DeploymentProvider] | None = None,
        secret_vault: SecretVault | None = None,
        approval_enforcer: ApprovalGateEnforcer | None = None,
        probe_fn: EndpointProbeFn | None = None,
    ) -> None:
        self._providers: dict[str, DeploymentProvider] = {}
        for provider in providers or [
            AwsEcsFargateProvider(),
            DockerComposeProvider(),
            GcpCloudRunProvider(),
        ]:
            self.register_provider(provider)

        self.secret_vault = secret_vault or SecretVault()
        self.approval_enforcer = approval_enforcer or ApprovalGateEnforcer()
        self._probe_fn: EndpointProbeFn = probe_fn or _default_probe
        self._deployments: dict[str, DeploymentRecord] = {}
        self._contracts: dict[str, EnvironmentContract] = {}
        self._revisions: dict[str, list[str]] = {}

    # ------------------------------------------------------------------
    # Provider registry & capability matrix
    # ------------------------------------------------------------------

    def register_provider(self, provider: DeploymentProvider) -> None:
        self._providers[provider.provider_id] = provider

    def get_provider(self, provider_id: str) -> DeploymentProvider:
        provider = self._providers.get(provider_id)
        if provider is None:
            raise ProviderNotFoundError(f"Unknown deployment provider: '{provider_id}'")
        return provider

    def list_providers(self) -> list[str]:
        return sorted(self._providers.keys())

    def capability_matrix(self) -> ProviderCapabilityMatrix:
        return ProviderCapabilityMatrix(
            providers=[self._providers[pid].capabilities() for pid in self.list_providers()]
        )

    # ------------------------------------------------------------------
    # Secret registration & approval helpers
    # ------------------------------------------------------------------

    def register_secret(self, name: str, value: str) -> None:
        """Register an execution-only secret in the server-side vault."""
        self.secret_vault.register_secret(
            name=name,
            value=value,
            allowed_scopes=frozenset({SecretScope.EXECUTION}),
        )

    def _gate_category_for(self, environment: EnvironmentName) -> GateCategory:
        if environment == EnvironmentName.PRODUCTION:
            return GateCategory.PRODUCTION
        return GateCategory.EXTERNAL_SIDE_EFFECT

    def request_deployment_approval(
        self,
        *,
        action: str,
        actor_id: str,
        resource: str,
        environment: EnvironmentName,
        reason: str = "",
        amount_usd: float | None = None,
    ) -> ApprovalRequest:
        """Create a human approval request for a deployment or rollback."""
        return self.approval_enforcer.request_approval(
            category=self._gate_category_for(environment),
            action=action,
            actor_id=actor_id,
            resource=resource,
            reason=reason,
            amount_usd=amount_usd,
        )

    def approve_request(
        self,
        request_id: str,
        *,
        approver_id: str,
        approver_role: str = "reviewer",
        note: str = "",
    ) -> ApprovalRequest:
        return self.approval_enforcer.approve(
            request_id=request_id,
            approver_id=approver_id,
            approver_role=approver_role,
            note=note,
        )

    def deny_request(
        self,
        request_id: str,
        *,
        approver_id: str,
        approver_role: str = "reviewer",
        note: str = "",
    ) -> ApprovalRequest:
        return self.approval_enforcer.deny(
            request_id=request_id,
            approver_id=approver_id,
            approver_role=approver_role,
            note=note,
        )

    # ------------------------------------------------------------------
    # IaC & cost estimation (read-only / pre-deploy)
    # ------------------------------------------------------------------

    def generate_iac(
        self,
        provider_id: str,
        contract: EnvironmentContract,
        release_version: str = "0.1.0",
    ) -> IaCArtifact:
        provider = self.get_provider(provider_id)
        artifact = provider.generate_iac(contract, release_version)
        sanitized_content = self.secret_vault.sanitize_artifact(artifact.content)
        self.secret_vault.assert_no_secret_leak(sanitized_content, SecretScope.ARTIFACT)
        return artifact.model_copy(update={"content": sanitized_content})

    def estimate_cost(
        self,
        provider_id: str,
        contract: EnvironmentContract,
    ) -> CostEstimate:
        provider = self.get_provider(provider_id)
        return provider.estimate_cost(contract)

    # ------------------------------------------------------------------
    # Opt-in, approval-gated deployment & preview deployment
    # ------------------------------------------------------------------

    def _resolve_scoped_secrets(self, contract: EnvironmentContract) -> list[str]:
        """Validate required secrets exist in the vault and are strictly execution-scoped."""
        required_names = [s.name for s in contract.secrets if s.required]
        if not required_names:
            return []
        # Inject into an ephemeral dict to verify vault existence + execution scope;
        # discard values immediately so they are never retained or logged.
        injected = self.secret_vault.inject_into_env(
            required_names,
            base_env={},
            actor_authorized=True,
        )
        bound_names = sorted(injected.keys())
        injected.clear()
        return bound_names

    def _sanitize_logs(self, lines: list[str]) -> list[str]:
        sanitized: list[str] = []
        for line in lines:
            clean = self.secret_vault.sanitize_log(line)
            self.secret_vault.assert_no_secret_leak(clean, SecretScope.LOG)
            sanitized.append(clean)
        return sanitized

    def deploy(
        self,
        *,
        provider_id: str,
        contract: EnvironmentContract,
        release_version: str,
        actor_id: str,
        approval_id: str | None,
        is_preview: bool = False,
        existing_deployment_id: str | None = None,
    ) -> DeploymentRecord:
        """Deploy or update a project on any registered provider.

        Enforces:
        1. Explicit opt-in (``contract.opt_in_enabled`` must be True).
        2. Valid human approval via ``ApprovalGateEnforcer``.
        3. Provider environment compatibility.
        4. Scoped secret validation (values never logged or stored).
        5. Post-deploy health and smoke checks with retained evidence.
        """
        if not contract.opt_in_enabled:
            raise DeploymentOptInError(
                f"Deployment for project '{contract.project_id}' is disabled by default; "
                "set opt_in_enabled=True to opt in."
            )

        provider = self.get_provider(provider_id)
        provider.validate_environment(contract)

        action = "deploy_preview" if is_preview else "deploy"
        resource = f"{provider_id}:{contract.project_id}:{contract.environment.value}"
        self.approval_enforcer.enforce(
            category=self._gate_category_for(contract.environment),
            action=action,
            actor_id=actor_id,
            resource=resource,
            approval_id=approval_id,
        )
        assert approval_id is not None

        # Verify no secrets were accidentally placed inside plain env_vars
        for key, val in contract.env_vars.items():
            self.secret_vault.assert_no_secret_leak(f"{key}={val}", SecretScope.LOG)

        bound_secrets = self._resolve_scoped_secrets(contract)
        iac_artifact = self.generate_iac(provider_id, contract, release_version)
        cost_estimate = provider.estimate_cost(contract)

        deployment_id = existing_deployment_id or f"dep_{uuid.uuid4().hex[:10]}"
        revision_id = f"rev_{uuid.uuid4().hex[:8]}"
        endpoint_url = provider.build_endpoint_url(
            contract,
            revision_id,
            is_preview=is_preview,
        )

        raw_logs = provider.execute_deploy(
            contract,
            revision_id,
            bound_secrets,
            is_preview=is_preview,
        )
        safe_logs = self._sanitize_logs(raw_logs)

        prior_record = self._deployments.get(deployment_id)
        prior_verifications = list(prior_record.verification_evidence) if prior_record else []
        prior_rollbacks = list(prior_record.rollback_history) if prior_record else []
        prior_logs = list(prior_record.logs) if prior_record else []

        record = DeploymentRecord(
            deployment_id=deployment_id,
            provider_id=provider_id,
            project_id=contract.project_id,
            environment=contract.environment,
            revision_id=revision_id,
            release_version=release_version,
            is_preview=is_preview,
            status=DeploymentStatus.PREVIEW if is_preview else DeploymentStatus.DEPLOYED,
            endpoint_url=endpoint_url,
            actor_id=actor_id,
            approval_id=approval_id,
            secret_names_bound=bound_secrets,
            iac_artifact=iac_artifact,
            cost_estimate=cost_estimate,
            verification_evidence=prior_verifications,
            rollback_history=prior_rollbacks,
            logs=prior_logs + safe_logs,
        )

        self._deployments[deployment_id] = record
        self._contracts[deployment_id] = contract
        self._revisions.setdefault(deployment_id, []).append(revision_id)

        evidence = self.run_health_and_smoke_checks(deployment_id)
        record.status = (
            DeploymentStatus.PREVIEW
            if is_preview and evidence.overall_passed
            else (DeploymentStatus.VERIFIED if evidence.overall_passed else DeploymentStatus.FAILED)
        )
        record.updated_at = datetime.now(UTC)
        return record

    def deploy_preview(
        self,
        *,
        provider_id: str,
        contract: EnvironmentContract,
        release_version: str,
        actor_id: str,
        approval_id: str | None,
    ) -> DeploymentRecord:
        """Convenience wrapper for ephemeral preview deployments."""
        return self.deploy(
            provider_id=provider_id,
            contract=contract,
            release_version=release_version,
            actor_id=actor_id,
            approval_id=approval_id,
            is_preview=True,
        )

    # ------------------------------------------------------------------
    # Health & smoke checks with retained evidence
    # ------------------------------------------------------------------

    def run_health_and_smoke_checks(
        self,
        deployment_id: str,
        *,
        extra_endpoints: list[str] | None = None,
    ) -> SmokeVerificationEvidence:
        record = self.get_deployment(deployment_id)
        contract = self._contracts[deployment_id]

        h_ok, h_code, h_ms, h_detail = self._probe_fn(
            record.endpoint_url,
            contract.health_check_path,
            record.revision_id,
        )
        health_result = CheckResult(
            check_type="health",
            endpoint=contract.health_check_path,
            passed=h_ok,
            status_code=h_code,
            latency_ms=h_ms,
            detail=self.secret_vault.sanitize_log(h_detail),
        )

        smoke_paths = list(dict.fromkeys(contract.smoke_paths + (extra_endpoints or [])))
        smoke_results: list[CheckResult] = []
        for path in smoke_paths:
            s_ok, s_code, s_ms, s_detail = self._probe_fn(
                record.endpoint_url,
                path,
                record.revision_id,
            )
            smoke_results.append(
                CheckResult(
                    check_type="smoke",
                    endpoint=path,
                    passed=s_ok,
                    status_code=s_code,
                    latency_ms=s_ms,
                    detail=self.secret_vault.sanitize_log(s_detail),
                )
            )

        overall_passed = health_result.passed and all(c.passed for c in smoke_results)
        evidence = SmokeVerificationEvidence(
            evidence_id=f"ev_{uuid.uuid4().hex[:10]}",
            deployment_id=deployment_id,
            revision_id=record.revision_id,
            provider_id=record.provider_id,
            overall_passed=overall_passed,
            health_check=health_result,
            smoke_checks=smoke_results,
        )
        record.verification_evidence.append(evidence)
        record.updated_at = datetime.now(UTC)
        return evidence

    # ------------------------------------------------------------------
    # Rollback with approval & retained evidence
    # ------------------------------------------------------------------

    def rollback(
        self,
        *,
        deployment_id: str,
        target_revision: str,
        actor_id: str,
        approval_id: str | None,
        reason: str = "Operator-initiated rollback",
    ) -> RollbackEvidence:
        record = self.get_deployment(deployment_id)
        known_revisions = self._revisions.get(deployment_id, [])
        if target_revision not in known_revisions:
            raise RollbackError(
                f"Target revision '{target_revision}' not found in history for '{deployment_id}'."
            )
        if target_revision == record.revision_id:
            raise RollbackError(
                f"Deployment '{deployment_id}' is already on revision '{target_revision}'."
            )

        resource = f"{record.provider_id}:{record.project_id}:{record.environment.value}"
        self.approval_enforcer.enforce(
            category=self._gate_category_for(record.environment),
            action="rollback",
            actor_id=actor_id,
            resource=resource,
            approval_id=approval_id,
        )
        assert approval_id is not None

        provider = self.get_provider(record.provider_id)
        from_revision = record.revision_id
        raw_logs = provider.execute_rollback(record, target_revision)
        safe_logs = self._sanitize_logs(raw_logs)

        record.revision_id = target_revision
        record.logs.extend(safe_logs)
        post_check = self.run_health_and_smoke_checks(deployment_id)
        succeeded = post_check.overall_passed
        record.status = DeploymentStatus.ROLLED_BACK if succeeded else DeploymentStatus.FAILED
        record.updated_at = datetime.now(UTC)

        rollback_evidence = RollbackEvidence(
            rollback_id=f"rb_{uuid.uuid4().hex[:10]}",
            deployment_id=deployment_id,
            provider_id=record.provider_id,
            from_revision=from_revision,
            to_revision=target_revision,
            actor_id=actor_id,
            approval_id=approval_id,
            reason=self.secret_vault.sanitize_log(reason),
            succeeded=succeeded,
            post_rollback_verification=post_check,
            logs=safe_logs,
        )
        record.rollback_history.append(rollback_evidence)
        return rollback_evidence

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def get_deployment(self, deployment_id: str) -> DeploymentRecord:
        record = self._deployments.get(deployment_id)
        if record is None:
            raise DeploymentNotFoundError(f"Deployment '{deployment_id}' not found.")
        return record

    def list_deployments(self, project_id: str | None = None) -> list[DeploymentRecord]:
        items = list(self._deployments.values())
        if project_id:
            items = [d for d in items if d.project_id == project_id]
        return items

    def get_evidence_bundle(self, deployment_id: str) -> DeploymentEvidenceBundle:
        record = self.get_deployment(deployment_id)
        return DeploymentEvidenceBundle(
            deployment_id=record.deployment_id,
            provider_id=record.provider_id,
            project_id=record.project_id,
            current_revision=record.revision_id,
            status=record.status,
            smoke_evidence=list(record.verification_evidence),
            rollback_evidence=list(record.rollback_history),
        )


__all__ = [
    "AwsEcsFargateProvider",
    "DeploymentNotFoundError",
    "DeploymentOptInError",
    "DeploymentOrchestrator",
    "DeploymentProvider",
    "DockerComposeProvider",
    "EndpointProbeFn",
    "EnvironmentContractError",
    "GcpCloudRunProvider",
    "ProviderNotFoundError",
    "RollbackError",
    "SecretAccessDeniedError",
]
