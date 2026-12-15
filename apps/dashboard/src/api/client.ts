export interface Project {
  id: string;
  slug: string;
  name: string;
  owner_team: string;
  description: string;
  created_at: string;
}

export interface Environment {
  id: string;
  project_id: string;
  name: string;
  env_type: string;
  region: string;
  state: string;
  created_at: string;
}

export interface AuditEvent {
  id: string;
  actor: string;
  action: string;
  resource_type: string;
  resource_id: string;
  created_at: string;
}

export interface ProjectTemplate {
  id: string;
  slug: string;
  name: string;
  version: string;
  description: string;
  created_at: string;
}

export interface TestRun {
  id: string;
  project_id: string;
  environment_id: string;
  category: string;
  suite: string;
  status: string;
  passed_count: number;
  failed_count: number;
  duration_ms: number;
  commit_sha: string;
  summary: string;
  logs: string;
  created_at: string;
}

export interface SimulationRun {
  id: string;
  project_id: string;
  environment_id: string;
  scenario: string;
  fault_type: string;
  status: string;
  resilience_score: number;
  impact_summary: string;
  steps_json: string;
  created_at: string;
}

export interface SecurityFinding {
  id: string;
  project_id: string;
  environment_id: string | null;
  severity: string;
  category: string;
  component: string;
  title: string;
  remediation: string;
  status: string;
  created_at: string;
}

export interface ValidationReport {
  id: string;
  project_id: string;
  environment_id: string | null;
  version: string;
  verdict: string;
  readiness_score: number;
  summary: string;
  markdown_body: string;
  created_at: string;
}

export interface AssistantResponse {
  analysis: string;
  recommended_actions: string[];
  risk_level: string;
}

export const API_BASE =
  import.meta.env.VITE_API_BASE_URL ??
  (typeof window !== "undefined" && window.location.port === "5173"
    ? "http://127.0.0.1:8000"
    : "");

const TOKEN_KEY = "envior_api_token";

export function getApiToken(): string {
  try {
    return window.sessionStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setApiToken(token: string): void {
  try {
    if (token.trim()) {
      window.sessionStorage.setItem(TOKEN_KEY, token.trim());
    } else {
      window.sessionStorage.removeItem(TOKEN_KEY);
    }
  } catch {
    // Ignore storage errors in restricted environments
  }
}

const ADMIN_HEADERS = {
  "Content-Type": "application/json",
  "X-User-Role": "platform_admin",
};

export type ApiErrorKind =
  | "timeout"
  | "offline"
  | "permission_denied"
  | "validation_error"
  | "service_unavailable"
  | "not_found"
  | "unknown";

export class ApiError extends Error {
  status: number;
  kind: ApiErrorKind;

  constructor(message: string, status: number, kind: ApiErrorKind) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.kind = kind;
  }
}

export function classifyHttpStatus(status: number): ApiErrorKind {
  if (status === 401 || status === 403) return "permission_denied";
  if (status === 400 || status === 422) return "validation_error";
  if (status === 404) return "not_found";
  if (status === 502 || status === 503 || status === 504) return "service_unavailable";
  return "unknown";
}

export function classifyApiError(err: unknown): ApiErrorKind {
  if (err instanceof ApiError) return err.kind;
  if (err instanceof DOMException && err.name === "AbortError") return "timeout";
  if (err instanceof TypeError) return "offline";
  return "unknown";
}

const DEFAULT_TIMEOUT_MS = 15000;

async function req<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const token = getApiToken();
  const headers = new Headers(init?.headers);
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const controller = new AbortController();
  const timeoutMs = init?.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);

  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      signal: init?.signal ?? controller.signal,
    });
    if (!res.ok) {
      const text = await res.text();
      const kind = classifyHttpStatus(res.status);
      throw new ApiError(`${res.status} ${text || res.statusText}`, res.status, kind);
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as Promise<T>;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(`Request timed out after ${timeoutMs}ms`, 408, "timeout");
    }
    if (err instanceof TypeError) {
      throw new ApiError("Control plane unreachable or network offline", 0, "offline");
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
  }
}

export const fetchProjects = () => req<Project[]>("/api/v1/projects");
export const fetchEnvironments = () => req<Environment[]>("/api/v1/environments");
export const fetchAuditEvents = () => req<AuditEvent[]>("/api/v1/audit-events");
export const fetchTemplates = () => req<ProjectTemplate[]>("/api/v1/templates");
export const fetchTestRuns = () => req<TestRun[]>("/api/v1/test-runs");
export const fetchSimulations = () => req<SimulationRun[]>("/api/v1/simulations");
export const fetchSecurityFindings = () => req<SecurityFinding[]>("/api/v1/security-findings");
export const fetchReports = () => req<ValidationReport[]>("/api/v1/reports");

