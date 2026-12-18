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
const TOKEN_EXP_KEY = "envior_api_token_expires_at";

export interface AuthStatus {
  auth_mode: string;
  authenticated: boolean;
  role?: string | null;
  expires_at?: number | null;
}

export interface AuthSessionResponse {
  access_token: string;
  expires_at: number;
  role: string;
  auth_mode: string;
}

export function getApiToken(): string {
  try {
    const local = window.localStorage.getItem(TOKEN_KEY);
    if (local) return local;
    // Migrate legacy sessionStorage token into localStorage for persistence
    const legacy = window.sessionStorage.getItem(TOKEN_KEY);
    if (legacy) {
      window.localStorage.setItem(TOKEN_KEY, legacy);
      window.sessionStorage.removeItem(TOKEN_KEY);
      return legacy;
    }
    return "";
  } catch {
    return "";
  }
}

export function getApiTokenExpiresAt(): number | null {
  try {
    const raw = window.localStorage.getItem(TOKEN_EXP_KEY);
    if (!raw) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export function setApiToken(token: string, expiresAt?: number | null): void {
  try {
    const trimmed = token.trim();
    if (trimmed) {
      window.localStorage.setItem(TOKEN_KEY, trimmed);
      window.sessionStorage.removeItem(TOKEN_KEY);
      if (typeof expiresAt === "number" && Number.isFinite(expiresAt)) {
        window.localStorage.setItem(TOKEN_EXP_KEY, String(expiresAt));
      } else {
        window.localStorage.removeItem(TOKEN_EXP_KEY);
      }
    } else {
      window.localStorage.removeItem(TOKEN_KEY);
      window.localStorage.removeItem(TOKEN_EXP_KEY);
      window.sessionStorage.removeItem(TOKEN_KEY);
    }
  } catch {
    // Ignore storage errors in restricted environments
  }
}

// Automatically attach the Bearer token to every /api/ fetch across all dashboard views.
let _authFetchInstalled = false;
export function installGlobalAuthFetch(): void {
  if (_authFetchInstalled || typeof window === "undefined" || typeof window.fetch !== "function") {
    return;
  }
  _authFetchInstalled = true;
  const nativeFetch = window.fetch.bind(window);
  window.fetch = (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const urlStr =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.toString()
          : input.url;
    const isEnviorApi =
      urlStr.startsWith("/api/") ||
      (API_BASE !== "" && urlStr.startsWith(`${API_BASE}/api/`));
    if (isEnviorApi) {
      const token = getApiToken();
      if (token) {
        const headers = new Headers(
          init?.headers ?? (input instanceof Request ? input.headers : undefined)
        );
        if (!headers.has("Authorization")) {
          headers.set("Authorization", `Bearer ${token}`);
        }
        return nativeFetch(input, { ...init, headers });
      }
    }
    return nativeFetch(input, init);
  };
}

installGlobalAuthFetch();

export async function fetchAuthStatus(): Promise<AuthStatus> {
  return req<AuthStatus>("/api/v1/auth/status");
}

export async function exchangeApiTokenForSession(rawToken: string): Promise<AuthSessionResponse> {
  const session = await req<AuthSessionResponse>("/api/v1/auth/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token: rawToken.trim() }),
  });
  setApiToken(session.access_token, session.expires_at);
  return session;
}

export async function refreshApiSession(): Promise<AuthSessionResponse> {
  const session = await req<AuthSessionResponse>("/api/v1/auth/refresh", {
    method: "POST",
  });
  setApiToken(session.access_token, session.expires_at);
  return session;
}

export async function ensureFreshApiSession(): Promise<AuthStatus | null> {
  const token = getApiToken();
  if (!token) {
    try {
      return await fetchAuthStatus();
    } catch {
      return null;
    }
  }
  const expiresAt = getApiTokenExpiresAt();
  const nowSec = Math.floor(Date.now() / 1000);
  // Refresh proactively if no expiry recorded yet or within 1 hour of expiring
  if (expiresAt === null || expiresAt - nowSec < 3600) {
    try {
      const refreshed = await refreshApiSession();
      return {
        auth_mode: refreshed.auth_mode,
        authenticated: true,
        role: refreshed.role,
        expires_at: refreshed.expires_at,
      };
    } catch {
      // Fall back to status check if refresh fails (e.g. token revoked)
    }
  }
  try {
    return await fetchAuthStatus();
  } catch {
    return null;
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

export const deleteProject = (projectId: string) =>
  req<void>(`/api/v1/projects/${encodeURIComponent(projectId)}`, {
    method: "DELETE",
    headers: ADMIN_HEADERS,
  });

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

// UI-13 — Project History types & API clients
export type HistoryEventCategory =
  | "brief_requirement"
  | "blueprint_revision"
  | "capability_selection"
  | "agent_execution"
  | "code_commit"
  | "verification_test"
  | "deployment_rollback"
  | "approval_decision"
  | "learning_evaluation";

export type HistoryActorKind = "human" | "agent" | "system";

export type HistoryVerificationStatus =
  | "PASS"
  | "FAIL"
  | "NOT_RUN"
  | "BLOCKED"
  | "WAIVED"
  | "STALE";

export interface HistoryObjectLink {
  object_type: string;
  object_id: string;
  label: string;
  route_hash?: string | null;
  api_href?: string | null;
}

export interface HistoryEvidenceRef {
  evidence_id: string;
  source_kind: string;
  source_ref: string;
  commit_sha?: string | null;
  verification_status: HistoryVerificationStatus;
  content_hash?: string | null;
}

export interface ProjectHistoryEvent {
  event_id: string;
  project_id: string;
  category: HistoryEventCategory;
  title: string;
  summary: string;
  actor: string;
  actor_kind: HistoryActorKind;
  timestamp: string;
  project_version: number;
  object_link: HistoryObjectLink;
  evidence: HistoryEvidenceRef[];
  related_event_id?: string | null;
  is_reversible: boolean;
  rollback_target_version?: number | null;
  provenance_hash?: string | null;
  prev_provenance_hash?: string | null;
  metadata: Record<string, string>;
}

export interface ProjectHistorySummary {
  project_id: string;
  project_name: string;
  mode: ExperienceMode;
  total_events: number;
  filtered_events: number;
  latest_project_version: number;
  latest_event_at?: string | null;
  hash_chain_verified: boolean;
  counts_by_category: Record<string, number>;
  actors: string[];
  versions: number[];
  events: ProjectHistoryEvent[];
  l3_capabilities_reused: string[];
}

export interface HistoryRollbackPreview {
  project_id: string;
  current_version: number;
  target_version: number;
  supported: boolean;
  requires_human_approval: boolean;
  reason: string;
  events_after_target: ProjectHistoryEvent[];
  target_checkpoint_event?: ProjectHistoryEvent | null;
}

export const fetchProjectHistory = (
  projectId: string,
  params?: {
    mode?: ExperienceMode;
    categories?: HistoryEventCategory[];
    actor?: string;
    project_version?: number;
    search?: string;
    reversible_only?: boolean;
    order?: "asc" | "desc";
  }
) => {
  const qs = new URLSearchParams();
  if (params?.mode) qs.set("mode", params.mode);
  if (params?.categories) {
    for (const cat of params.categories) qs.append("category", cat);
  }
  if (params?.actor) qs.set("actor", params.actor);
  if (params?.project_version) qs.set("project_version", String(params.project_version));
  if (params?.search) qs.set("search", params.search);
  if (params?.reversible_only) qs.set("reversible_only", "true");
  if (params?.order) qs.set("order", params.order);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return req<ProjectHistorySummary>(
    `/api/v1/ux/history/projects/${encodeURIComponent(projectId)}${suffix}`
  );
};

export const fetchProjectRollbackPreview = (projectId: string, targetVersion: number) =>
  req<HistoryRollbackPreview>(
    `/api/v1/ux/history/projects/${encodeURIComponent(projectId)}/rollback-preview/${targetVersion}`
  );

// --- UI-12 Verification Center ---

export type CanonicalVerificationStatus =
  | "PASS"
  | "FAIL"
  | "NOT_RUN"
  | "BLOCKED"
  | "WAIVED"
  | "STALE";

export interface VerificationBuildIdentity {
  commit_sha: string;
  build_id: string;
  environment_name: string;
  environment_kind: string;
  branch: string;
  config_hash: string;
}

export interface VerificationReproducibility {
  command: string;
  working_dir: string;
  tool_name: string;
  tool_version: string;
  agent_actor: string;
  artifact_sha256: string;
  deterministic_seed?: string | null;
}

export interface VerificationEvidenceContract {
  gate_id: string;
  scope_description: string;
  required_artifact_kinds: string[];
  independent_of_gates: string[];
}

export interface VerificationGateSummary {
  gate_id: string;
  state: string;
  canonical_status: CanonicalVerificationStatus;
  raw_verifier_status: string;
  mandatory: boolean;
  waivable: boolean;
  waiver_id?: string | null;
  blocked_reason: string;
  stale_reason: string;
  evidence_commit_sha: string;
  evidence_build_id: string;
  agent_actor: string;
  evidence_summary: string;
  artifact_ids: string[];
  artifact_hash: string;
  tool_name: string;
  tool_version: string;
  timestamp: string;
  reproducibility?: VerificationReproducibility | null;
  evidence_contract?: VerificationEvidenceContract | null;
}

export interface VerificationEvidenceItem {
  artifact_id: string;
  gate_id: string;
  requirement_ids: string[];
  kind: "screenshot" | "trace" | "log" | "report" | "other";
  name: string;
  path?: string | null;
  media_type: string;
  sha256: string;
  size_bytes: number;
  preview_text: string;
  content_url: string;
  verifier_tool: string;
  verifier_version: string;
  recorded_at: string;
}

export interface VerificationWaiverRecord {
  waiver_id: string;
  scope_type: string;
  target_id: string;
  approved_by: string;
  reason: string;
  approved_at: string;
  expires_at: string;
  review_condition: string;
  is_active: boolean;
}

export interface VerificationMatrixRow {
  requirement_id: string;
  title: string;
  priority: string;
  mandatory: boolean;
  acceptance_criteria: string[];
  overall_state: string;
  gate_cells: Array<{
    requirement_id: string;
    gate_id: string;
    state: string;
    evidence_summary: string;
    artifact_ids: string[];
    waiver_id?: string | null;
  }>;
  artifact_ids: string[];
  defect_ids: string[];
  waiver_id?: string | null;
  rationale: string;
}

export interface VerificationDefect {
  defect_id: string;
  title: string;
  severity: "critical" | "high" | "medium" | "low";
  gate_id: string;
  requirement_ids: string[];
  description: string;
  remediation_summary: string;
  remediation_link: string;
  artifact_ids: string[];
  blocking: boolean;
  waived: boolean;
  waiver_id?: string | null;
}

export interface VerificationCenterSnapshot {
  session_id: string;
  project_slug: string;
  release_version: string;
  evaluated_at: string;
  backed_by_independent_verifier: boolean;
  untrusted_builder_claims_ignored: number;
  is_simulated: boolean;
  environment_identity?: VerificationBuildIdentity | null;
  gate_counts: {
    passed: number;
    failed: number;
    not_run: number;
    blocked: number;
    waived: number;
    stale: number;
    total: number;
  };
  requirement_counts: {
    passed: number;
    failed: number;
    not_run: number;
    blocked: number;
    waived: number;
    stale: number;
    total: number;
  };
  requirement_matrix: VerificationMatrixRow[];
  gates: VerificationGateSummary[];
  evidence_items: VerificationEvidenceItem[];
  defects: VerificationDefect[];
  waiver_records: VerificationWaiverRecord[];
  unresolved_risks: string[];
  not_run_checks: string[];
  blocked_checks: string[];
  stale_checks: string[];
  readiness: {
    decision: string;
    headline_state: string;
    is_ready: boolean;
    headline: string;
    critical_failures_present: boolean;
    aggregate_score_suppressed: boolean;
    suppression_reason: string;
    pass_rate_pct?: number | null;
    blocking_reasons: string[];
    waived_items: string[];
    pending_approvals: string[];
    next_actions: string[];
  };
}

export const fetchProjectVerificationCenter = (projectId: string) =>
  req<VerificationCenterSnapshot>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/verification-center`
  );

export const recordVerificationWaiver = (
  sessionId: string,
  payload: {
    target_id: string;
    scope_type?: "gate" | "requirement" | "risk";
    approved_by: string;
    reason: string;
    review_condition?: string;
  }
) =>
  req<VerificationCenterSnapshot>(
    `/api/v1/verification-center/sessions/${encodeURIComponent(sessionId)}/waivers`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );

export const invalidateVerificationEvidence = (
  sessionId: string,
  payload: { new_commit_sha: string; new_build_id?: string; reason?: string }
) =>
  req<VerificationCenterSnapshot>(
    `/api/v1/verification-center/sessions/${encodeURIComponent(sessionId)}/invalidate`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );

// ---------------------------------------------------------------------------
// LM-14 — Model Observatory API
// ---------------------------------------------------------------------------

export type ModelObservatoryPanelStatus =
  | "qualified"
  | "healthy"
  | "empty"
  | "degraded"
  | "error"
  | "experimental";

export interface ModelObservatoryPanelBase {
  status: ModelObservatoryPanelStatus;
  error: string | null;
}

export interface ModelObservatorySnapshot {
  fetched_at: string;
  overall_status: "healthy" | "degraded" | "empty";
  panel_count: number;
  panels: {
    model_registry: ModelObservatoryPanelBase & {
      total: number;
      available_count: number;
      items: Array<Record<string, unknown>>;
    };
    specialist_profiles: ModelObservatoryPanelBase & {
      total: number;
      items: Array<Record<string, unknown>>;
    };
    benchmarks: ModelObservatoryPanelBase & {
      total_runs: number;
      local_benchmark_runs: Array<Record<string, unknown>>;
      independent_eval_runs: Array<Record<string, unknown>>;
      evaluation_summary: Record<string, unknown>;
    };
    active_sessions: ModelObservatoryPanelBase & {
      total_sessions: number;
      active_sessions: number;
      sessions: Array<Record<string, unknown>>;
      metrics: Record<string, unknown>;
      policy: Record<string, unknown>;
    };
    hardware_monitor: ModelObservatoryPanelBase & {
      snapshot: Record<string, unknown>;
      telemetry: Record<string, unknown>;
      headroom: Record<string, unknown>;
      thresholds: Record<string, unknown>;
    };
    routing_inspector: ModelObservatoryPanelBase & {
      active_policy: Record<string, unknown> | null;
      policy_history: Array<Record<string, unknown>>;
      recommendations: Array<Record<string, unknown>>;
    };
    agent_assignments: ModelObservatoryPanelBase & {
      total: number;
      summary: Record<string, unknown>;
      bindings: Array<Record<string, unknown>>;
    };
    execution_history: ModelObservatoryPanelBase & {
      total: number;
      items: Array<Record<string, unknown>>;
    };
    learning_experiments: ModelObservatoryPanelBase & {
      total_experiments: number;
      experiments: Array<Record<string, unknown>>;
      performance: Array<Record<string, unknown>>;
    };
    runtime_health: ModelObservatoryPanelBase & {
      healthy: boolean;
      health: Record<string, unknown>;
      config: Record<string, unknown>;
    };
  };
}

export const fetchModelObservatorySnapshot = () =>
  req<ModelObservatorySnapshot>("/api/v1/model-observatory/snapshot");

export const unloadIdleLocalModels = () =>
  req<{ status: string; result: Record<string, unknown>; executed_at: string }>(
    "/api/v1/model-observatory/sessions/unload-idle",
    { method: "POST" }
  );

// ── PR 1.4: MovingOn Integration & Donation Lifecycle ────────────────────────

export interface MovingOnHealth {
  status: string;
  active_credentials: number;
  outbox_total: number;
  inbox_total: number;
  inbox_dead_letters: number;
  donations_total: number;
  pickups_total: number;
  inspections_total: number;
  inventory_records_total: number;
  timestamp: string;
}

export interface MovingOnDonationItem {
  item_id: string;
  description: string;
  category: string;
  quantity_declared: number;
  condition: string;
  estimated_market_value: number;
  review_status: string;
  quantity_received: number;
  quantity_accepted: number;
  quantity_damaged: number;
  quantity_missing: number;
  quantity_rejected: number;
  converted_to_inventory: boolean;
}

export interface MovingOnDonation {
  donation_id: string;
  org_id: string;
  donor_name: string;
  source: string;
  destination: string;
  status: string;
  items: MovingOnDonationItem[];
  created_at: string;
  updated_at: string;
}

export interface MovingOnInventoryRecord {
  inventory_id: string;
  org_id: string;
  source_donation_id: string;
  source_item_id: string;
  description: string;
  category: string;
  quantity_available: number;
  condition: string;
  converted_by: string;
  converted_at: string;
}

export const fetchMovingOnHealth = () =>
  req<MovingOnHealth>("/api/v1/harborlight/movingon/health");

export const createMovingOnCredential = (org_id: string, label = "MovingOn Primary") =>
  req<Record<string, unknown>>("/api/v1/harborlight/movingon/gateway/credentials", {
    method: "POST",
    body: JSON.stringify({ org_id, label }),
  });

export const createMovingOnOutboxEvent = (payload: {
  estate_ref: string;
  donation_ref: string;
  destination_org_id: string;
  payload: Record<string, unknown>;
}) =>
  req<Record<string, unknown>>("/api/v1/harborlight/movingon/outbox/events", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const dispatchMovingOnOutboxEvent = (eventId: string) =>
  req<Record<string, unknown>>(
    `/api/v1/harborlight/movingon/outbox/events/${encodeURIComponent(eventId)}/dispatch`,
    { method: "POST" }
  );

export const fetchMovingOnDonations = (orgId: string) =>
  req<{ org_id: string; donations: MovingOnDonation[]; count: number }>(
    `/api/v1/harborlight/movingon/donations?org_id=${encodeURIComponent(orgId)}`
  );

export const fetchMovingOnInventory = (orgId: string) =>
  req<{ org_id: string; inventory: MovingOnInventoryRecord[]; count: number }>(
    `/api/v1/harborlight/movingon/inventory?org_id=${encodeURIComponent(orgId)}`
  );
