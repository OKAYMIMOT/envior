"""Phase 5 — Resource Distribution and Nonprofit Network Engine (PR 1.5).

Implements:
- PR 26: Universal Resource Engine (lots & serialized assets, reservations, reconciliation)
- PR 27: Resource Matching Engine (explainable recommendations + mandatory human approval)
- PR 28: Partner Organization Network (explicit cross-org permissions, transfer proposals & receipt)
- PR 29: Logistics and Delivery Operations (assignments, manifests, PoD, failed/rescheduled tracking)
- PR 30: Donation and Impact Reporting (tenant-scoped, reconciles to source records, value distinction)
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

CONDITION_RANK: dict[str, int] = {
    "needs_repair": 1,
    "fair": 2,
    "good": 3,
    "new": 4,
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@dataclass
class ResourceRecord:
    id: str
    tenant_id: str
    name: str
    kind: str  # "lot" | "asset"
    category: str
    unit: str
    storage_location: str
    condition: str  # "new" | "good" | "fair" | "needs_repair"
    quantity_total: int
    quantity_reserved: int = 0
    quantity_distributed: int = 0
    serial_number: str | None = None
    expiration_date: str | None = None
    geography: str = "metro-north"
    restrictions: list[str] = field(default_factory=list)
    estimated_market_value: float = 0.0
    recorded_contribution_value: float = 0.0
    source_donation_id: str | None = None
    is_fictional: bool = False
    created_at: str = field(default_factory=_now_iso)

    @property
    def quantity_available(self) -> int:
        return max(0, self.quantity_total - self.quantity_reserved - self.quantity_distributed)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["quantity_available"] = self.quantity_available
        return data


@dataclass
class ResourceNeed:
    id: str
    tenant_id: str
    title: str
    category: str
    quantity_needed: int
    min_condition: str = "fair"
    geography: str = "metro-north"
    restrictions: list[str] = field(default_factory=list)
    households_count: int = 1
    urgency: str = "normal"  # "low" | "normal" | "high" | "critical"
    status: str = "open"  # "open" | "matched" | "fulfilled"
    is_fictional: bool = False
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MatchRecommendation:
    id: str
    tenant_id: str
    need_id: str
    resource_id: str
    resource_name: str
    recommended_quantity: int
    score: float
    explanation: list[str]
    status: str = "pending_approval"  # "pending_approval" | "approved" | "rejected"
    approved_by: str | None = None
    approved_at: str | None = None
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PartnerRelationship:
    id: str
    org_a: str
    org_b: str
    org_b_name: str
    status: str = "active"  # "pending" | "active" | "revoked"
    shared_categories: list[str] = field(default_factory=list)
    data_sharing_scope: str = "minimum_necessary"
    is_fictional: bool = False
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TransferProposal:
    id: str
    from_org: str
    to_org: str
    resource_id: str
    resource_name: str
    quantity: int
    status: str = "proposed"  # "proposed" | "approved" | "in_transit" | "received" | "rejected"
    approved_by: str | None = None
    received_by: str | None = None
    receipt_notes: str | None = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DeliveryAssignment:
    id: str
    tenant_id: str
    assignment_type: str  # "pickup" | "delivery"
    reference_id: str  # transfer_id or match_id
    driver_name: str
    scheduled_window: str
    destination: str
    manifest_items: list[dict[str, Any]] = field(default_factory=list)
    status: str = "scheduled"  # "scheduled" | "collected" | "delivered" | "failed" | "rescheduled"
    collection_evidence: str | None = None
    proof_of_delivery: str | None = None
    failure_reason: str | None = None
    movement_history: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ResourceNetworkEngine:
    """In-memory tenant-scoped engine for Phase 5 resource distribution & nonprofit network."""

    def __init__(self, seed_demo: bool = True) -> None:
        self.resources: dict[str, ResourceRecord] = {}
        self.needs: dict[str, ResourceNeed] = {}
        self.matches: dict[str, MatchRecommendation] = {}
        self.partners: dict[str, PartnerRelationship] = {}
        self.transfers: dict[str, TransferProposal] = {}
        self.deliveries: dict[str, DeliveryAssignment] = {}
        self.audit_log: list[dict[str, Any]] = []
        if seed_demo:
            self.seed_fictional_demo()

    def _audit(
        self,
        tenant_id: str,
        actor: str,
        action: str,
        resource_id: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.audit_log.append(
            {
                "id": _new_id("aud"),
                "tenant_id": tenant_id,
                "actor": actor,
                "action": action,
                "resource_id": resource_id,
                "detail": detail or {},
                "timestamp": _now_iso(),
            }
        )

    # ------------------------------------------------------------------
    # PR 26: Universal Resource Engine
    # ------------------------------------------------------------------
    def create_resource(
        self,
        *,
        tenant_id: str,
        name: str,
        kind: str,
        category: str,
        unit: str,
        storage_location: str,
        condition: str,
        quantity_total: int,
        serial_number: str | None = None,
        expiration_date: str | None = None,
        geography: str = "metro-north",
        restrictions: list[str] | None = None,
        estimated_market_value: float = 0.0,
        recorded_contribution_value: float = 0.0,
        source_donation_id: str | None = None,
        actor: str = "staff",
        is_fictional: bool = False,
    ) -> ResourceRecord:
        if kind not in {"lot", "asset"}:
            raise ValueError("kind must be 'lot' or 'asset'")
        if kind == "asset" and quantity_total != 1:
            raise ValueError("Individually tracked asset must have quantity_total == 1")
        if condition not in CONDITION_RANK:
            raise ValueError(f"Unsupported condition: {condition}")
        if quantity_total < 0:
            raise ValueError("quantity_total must be non-negative")

        rec = ResourceRecord(
            id=_new_id("res"),
            tenant_id=tenant_id,
            name=name,
            kind=kind,
            category=category,
            unit=unit,
            storage_location=storage_location,
            condition=condition,
            quantity_total=quantity_total,
            serial_number=serial_number,
            expiration_date=expiration_date,
            geography=geography,
            restrictions=list(restrictions or []),
            estimated_market_value=estimated_market_value,
            recorded_contribution_value=recorded_contribution_value,
            source_donation_id=source_donation_id,
            is_fictional=is_fictional,
        )
        self.resources[rec.id] = rec
        self._audit(
            tenant_id,
            actor,
            "resource.created",
            rec.id,
            {"kind": kind, "category": category, "qty": quantity_total},
        )
        return rec

    def list_resources(self, tenant_id: str, category: str | None = None) -> list[ResourceRecord]:
        items = [r for r in self.resources.values() if r.tenant_id == tenant_id]
        if category:
            items = [r for r in items if r.category == category]
        return items

    def reserve_resource(
        self, tenant_id: str, resource_id: str, quantity: int, actor: str = "staff"
    ) -> ResourceRecord:
        rec = self.resources.get(resource_id)
        if rec is None or rec.tenant_id != tenant_id:
            raise KeyError("Resource not found in tenant")
        if quantity <= 0 or quantity > rec.quantity_available:
            raise ValueError(f"Cannot reserve {quantity}; only {rec.quantity_available} available")
        rec.quantity_reserved += quantity
        self._audit(tenant_id, actor, "resource.reserved", rec.id, {"quantity": quantity})
        return rec

    def reconcile_resource(
        self, tenant_id: str, resource_id: str, actual_total: int, reason: str, actor: str = "staff"
    ) -> ResourceRecord:
        rec = self.resources.get(resource_id)
        if rec is None or rec.tenant_id != tenant_id:
            raise KeyError("Resource not found in tenant")
        if actual_total < rec.quantity_reserved + rec.quantity_distributed:
            raise ValueError("Actual total cannot be less than reserved + distributed quantity")
        previous = rec.quantity_total
        rec.quantity_total = actual_total
        self._audit(
            tenant_id,
            actor,
            "resource.reconciled",
            rec.id,
            {"previous_total": previous, "actual_total": actual_total, "reason": reason},
        )
        return rec

    # ------------------------------------------------------------------
    # PR 27: Resource Matching Engine (human approval required)
    # ------------------------------------------------------------------
    def create_need(
        self,
        *,
        tenant_id: str,
        title: str,
        category: str,
        quantity_needed: int,
        min_condition: str = "fair",
        geography: str = "metro-north",
        restrictions: list[str] | None = None,
        households_count: int = 1,
        urgency: str = "normal",
        actor: str = "staff",
        is_fictional: bool = False,
    ) -> ResourceNeed:
        if min_condition not in CONDITION_RANK:
            raise ValueError(f"Unsupported min_condition: {min_condition}")
        need = ResourceNeed(
            id=_new_id("need"),
            tenant_id=tenant_id,
            title=title,
            category=category,
            quantity_needed=quantity_needed,
            min_condition=min_condition,
            geography=geography,
            restrictions=list(restrictions or []),
            households_count=households_count,
            urgency=urgency,
            is_fictional=is_fictional,
        )
        self.needs[need.id] = need
        self._audit(
            tenant_id,
            actor,
            "need.created",
            need.id,
            {"category": category, "qty": quantity_needed},
        )
        return need

    def recommend_matches(self, tenant_id: str, need_id: str) -> list[MatchRecommendation]:
        need = self.needs.get(need_id)
        if need is None or need.tenant_id != tenant_id:
            raise KeyError("Need not found in tenant")

        recommendations: list[MatchRecommendation] = []
        min_rank = CONDITION_RANK[need.min_condition]

        for res in self.list_resources(tenant_id, category=need.category):
            if res.quantity_available <= 0:
                continue
            res_rank = CONDITION_RANK[res.condition]
            if res_rank < min_rank:
                continue
            if any(r in res.restrictions for r in need.restrictions):
                continue

            score = 0.5
            reasons: list[str] = [
                f"Category match: {res.category}",
                f"Condition '{res.condition}' meets minimum '{need.min_condition}'",
            ]
            qty = min(need.quantity_needed, res.quantity_available)
            coverage = qty / max(1, need.quantity_needed)
            score += 0.3 * coverage
            reasons.append(
                f"Covers {qty}/{need.quantity_needed} {res.unit} ({int(coverage * 100)}%)"
            )

            if res.geography == need.geography:
                score += 0.2
                reasons.append(f"Same geography: {res.geography}")
            else:
                reasons.append(
                    f"Cross-zone transfer required ({res.geography} -> {need.geography})"
                )

            rec = MatchRecommendation(
                id=_new_id("match"),
                tenant_id=tenant_id,
                need_id=need.id,
                resource_id=res.id,
                resource_name=res.name,
                recommended_quantity=qty,
                score=round(min(1.0, score), 3),
                explanation=reasons,
            )
            self.matches[rec.id] = rec
            recommendations.append(rec)

        recommendations.sort(key=lambda m: m.score, reverse=True)
        return recommendations

    def approve_match(self, tenant_id: str, match_id: str, approver: str) -> MatchRecommendation:
        if not approver or not approver.strip():
            raise ValueError("Authorized human approver is required for allocation")
        match = self.matches.get(match_id)
        if match is None or match.tenant_id != tenant_id:
            raise KeyError("Match recommendation not found in tenant")
        if match.status != "pending_approval":
            raise ValueError(f"Match is already {match.status}")

        self.reserve_resource(
            tenant_id, match.resource_id, match.recommended_quantity, actor=approver
        )
        match.status = "approved"
        match.approved_by = approver
        match.approved_at = _now_iso()
        need = self.needs.get(match.need_id)
        if need is not None:
            need.status = "matched"
        self._audit(
            tenant_id,
            approver,
            "match.approved",
            match.id,
            {"resource_id": match.resource_id, "quantity": match.recommended_quantity},
        )
        return match

    # ------------------------------------------------------------------
    # PR 28: Partner Organization Network
    # ------------------------------------------------------------------
    def register_partner(
        self,
        *,
        org_a: str,
        org_b: str,
        org_b_name: str,
        shared_categories: list[str],
        actor: str = "admin",
        is_fictional: bool = False,
    ) -> PartnerRelationship:
        rel = PartnerRelationship(
            id=_new_id("prt"),
            org_a=org_a,
            org_b=org_b,
            org_b_name=org_b_name,
            status="active",
            shared_categories=list(shared_categories),
            is_fictional=is_fictional,
        )
        self.partners[rel.id] = rel
        self._audit(
            org_a,
            actor,
            "partner.registered",
            rel.id,
            {"partner_org": org_b, "categories": shared_categories},
        )
        return rel

    def _has_active_partner_permission(self, from_org: str, to_org: str, category: str) -> bool:
        for rel in self.partners.values():
            if rel.status != "active":
                continue
            pair_matches = (rel.org_a == from_org and rel.org_b == to_org) or (
                rel.org_a == to_org and rel.org_b == from_org
            )
            if pair_matches and (not rel.shared_categories or category in rel.shared_categories):
                return True
        return False

    def propose_transfer(
        self, *, from_org: str, to_org: str, resource_id: str, quantity: int, actor: str = "staff"
    ) -> TransferProposal:
        res = self.resources.get(resource_id)
        if res is None or res.tenant_id != from_org:
            raise KeyError("Resource not found in source organization")
        if not self._has_active_partner_permission(from_org, to_org, res.category):
            raise PermissionError(
                f"No active partner agreement between {from_org} and {to_org} for category '{res.category}'"
            )
        if quantity <= 0 or quantity > res.quantity_available:
            raise ValueError("Requested transfer quantity exceeds available inventory")

        proposal = TransferProposal(
            id=_new_id("xfr"),
            from_org=from_org,
            to_org=to_org,
            resource_id=res.id,
            resource_name=res.name,
            quantity=quantity,
        )
        self.transfers[proposal.id] = proposal
        self._audit(
            from_org,
            actor,
            "transfer.proposed",
            proposal.id,
            {"to_org": to_org, "quantity": quantity},
        )
        return proposal

    def approve_transfer(self, from_org: str, transfer_id: str, approver: str) -> TransferProposal:
        proposal = self.transfers.get(transfer_id)
        if proposal is None or proposal.from_org != from_org:
            raise KeyError("Transfer proposal not found for organization")
        if proposal.status != "proposed":
            raise ValueError(f"Transfer is already {proposal.status}")
        self.reserve_resource(from_org, proposal.resource_id, proposal.quantity, actor=approver)
        proposal.status = "approved"
        proposal.approved_by = approver
        proposal.updated_at = _now_iso()
        self._audit(
            from_org, approver, "transfer.approved", proposal.id, {"to_org": proposal.to_org}
        )
        return proposal

    def confirm_transfer_receipt(
        self, to_org: str, transfer_id: str, receiver: str, notes: str = ""
    ) -> TransferProposal:
        proposal = self.transfers.get(transfer_id)
        if proposal is None or proposal.to_org != to_org:
            raise KeyError("Transfer proposal not found for receiving organization")
        if proposal.status not in {"approved", "in_transit"}:
            raise ValueError(f"Cannot confirm receipt while transfer is {proposal.status}")

        res = self.resources.get(proposal.resource_id)
        if res is not None:
            res.quantity_reserved = max(0, res.quantity_reserved - proposal.quantity)
            res.quantity_distributed += proposal.quantity

        proposal.status = "received"
        proposal.received_by = receiver
        proposal.receipt_notes = notes
        proposal.updated_at = _now_iso()
        self._audit(
            to_org,
            receiver,
            "transfer.received",
            proposal.id,
            {"from_org": proposal.from_org, "notes": notes},
        )
        return proposal

    # ------------------------------------------------------------------
    # PR 29: Logistics and Delivery Operations
    # ------------------------------------------------------------------
    def create_delivery_assignment(
        self,
        *,
        tenant_id: str,
        assignment_type: str,
        reference_id: str,
        driver_name: str,
        scheduled_window: str,
        destination: str,
        manifest_items: list[dict[str, Any]],
        actor: str = "dispatcher",
    ) -> DeliveryAssignment:
        if assignment_type not in {"pickup", "delivery"}:
            raise ValueError("assignment_type must be 'pickup' or 'delivery'")
        assignment = DeliveryAssignment(
            id=_new_id("dlv"),
            tenant_id=tenant_id,
            assignment_type=assignment_type,
            reference_id=reference_id,
            driver_name=driver_name,
            scheduled_window=scheduled_window,
            destination=destination,
            manifest_items=manifest_items,
            movement_history=[
                {
                    "status": "scheduled",
                    "actor": actor,
                    "timestamp": _now_iso(),
                    "note": "Assignment created",
                }
            ],
        )
        self.deliveries[assignment.id] = assignment
        self._audit(
            tenant_id,
            actor,
            "delivery.scheduled",
            assignment.id,
            {"driver": driver_name, "type": assignment_type},
        )
        return assignment

    def update_delivery_status(
        self,
        *,
        tenant_id: str,
        delivery_id: str,
        status: str,
        actor: str,
        evidence: str | None = None,
        failure_reason: str | None = None,
        new_window: str | None = None,
    ) -> DeliveryAssignment:
        if status not in {"collected", "delivered", "failed", "rescheduled"}:
            raise ValueError(f"Unsupported delivery status: {status}")
        assignment = self.deliveries.get(delivery_id)
        if assignment is None or assignment.tenant_id != tenant_id:
            raise KeyError("Delivery assignment not found in tenant")

        assignment.status = status
        if status == "collected" and evidence:
            assignment.collection_evidence = evidence
        if status == "delivered" and evidence:
            assignment.proof_of_delivery = evidence
        if status == "failed":
            assignment.failure_reason = failure_reason or "Unspecified delivery failure"
        if status == "rescheduled" and new_window:
            assignment.scheduled_window = new_window

        assignment.movement_history.append(
            {
                "status": status,
                "actor": actor,
                "timestamp": _now_iso(),
                "evidence": evidence,
                "failure_reason": failure_reason,
                "new_window": new_window,
            }
        )
        self._audit(
            tenant_id,
            actor,
            f"delivery.{status}",
            assignment.id,
            {"evidence": evidence, "failure_reason": failure_reason},
        )
        return assignment

    # ------------------------------------------------------------------
    # PR 30: Donation and Impact Reporting (Tenant-Scoped)
    # ------------------------------------------------------------------
    def get_impact_report(self, tenant_id: str) -> dict[str, Any]:
        tenant_resources = self.list_resources(tenant_id)
        tenant_needs = [n for n in self.needs.values() if n.tenant_id == tenant_id]
        tenant_transfers = [
            t for t in self.transfers.values() if t.from_org == tenant_id or t.to_org == tenant_id
        ]
        tenant_deliveries = [d for d in self.deliveries.values() if d.tenant_id == tenant_id]
        tenant_audits = [a for a in self.audit_log if a["tenant_id"] == tenant_id]

        total_lots = sum(1 for r in tenant_resources if r.kind == "lot")
        total_assets = sum(1 for r in tenant_resources if r.kind == "asset")
        qty_available = sum(r.quantity_available for r in tenant_resources)
        qty_reserved = sum(r.quantity_reserved for r in tenant_resources)
        qty_distributed = sum(r.quantity_distributed for r in tenant_resources)

        estimated_mv = round(sum(r.estimated_market_value for r in tenant_resources), 2)
        recorded_cv = round(sum(r.recorded_contribution_value for r in tenant_resources), 2)

        partner_orgs = {
            t.to_org
            for t in tenant_transfers
            if t.from_org == tenant_id and t.status in {"approved", "in_transit", "received"}
        }
        households_served = sum(
            n.households_count for n in tenant_needs if n.status in {"matched", "fulfilled"}
        )
        completed_deliveries = sum(1 for d in tenant_deliveries if d.status == "delivered")
        failed_deliveries = sum(1 for d in tenant_deliveries if d.status == "failed")
        attempted = completed_deliveries + failed_deliveries
        collection_efficiency_pct = (
            round((completed_deliveries / attempted) * 100.0, 1) if attempted > 0 else 100.0
        )

        return {
            "tenant_id": tenant_id,
            "inventory": {
                "total_lots": total_lots,
                "total_assets": total_assets,
                "quantity_available": qty_available,
                "quantity_reserved": qty_reserved,
                "quantity_distributed": qty_distributed,
            },
            "valuation": {
                "estimated_market_value_usd": estimated_mv,
                "recorded_contribution_value_usd": recorded_cv,
                "actual_financial_transactions_usd": 0.0,
                "valuation_note": "Estimated market value and recorded contribution value are tracked separately from actual financial transactions.",
            },
            "impact": {
                "partner_orgs_supported": len(partner_orgs),
                "households_served": households_served,
                "completed_deliveries": completed_deliveries,
                "failed_deliveries": failed_deliveries,
                "collection_efficiency_pct": collection_efficiency_pct,
            },
            "audit_events_count": len(tenant_audits),
            "reconciled_at": _now_iso(),
        }

    def get_snapshot(self, tenant_id: str = "org-harborlight-demo") -> dict[str, Any]:
        return {
            "tenant_id": tenant_id,
            "resources": [r.to_dict() for r in self.list_resources(tenant_id)],
            "needs": [n.to_dict() for n in self.needs.values() if n.tenant_id == tenant_id],
            "matches": [m.to_dict() for m in self.matches.values() if m.tenant_id == tenant_id],
            "partners": [
                p.to_dict()
                for p in self.partners.values()
                if p.org_a == tenant_id or p.org_b == tenant_id
            ],
            "transfers": [
                t.to_dict()
                for t in self.transfers.values()
                if t.from_org == tenant_id or t.to_org == tenant_id
            ],
            "deliveries": [
                d.to_dict() for d in self.deliveries.values() if d.tenant_id == tenant_id
            ],
            "impact_report": self.get_impact_report(tenant_id),
        }

    def seed_fictional_demo(self) -> None:
        tenant = "org-harborlight-demo"
        r1 = self.create_resource(
            tenant_id=tenant,
            name="Winter Coat Assortment (Fictional)",
            kind="lot",
            category="clothing",
            unit="coats",
            storage_location="Warehouse A / Bay 2",
            condition="good",
            quantity_total=45,
            geography="metro-north",
            estimated_market_value=1800.0,
            recorded_contribution_value=1350.0,
            source_donation_id="don-movingon-101",
            actor="seed",
            is_fictional=True,
        )
        r2 = self.create_resource(
            tenant_id=tenant,
            name="Refurbished Laptop Dell-5420 (Fictional)",
            kind="asset",
            category="electronics",
            unit="unit",
            storage_location="Secure Cage B1",
            condition="good",
            quantity_total=1,
            serial_number="SN-HL-DEMO-5420",
            geography="metro-north",
            estimated_market_value=450.0,
            recorded_contribution_value=350.0,
            source_donation_id="don-movingon-102",
            actor="seed",
            is_fictional=True,
        )
        self.create_resource(
            tenant_id=tenant,
            name="Family Hygiene Kits (Fictional)",
            kind="lot",
            category="hygiene_supplies",
            unit="kits",
            storage_location="Warehouse A / Shelf 4",
            condition="new",
            quantity_total=120,
            expiration_date="2027-06-30",
            geography="metro-south",
            estimated_market_value=2400.0,
            recorded_contribution_value=2400.0,
            source_donation_id="don-movingon-103",
            actor="seed",
            is_fictional=True,
        )

        need = self.create_need(
            tenant_id=tenant,
            title="Northside Shelter Winter Outerwear Request (Fictional)",
            category="clothing",
            quantity_needed=20,
            min_condition="fair",
            geography="metro-north",
            households_count=12,
            urgency="high",
            actor="seed",
            is_fictional=True,
        )
        self.recommend_matches(tenant, need.id)

        self.register_partner(
            org_a=tenant,
            org_b="org-beacon-shelter-demo",
            org_b_name="Beacon Family Shelter (Fictional)",
            shared_categories=["clothing", "hygiene_supplies", "electronics"],
            actor="seed",
            is_fictional=True,
        )
        xfr = self.propose_transfer(
            from_org=tenant,
            to_org="org-beacon-shelter-demo",
            resource_id=r1.id,
            quantity=10,
            actor="seed",
        )
        self.approve_transfer(tenant, xfr.id, approver="ops-lead-demo")
        dlv = self.create_delivery_assignment(
            tenant_id=tenant,
            assignment_type="delivery",
            reference_id=xfr.id,
            driver_name="Alex Rivera (Volunteer)",
            scheduled_window="2026-12-16 09:00-11:00",
            destination="Beacon Family Shelter Dock B",
            manifest_items=[{"resource_id": r1.id, "name": r1.name, "quantity": 10}],
            actor="seed",
        )
        self.update_delivery_status(
            tenant_id=tenant,
            delivery_id=dlv.id,
            status="delivered",
            actor="Alex Rivera (Volunteer)",
            evidence="POD-SIG-8821",
        )
        self.confirm_transfer_receipt(
            "org-beacon-shelter-demo",
            xfr.id,
            receiver="shelter-coord-demo",
            notes="10 coats received in good condition",
        )
        _ = r2


_DEFAULT_ENGINE: ResourceNetworkEngine | None = None


def get_resource_network_engine() -> ResourceNetworkEngine:
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        _DEFAULT_ENGINE = ResourceNetworkEngine(seed_demo=True)
    return _DEFAULT_ENGINE
