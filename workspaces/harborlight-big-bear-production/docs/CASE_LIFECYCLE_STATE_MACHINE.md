# Case Lifecycle State Machine & Authorization Policy (PR 1.33 / PR 05)

This document defines the canonical case lifecycle state transition graph, role-based authorization matrix, and AI advisory boundary for Harborlight Big Bear Food Pantry.

## State Transition Graph

```mermaid
stateDiagram-v2
    [*] --> received
    received --> review
    received --> information_needed
    received --> closed

    review --> information_needed
    review --> assessed
    review --> closed

    information_needed --> review
    information_needed --> closed

    assessed --> information_needed
    assessed --> authorized_decision
    assessed --> closed

    authorized_decision --> scheduled_assigned
    authorized_decision --> closed

    scheduled_assigned --> in_progress
    scheduled_assigned --> information_needed
    scheduled_assigned --> closed

    in_progress --> partially_fulfilled
    in_progress --> fulfilled
    in_progress --> information_needed
    in_progress --> closed

    partially_fulfilled --> in_progress
    partially_fulfilled --> fulfilled
    partially_fulfilled --> closed

    fulfilled --> closed
    closed --> reopened

    reopened --> review
    reopened --> assessed
    reopened --> closed
```

## Role Authorization Matrix

| Target State / Action | Permitted Human Roles | AI Agent (`ai_agent`) |
| --- | --- | --- |
| `review` | `intake_staff`, `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `information_needed` | `intake_staff`, `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `assessed` | `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `authorized_decision` | `supervisor`, `director` (requires explicit `approved`, `conditional`, or `denied`) | **Blocked (403)** |
| `scheduled_assigned` | `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `in_progress` | `volunteer`, `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `partially_fulfilled` | `volunteer`, `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `fulfilled` | `volunteer`, `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `closed` | `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `reopened` | `supervisor`, `director` | **Blocked (403)** |
| `assign` / reassign | `intake_staff`, `case_worker`, `supervisor`, `director` | **Blocked (403)** |
| `review_ai_advisory` | `case_worker`, `supervisor`, `director` | **Blocked (403)** |

## Audit Trail & Operational Queues

- Every creation, state transition, assignment/reassignment, and AI advisory human review appends an immutable `AuditEntry` recording `actor_id`, `actor_role`, UTC `timestamp`, `from_status`, `to_status`, `reason`, and exact field-level `changes`.
- Operational queues (`GET /api/v1/cases/queues/{queue_type}` and `GET /api/v1/cases/queues/summary`) surface active cases for:
  - `unassigned`
  - `urgent`
  - `overdue`
  - `waiting` (`information_needed`)
- AI is strictly advisory (`POST /api/v1/cases/{case_id}/ai-advisory`) and cannot create cases, transition state, assign staff, determine eligibility, or self-review advisories.