export const createProject = (payload: {
  slug: string;
  name: string;
  owner_team: string;
  description?: string;
}) => req<Project>("/api/v1/projects", { method: "POST", headers: ADMIN_HEADERS, body: JSON.stringify(payload) });

export const createEnvironment = (payload: {
  project_id: string;
  name: string;
  env_type?: string;
  region?: string;
}) => req<Environment>("/api/v1/environments", { method: "POST", headers: ADMIN_HEADERS, body: JSON.stringify(payload) });

export const transitionEnvironmentState = (environmentId: string, state: string) =>
  req<Environment>(`/api/v1/environments/${environmentId}/state`, {
    method: "PATCH",
    headers: ADMIN_HEADERS,
    body: JSON.stringify({ state }),
  });

export const provisionEnvironmentAll = (environmentId: string) =>
  req<Environment>(`/api/v1/environments/${environmentId}/provision-all`, {
    method: "POST",
    headers: ADMIN_HEADERS,
  });

export const runEnvironmentLifecycle = (
  environmentId: string,
  action: "stop" | "start" | "reset" | "destroy",
) =>
  req<Environment>(`/api/v1/environments/${environmentId}/lifecycle/${action}`, {
    method: "POST",
    headers: ADMIN_HEADERS,
  });

export const createTestRun = (payload: {
  environment_id: string;
  category: string;
  suite: string;
  commit_sha?: string;
}) => req<TestRun>("/api/v1/test-runs", { method: "POST", headers: ADMIN_HEADERS, body: JSON.stringify(payload) });

export const createSimulation = (payload: {
  environment_id: string;
  scenario: string;
  fault_type: string;
  target_url?: string | null;
}) => req<SimulationRun>("/api/v1/simulations", { method: "POST", headers: ADMIN_HEADERS, body: JSON.stringify(payload) });

export const runRepoSecurityScan = (projectId: string) =>
  req<SecurityFinding[]>(`/api/v1/security-scans/${projectId}`, {
    method: "POST",
    headers: ADMIN_HEADERS,
  });

export const createSecurityFinding = (payload: {
  project_id: string;
  severity: string;
  category: string;
  component: string;
  title: string;
  remediation: string;
}) => req<SecurityFinding>("/api/v1/security-findings", { method: "POST", headers: ADMIN_HEADERS, body: JSON.stringify(payload) });

export const updateSecurityFinding = (findingId: string, status: "OPEN" | "RESOLVED") =>
  req<SecurityFinding>(`/api/v1/security-findings/${findingId}`, {
    method: "PATCH",
    headers: ADMIN_HEADERS,
    body: JSON.stringify({ status }),
  });

export const generateReport = (payload: { project_id: string; environment_id?: string | null; version?: string }) =>
  req<ValidationReport>("/api/v1/reports", { method: "POST", headers: ADMIN_HEADERS, body: JSON.stringify(payload) });

export const askAssistant = (payload: { project_id?: string | null; prompt: string }) =>
  req<AssistantResponse>("/api/v1/assistant/analyze", {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify(payload),
  });


export interface BuildPreview {
  preview_id: string;
  url: string;
  image_tag: string;
  started_at: string;
  expires_at: string;
  dry_run: boolean;
  files: string[];
}

export const listBuilds = () => req<BuildPreview[]>("/api/v1/builds", { headers: ADMIN_HEADERS });

export interface CatalogComponent {
  id: string;
  source_project: string;
  source_type: string;
  source_ref: string;
  category: string;
  name: string;
  summary: string;
  tags: string[];
  files: string[];
}

export const listCatalogComponents = (q?: string) =>
  req<CatalogComponent[]>(
    q ? `/api/v1/catalog/components?q=${encodeURIComponent(q)}` : "/api/v1/catalog/components",
    { headers: ADMIN_HEADERS }
  );

export const scanCatalogRepos = (paths: string[] = []) =>
  req<CatalogComponent[]>("/api/v1/catalog/scan", {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify({ paths }),
  });

export const createBuild = (
  manifest: Record<string, unknown>,
  live = false,
  reuseComponents: string[] = []
) =>
  req<BuildPreview>("/api/v1/builds", {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify({ manifest, live, reuse_components: reuseComponents }),
  });

export const destroyBuild = (previewId: string) =>
  req<void>(`/api/v1/builds/${previewId}`, { method: "DELETE", headers: ADMIN_HEADERS });

export interface RecipeItem {
  id: string;
  name: string;
  description: string;
  required_categories: string[];
  ports: number[];
  env_vars: string[];
}

export const listRecipes = () => req<RecipeItem[]>("/api/v1/catalog/recipes", { headers: ADMIN_HEADERS });

