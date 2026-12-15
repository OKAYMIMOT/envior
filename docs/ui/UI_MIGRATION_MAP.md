# ENVIOR UI/UX Migration Map, Legacy Route Disposition & Release Sign-Off (`UI-24`)

**PR Code:** `UI-24`  
**Authoritative Spec:** `project-inbox/roadmap/# ENVIOR UIUX MASTER SPECIFICATION.md` (§18, §19, §20)  
**Companion Roadmap:** `project-inbox/prs/# ENVIOR UIUX IMPLEMENTATION PR ROA.md`  
**Control Plane API:** `/api/v1/ux/migration-completion/*`  
**Stitch UI Surface:** `/api/v1/ux/migration-completion/ui`

---

## 1. Mission & Non-Breaking Cutover Strategy

`UI-24` completes the incremental migration from ENVIOR's legacy 17 dashboard hash routes (`apps/dashboard/src/App.tsx`) and 6 server-rendered `/ui` routes (`apps/control-plane/app/*_routes.py`) into the target 5-destination Adaptive Engineering Workspace (`Home`, `Build`, `Intelligence`, `Observatory`, `Evolution` + non-competing `Utility` rail) without deleting or breaking existing functioning behavior.

- **Reused L3-Verified Capabilities (Zero Rebuild):**
  - `instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`
  - `resend-python-container-blueprint`, `openai-swarm-data-models`, `qdrant-client-data-models`
  - `unleash-client-python-container-blueprint`, `stripe-python-api-subsystem`
- **Reused ENVIOR Modules:**
  - `packages/foundry_ui/ux_information_architecture.py` (`UXInformationArchitectureRegistry`)
  - `packages/common_models/ux_information_architecture.py` (`TargetDestination`, `RouteMigrationDisposition`)
  - `packages/common_models/rbac.py` & `apps/control-plane/app/auth.py` (`Permission`, `Role`, `require_permission`)

---

## 2. Fail-Closed Parity & Reversible Feature Flag Rules

1. **Zero Premature Retirement:** No legacy route may transition to `FEATURE_FLAGGED_RETIREMENT` or `RETIRED` until `parity_status == PASSED` with a non-empty `parity_evidence_ref`. `NOT_RUN` is never treated as `PASS`.
2. **Per-Route Reversible Unleash Flags:** Every route is governed by `envior.ui.route.<route_id>.canonical` (default `OFF`), enabling instant rollback to `ACTIVE_LEGACY` or `REDIRECT_WITH_COMPAT`.
3. **Deep-Link Preservation:** `GET /api/v1/ux/migration-completion/resolve?legacy_route=...` resolves legacy dashboard hashes and server `/ui` paths to canonical destinations while preserving query parameters (`project`, `run`, `tab`, `gate`, etc.).
4. **Server-Enforced RBAC:** Recording parity/DoD updates requires `project:create`; retiring a route or submitting final release sign-off (`APPROVED`, `REJECTED`, `ROLLED_BACK`) requires `platform:administer`.

---

## 3. Legacy Route Disposition Summary (23 Routes)

All 23 routes are loaded directly from `UXInformationArchitectureRegistry().get_route_map()` (`UI-02`):

- **17 Dashboard SPA Hash Routes:**
  - `keep` (4): `#/reports`, `#/settings`, `#/software-galaxy`, `#/intelligence-library`, `#/agent-observatory` (5 routes total)
  - `adapt` (6): `#/overview`, `#/projects`, `#/tests`, `#/previews`, `#/assembly-floor`, `#/evolution-timeline`
  - `consolidate` (6): `#/environments` -> `#/previews`, `#/simulations` -> `#/tests`, `#/security` -> `#/tests`, `#/observability` -> `#/agent-observatory`, `#/product-viewer` -> `#/previews`, `#/project-inbox` -> `#/overview`
- **6 Control Plane Server-Rendered `/ui` Routes:**
  - `keep` (6): `/ui/foundry-home`, `/ui/agent-observatory`, `/ui/verification-center`, `/ui/cost-telemetry`, `/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui`, `/api/v1/ux/accessibility-benchmark/ui`

---

## 4. Definition of Done (`DOD-01`..`DOD-15`) & Release Sign-Off Gate

All 15 Master Spec §19 criteria initialize as `NOT_RUN` in `MigrationCompletionService`. Release sign-off (`POST /api/v1/ux/migration-completion/signoff` with `decision="approved"`) fails closed (`HTTP 409`) until:

- All 23 legacy routes have `parity_status == PASSED` with recorded `parity_evidence_ref`.
- All 15 Definition of Done criteria (`DOD-01`..`DOD-15`) have `status == PASSED` with recorded `evidence_ref`.
- The submitting actor holds `platform:administer` (`Role.PLATFORM_ADMIN`).

---

## 5. Rollback Plan

1. Submit `POST /api/v1/ux/migration-completion/signoff` with `{"decision": "rolled_back", "actor": "...", "rationale": "..."}` as `platform_admin`, which automatically restores any `RETIRED` or `FEATURE_FLAGGED_RETIREMENT` routes to `ACTIVE_LEGACY` / `REDIRECT_WITH_COMPAT` and disables their Unleash feature flags (`feature_flag_enabled=false`).
2. Individual routes can also be rolled back independently via `POST /api/v1/ux/migration-completion/routes/{route_id}/lifecycle`.
3. Zero database migrations or destructive route deletions occur in `UI-24`, so reverting the `UI-24` commit cleanly restores prior runtime state.