export const resolveRecipes = (recipeIds: string[]) =>
  req<{ recipes: string[]; component_ids: string[]; conflicts: string[]; ok: boolean }>(
    "/api/v1/catalog/recipes/resolve",
    { method: "POST", headers: ADMIN_HEADERS, body: JSON.stringify(recipeIds) }
  );

export const reapExpiredBuilds = () =>
  req<{ reaped: string[]; count: number }>("/api/v1/builds/reap", {
    method: "POST",
    headers: ADMIN_HEADERS,
  });

export const runPurpleTeam = (targetUrl: string, dryRun = true) =>
  req<{ target_url: string; total_scenarios: number; blocked_count: number; all_blocked: boolean }>(
    "/api/v1/simulations/purple-team",
    {
      method: "POST",
      headers: ADMIN_HEADERS,
      body: JSON.stringify({ target_url: targetUrl, dry_run: dryRun }),
    }
  );

export type ExperienceMode = "guided" | "builder" | "expert";

export interface ModeProjectionResponse {
  session: {
    session_id: string;
    project_id: string;
    active_mode: ExperienceMode;
  };
  visible_screens: string[];
  available_feature_ids: string[];
}

export const switchExperienceMode = (projectId: string, targetMode: ExperienceMode) =>
  req<ModeProjectionResponse>(`/api/v1/ux/modes/sessions/${projectId}/switch`, {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify({ target_mode: targetMode }),
  });

export const updateModeWorkflowContext = (
  projectId: string,
  context: Record<string, unknown>
) =>
  req<ModeProjectionResponse>(`/api/v1/ux/modes/sessions/${projectId}/context`, {
    method: "PATCH",
    headers: ADMIN_HEADERS,
    body: JSON.stringify(context),
  });

export type ShellActivityTab = "activity" | "tasks" | "logs" | "changes" | "notifications";

export interface InspectorField {
  label: string;
  value: string;
  monospace?: boolean;
  tone?: "default" | "emerald" | "amber" | "rose" | "sky";
}

export interface InspectorContextPayload {
  entity_type:
    | "architecture_node"
    | "capability"
    | "requirement"
    | "agent_task"
    | "failed_test"
    | "project"
    | "environment";
  entity_id: string;
  title: string;
  subtitle: string;
  status: string;
  evidence_status: "verified" | "unverified" | "not_run" | "failed" | "stale";
  fields: InspectorField[];
  links: { label: string; href: string }[];
  source_section: string;
}

export interface WorkspaceShellState {
  workspace_id: string;
  active_project_id: string;
  active_section: string;
  experience_mode: ExperienceMode;
  left_rail_collapsed: boolean;
  inspector_open: boolean;
  inspector_width_px: number;
  inspector_entity: InspectorContextPayload | null;
  bottom_drawer_open: boolean;
  bottom_active_tab: ShellActivityTab;
  bottom_height_px: number;
  connection_state: "connecting" | "connected" | "degraded" | "offline";
  updated_at: string;
}

export const fetchWorkspaceShellState = (workspaceId = "default") =>
  req<WorkspaceShellState>(
    `/api/v1/ux/workspace-shell/state?workspace_id=${encodeURIComponent(workspaceId)}`,
    { headers: ADMIN_HEADERS }
  );

export const updateWorkspaceShellState = (
  patch: Partial<WorkspaceShellState> & { clear_inspector_entity?: boolean },
  workspaceId = "default"
) =>
  req<WorkspaceShellState>(
    `/api/v1/ux/workspace-shell/state?workspace_id=${encodeURIComponent(workspaceId)}`,
    {
      method: "PATCH",
      headers: ADMIN_HEADERS,
      body: JSON.stringify(patch),
    }
  );

// UI-07 — Project Brief Studio types & API helpers
export type BriefRequirementCategory =
  | "functional"
  | "non_functional"
  | "security"
  | "data"
  | "ux"
  | "integration"
  | "operational"
  | "constraint";

export type BriefRequirementStatus =
  | "proposed"
  | "accepted"
  | "in_progress"
  | "implemented"
  | "verified"
  | "blocked"
  | "waived"
  | "rejected";

export type AssumptionStatus = "inferred" | "accepted" | "edited" | "rejected";
export type BriefActionKind = "research" | "create_blueprint" | "start_build";

export interface BriefAttachment {
  id: string;
  label: string;
  uri: string;
  kind: string;
}

export interface BriefInputs {
  problem_and_outcome: string;
  intended_users: string;
  core_workflows: string[];
  required_features: string[];
  explicit_exclusions: string[];
  existing_systems: string[];
  technology_constraints: string[];
  security_compliance: string;
  scale_performance: string;
  budget_and_hosting: string;
  milestones: string[];
  success_criteria: string[];
  attachments: BriefAttachment[];
  freeform_notes: string;
}

export interface BriefRequirement {
  id: string;
  description: string;
  rationale: string;
  category: BriefRequirementCategory;
  priority: "must" | "should" | "could" | "wont";
  source: "user_input" | "extracted_freeform" | "inferred" | "attachment";
  acceptance_criteria: string[];
  dependencies: string[];
  status: BriefRequirementStatus;
  evidence_links: string[];
  owner_agent: string | null;
  change_history: { timestamp: string; actor: string; summary: string }[];
}

export interface InferredAssumption {
  id: string;
  statement: string;
  rationale: string;
  impact_area: string;
  status: AssumptionStatus;
  updated_at: string;
}

export interface BriefDiagnostic {
  id: string;
  kind: "ambiguity" | "contradiction" | "missing_constraint" | "risk";
  severity: "info" | "warning" | "blocking";
  field_ref: string;
  message: string;
  suggestion: string;
}

export interface BriefActionReadiness {
  action: BriefActionKind;
  label: string;
  ready: boolean;
  missing_prerequisites: string[];
  blocking_diagnostics: string[];
}

export interface BriefVersionSnapshot {
  version: number;
  saved_at: string;
  change_summary: string;
  inputs: BriefInputs;
  project_summary: string;
}

export interface ProjectBrief {
  id: string;
  project_id: string | null;
  title: string;
  version: number;
  save_status: "saved" | "saving" | "unsaved" | "error";
  inputs: BriefInputs;
  project_summary: string;
  summary_user_edited: boolean;
  requirements: BriefRequirement[];
  assumptions: InferredAssumption[];
  diagnostics: BriefDiagnostic[];
  action_readiness: BriefActionReadiness[];
  triggered_actions: string[];
  versions: BriefVersionSnapshot[];
  created_at: string;
  updated_at: string;
}

export const fetchProjectBriefs = (projectId?: string) =>
  req<{ count: number; items: ProjectBrief[] }>(
    projectId
      ? `/api/v1/ux/brief-studio/briefs?project_id=${encodeURIComponent(projectId)}`
      : "/api/v1/ux/brief-studio/briefs",
    { headers: ADMIN_HEADERS }
  );

export const createProjectBrief = (payload: {
  title: string;
  project_id?: string | null;
  inputs?: Partial<BriefInputs>;
  project_summary?: string;
}) =>
  req<ProjectBrief>("/api/v1/ux/brief-studio/briefs", {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify(payload),
  });

export const updateProjectBrief = (
  briefId: string,
  payload: {
    title?: string;
    inputs?: BriefInputs;
    project_summary?: string;
    change_summary?: string;
  }
) =>
  req<ProjectBrief>(`/api/v1/ux/brief-studio/briefs/${encodeURIComponent(briefId)}`, {
    method: "PATCH",
    headers: ADMIN_HEADERS,
    body: JSON.stringify(payload),
  });

export const extractBriefRequirements = (briefId: string, freeformText: string) =>
  req<ProjectBrief>(`/api/v1/ux/brief-studio/briefs/${encodeURIComponent(briefId)}/extract`, {
    method: "POST",
    headers: ADMIN_HEADERS,
    body: JSON.stringify({ freeform_text: freeformText }),
  });

export const reviewBriefAssumption = (
  briefId: string,
  assumptionId: string,
  action: Exclude<AssumptionStatus, "inferred">,
  editedStatement?: string
) =>
  req<ProjectBrief>(
    `/api/v1/ux/brief-studio/briefs/${encodeURIComponent(briefId)}/assumptions/${encodeURIComponent(assumptionId)}`,
    {
      method: "POST",
      headers: ADMIN_HEADERS,
      body: JSON.stringify({ action, edited_statement: editedStatement }),
    }
  );

export const updateBriefRequirement = (
  briefId: string,
  reqId: string,
  patch: Partial<BriefRequirement>
) =>
  req<BriefRequirement>(
    `/api/v1/ux/brief-studio/briefs/${encodeURIComponent(briefId)}/requirements/${encodeURIComponent(reqId)}`,
    {
      method: "PATCH",
      headers: ADMIN_HEADERS,
      body: JSON.stringify(patch),
    }
  );

export const triggerBriefAction = (briefId: string, action: BriefActionKind) =>
  req<{ brief_id: string; action: string; status: string; triggered_at: string; version: number }>(
    `/api/v1/ux/brief-studio/briefs/${encodeURIComponent(briefId)}/actions/${encodeURIComponent(action)}`,
    {
      method: "POST",
      headers: ADMIN_HEADERS,
    }
  );
