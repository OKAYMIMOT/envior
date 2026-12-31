"""PR 1.16 — Donation and inventory rules engine.

Enforces strict Harborlight donation-to-inventory invariants:
1. A submitted donation is not accepted stock.
2. A planned pickup is not a completed collection.
3. A collected item is not necessarily accepted.
4. Only physically received and accepted quantities may enter available inventory.
5. Preserve item-level history through partial acceptance, rejection, damage,
   transfer, and distribution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


VALID_STAGES = (
    "submitted",
    "pickup_planned",
    "collected",
    "received_pending_inspection",
    "inspected",
)

STAGE_ORDER = {stage: idx for idx, stage in enumerate(VALID_STAGES)}

INVENTORY_MUTATION_EVENTS = ("damage", "transfer", "distribution")


@dataclass(frozen=True)
class DonationInventoryRule:
    rule_id: str
    title: str
    statement: str
    invariant: str
    enforcement: str = "blocking"

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "statement": self.statement,
            "invariant": self.invariant,
            "enforcement": self.enforcement,
        }


CANONICAL_RULES: tuple[DonationInventoryRule, ...] = (
    DonationInventoryRule(
        rule_id="DI-001",
        title="Submitted donation is not accepted stock",
        statement="A submitted donation is not accepted stock.",
        invariant="available_inventory_qty MUST remain 0 while stage == 'submitted'.",
    ),
    DonationInventoryRule(
        rule_id="DI-002",
        title="Planned pickup is not completed collection",
        statement="A planned pickup is not a completed collection.",
        invariant="collected_qty MUST remain 0 while stage == 'pickup_planned'.",
    ),
    DonationInventoryRule(
        rule_id="DI-003",
        title="Collected item is not necessarily accepted",
        statement="A collected item is not necessarily accepted.",
        invariant="accepted_qty and available_inventory_qty MUST remain 0 until physical receipt and inspection.",
    ),
    DonationInventoryRule(
        rule_id="DI-004",
        title="Only physically received and accepted quantities enter available inventory",
        statement="Only physically received and accepted quantities may enter available inventory.",
        invariant="available_inventory_qty increases ONLY by inspected accepted_qty <= received_qty.",
    ),
    DonationInventoryRule(
        rule_id="DI-005",
        title="Preserve immutable item-level history",
        statement="Preserve item-level history through partial acceptance, rejection, damage, transfer, and distribution.",
        invariant="Every stage change, partial acceptance, rejection, damage, transfer, and distribution appends an immutable ledger entry.",
    ),
)


@dataclass
class ItemHistoryEvent:
    event_id: str
    item_id: str
    event_type: str
    stage: str
    actor: str
    timestamp: str
    quantity: int
    available_inventory_after: int
    notes: str = ""
    rule_checked: str = "DI-005"

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "item_id": self.item_id,
            "event_type": self.event_type,
            "stage": self.stage,
            "actor": self.actor,
            "timestamp": self.timestamp,
            "quantity": self.quantity,
            "available_inventory_after": self.available_inventory_after,
            "notes": self.notes,
            "rule_checked": self.rule_checked,
        }


@dataclass
class DonationInventoryItem:
    item_id: str
    organization_id: str
    source_system: str
    item_name: str
    category: str
    stage: str
    submitted_qty: int
    collected_qty: int = 0
    received_qty: int = 0
    accepted_qty: int = 0
    rejected_qty: int = 0
    damaged_qty: int = 0
    transferred_qty: int = 0
    distributed_qty: int = 0
    available_inventory_qty: int = 0
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    history: list[ItemHistoryEvent] = field(default_factory=list)

    @property
    def uninspected_received_qty(self) -> int:
        inspected_total = self.accepted_qty + self.rejected_qty + self.damaged_qty
        return max(0, self.received_qty - inspected_total)

    def to_dict(self, include_history: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "item_id": self.item_id,
            "organization_id": self.organization_id,
            "source_system": self.source_system,
            "item_name": self.item_name,
            "category": self.category,
            "stage": self.stage,
            "submitted_qty": self.submitted_qty,
            "collected_qty": self.collected_qty,
            "received_qty": self.received_qty,
            "accepted_qty": self.accepted_qty,
            "rejected_qty": self.rejected_qty,
            "damaged_qty": self.damaged_qty,
            "transferred_qty": self.transferred_qty,
            "distributed_qty": self.distributed_qty,
            "available_inventory_qty": self.available_inventory_qty,
            "uninspected_received_qty": self.uninspected_received_qty,
            "history_count": len(self.history),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        if include_history:
            data["history"] = [ev.to_dict() for ev in self.history]
        return data


class DonationInventoryRulesEngine:
    """Enforces donation lifecycle and inventory accounting invariants."""

    def __init__(self, seed: bool = True) -> None:
        self._items: dict[str, DonationInventoryItem] = {}
        self._violations_blocked: int = 0
        if seed:
            self._seed_examples()

    def _seed_examples(self) -> None:
        # 1. Partial acceptance + distribution + damage history
        coats = self.create_donation_item(
            organization_id="org-harborlight-main",
            source_system="movingon",
            item_name="Winter Coats (Assorted Sizes)",
            category="clothing",
            submitted_qty=20,
            actor="movingon-webhook",
            notes="Submitted via MovingOn intake event",
        )
        cid = coats["item_id"]
        self.plan_pickup(cid, actor="dispatch-lead", notes="Pickup scheduled for Tuesday 09:00")
        self.record_collection(
            cid, collected_qty=18, actor="driver-04", notes="2 items unavailable at pickup"
        )
        self.record_receipt(
            cid, received_qty=18, actor="warehouse-intake", notes="Physically received at Dock B"
        )
        self.inspect_and_accept(
            cid,
            accepted_qty=14,
            rejected_qty=2,
            damaged_qty=2,
            actor="qa-inspector",
            notes="Partial acceptance: 14 clean, 2 rejected (soiled), 2 damaged zippers",
        )
        self.record_inventory_event(
            cid,
            event_type="distribution",
            quantity=5,
            actor="case-worker-1",
            notes="Distributed to family shelter intake",
        )

        # 2. Planned pickup — NOT completed collection, 0 available stock
        pallets = self.create_donation_item(
            organization_id="org-harborlight-main",
            source_system="movingon",
            item_name="Canned Food Pallets",
            category="food",
            submitted_qty=12,
            actor="movingon-webhook",
            notes="Donor submitted 12 pallets",
        )
        self.plan_pickup(
            pallets["item_id"], actor="dispatch-lead", notes="Truck assigned; not yet collected"
        )

        # 3. Collected in transit — NOT yet received or accepted, 0 available stock
        beds = self.create_donation_item(
            organization_id="org-harborlight-west",
            source_system="direct_portal",
            item_name="Twin Mattress & Frame Sets",
            category="furniture",
            submitted_qty=6,
            actor="intake-coordinator",
            notes="Direct nonprofit portal submission",
        )
        self.plan_pickup(beds["item_id"], actor="dispatch-lead", notes="Van dispatched")
        self.record_collection(
            beds["item_id"],
            collected_qty=6,
            actor="driver-02",
            notes="Loaded onto van; pending warehouse receipt",
        )

    def list_rules(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in CANONICAL_RULES]

    def _get_item(self, item_id: str) -> DonationInventoryItem:
        item = self._items.get(item_id)
        if item is None:
            raise KeyError(f"Donation item '{item_id}' not found.")
        return item

    def _append_history(
        self,
        item: DonationInventoryItem,
        *,
        event_type: str,
        actor: str,
        quantity: int,
        notes: str,
        rule_checked: str,
    ) -> ItemHistoryEvent:
        now = _utc_now()
        item.updated_at = now
        ev = ItemHistoryEvent(
            event_id=f"ev-{uuid4().hex[:10]}",
            item_id=item.item_id,
            event_type=event_type,
            stage=item.stage,
            actor=actor,
            timestamp=now,
            quantity=quantity,
            available_inventory_after=item.available_inventory_qty,
            notes=notes,
            rule_checked=rule_checked,
        )
        item.history.append(ev)
        return ev

    def create_donation_item(
        self,
        *,
        organization_id: str,
        source_system: str,
        item_name: str,
        category: str,
        submitted_qty: int,
        actor: str = "intake-system",
        notes: str = "",
    ) -> dict[str, Any]:
        if submitted_qty <= 0:
            self._violations_blocked += 1
            raise ValueError("submitted_qty must be a positive integer.")
        if not item_name.strip():
            self._violations_blocked += 1
            raise ValueError("item_name is required.")

        item_id = f"don-{uuid4().hex[:8]}"
        item = DonationInventoryItem(
            item_id=item_id,
            organization_id=organization_id.strip() or "default-org",
            source_system=source_system.strip() or "direct",
            item_name=item_name.strip(),
            category=category.strip() or "general",
            stage="submitted",
            submitted_qty=submitted_qty,
            available_inventory_qty=0,
        )
        self._append_history(
            item,
            event_type="submitted",
            actor=actor,
            quantity=submitted_qty,
            notes=notes or "Donation submitted (not accepted stock).",
            rule_checked="DI-001",
        )
        self._items[item_id] = item
        return item.to_dict(include_history=True)

    def plan_pickup(
        self,
        item_id: str,
        *,
        actor: str = "dispatcher",
        notes: str = "",
    ) -> dict[str, Any]:
        item = self._get_item(item_id)
        if item.stage != "submitted":
            self._violations_blocked += 1
            raise ValueError(
                f"DI-002 violation: cannot plan pickup from stage '{item.stage}'. Must be 'submitted'."
            )
        item.stage = "pickup_planned"
        self._append_history(
            item,
            event_type="pickup_planned",
            actor=actor,
            quantity=item.submitted_qty,
            notes=notes or "Pickup planned (not completed collection).",
            rule_checked="DI-002",
        )
        return item.to_dict(include_history=True)

    def record_collection(
        self,
        item_id: str,
        *,
        collected_qty: int,
        actor: str = "driver",
        notes: str = "",
    ) -> dict[str, Any]:
        item = self._get_item(item_id)
        if item.stage not in ("submitted", "pickup_planned"):
            self._violations_blocked += 1
            raise ValueError(
                f"DI-003 violation: cannot record collection from stage '{item.stage}'."
            )
        if collected_qty <= 0 or collected_qty > item.submitted_qty:
            self._violations_blocked += 1
            raise ValueError(
                f"DI-003 violation: collected_qty ({collected_qty}) must be between 1 and submitted_qty ({item.submitted_qty})."
            )
        item.stage = "collected"
        item.collected_qty = collected_qty
        self._append_history(
            item,
            event_type="collected",
            actor=actor,
            quantity=collected_qty,
            notes=notes or "Item collected (not yet received or accepted).",
            rule_checked="DI-003",
        )
        return item.to_dict(include_history=True)

    def record_receipt(
        self,
        item_id: str,
        *,
        received_qty: int,
        actor: str = "warehouse-receiver",
        notes: str = "",
    ) -> dict[str, Any]:
        item = self._get_item(item_id)
        if item.stage != "collected":
            self._violations_blocked += 1
            raise ValueError(
                f"DI-004 violation: physical receipt requires stage 'collected', got '{item.stage}'."
            )
        if received_qty <= 0 or received_qty > item.collected_qty:
            self._violations_blocked += 1
            raise ValueError(
                f"DI-004 violation: received_qty ({received_qty}) must be between 1 and collected_qty ({item.collected_qty})."
            )
        item.stage = "received_pending_inspection"
        item.received_qty = received_qty
        self._append_history(
            item,
            event_type="received",
            actor=actor,
            quantity=received_qty,
            notes=notes or "Physically received; awaiting inspection before inventory credit.",
            rule_checked="DI-004",
        )
        return item.to_dict(include_history=True)

    def inspect_and_accept(
        self,
        item_id: str,
        *,
        accepted_qty: int = 0,
        rejected_qty: int = 0,
        damaged_qty: int = 0,
        actor: str = "inspector",
        notes: str = "",
    ) -> dict[str, Any]:
        item = self._get_item(item_id)
        if item.stage not in ("received_pending_inspection", "inspected"):
            self._violations_blocked += 1
            raise ValueError(
                f"DI-004 violation: only physically received items may be inspected/accepted (current stage: '{item.stage}')."
            )
        if accepted_qty < 0 or rejected_qty < 0 or damaged_qty < 0:
            self._violations_blocked += 1
            raise ValueError("Inspection quantities must be non-negative.")

        batch_total = accepted_qty + rejected_qty + damaged_qty
        if batch_total <= 0:
            self._violations_blocked += 1
            raise ValueError(
                "At least one of accepted_qty, rejected_qty, or damaged_qty must be > 0."
            )

        if batch_total > item.uninspected_received_qty:
            self._violations_blocked += 1
            raise ValueError(
                f"DI-004 violation: inspected batch ({batch_total}) exceeds uninspected received quantity ({item.uninspected_received_qty})."
            )

        item.stage = "inspected"
        item.accepted_qty += accepted_qty
        item.rejected_qty += rejected_qty
        item.damaged_qty += damaged_qty
        # ONLY physically received and accepted quantities enter available inventory
        item.available_inventory_qty += accepted_qty

        if accepted_qty > 0:
            ev_type = (
                "partial_acceptance"
                if (rejected_qty > 0 or damaged_qty > 0 or item.uninspected_received_qty > 0)
                else "full_acceptance"
            )
            self._append_history(
                item,
                event_type=ev_type,
                actor=actor,
                quantity=accepted_qty,
                notes=notes or f"Accepted {accepted_qty} into available inventory.",
                rule_checked="DI-004",
            )
        if rejected_qty > 0:
            self._append_history(
                item,
                event_type="rejection",
                actor=actor,
                quantity=rejected_qty,
                notes=notes or f"Rejected {rejected_qty} during inspection.",
                rule_checked="DI-005",
            )
        if damaged_qty > 0:
            self._append_history(
                item,
                event_type="damage",
                actor=actor,
                quantity=damaged_qty,
                notes=notes or f"Marked {damaged_qty} damaged during inspection.",
                rule_checked="DI-005",
            )

        return item.to_dict(include_history=True)

    def record_inventory_event(
        self,
        item_id: str,
        *,
        event_type: str,
        quantity: int,
        actor: str = "ops-staff",
        notes: str = "",
    ) -> dict[str, Any]:
        item = self._get_item(item_id)
        if event_type not in INVENTORY_MUTATION_EVENTS:
            self._violations_blocked += 1
            raise ValueError(
                f"Invalid inventory event_type '{event_type}'. Must be one of {INVENTORY_MUTATION_EVENTS}."
            )
        if item.stage != "inspected" or item.available_inventory_qty <= 0:
            self._violations_blocked += 1
            raise ValueError(
                f"DI-004 violation: cannot record '{event_type}' when available_inventory_qty is {item.available_inventory_qty} (stage: '{item.stage}')."
            )
        if quantity <= 0 or quantity > item.available_inventory_qty:
            self._violations_blocked += 1
            raise ValueError(
                f"DI-005 violation: quantity ({quantity}) exceeds available_inventory_qty ({item.available_inventory_qty})."
            )

        item.available_inventory_qty -= quantity
        if event_type == "damage":
            item.damaged_qty += quantity
        elif event_type == "transfer":
            item.transferred_qty += quantity
        elif event_type == "distribution":
            item.distributed_qty += quantity

        self._append_history(
            item,
            event_type=event_type,
            actor=actor,
            quantity=quantity,
            notes=notes or f"Recorded {event_type} of {quantity} units.",
            rule_checked="DI-005",
        )
        return item.to_dict(include_history=True)

    def evaluate_transition(
        self,
        *,
        current_stage: str,
        proposed_action: str,
        quantity: int = 1,
        available_inventory_qty: int = 0,
        received_qty: int = 0,
    ) -> dict[str, Any]:
        """Dry-run rule evaluation for a proposed donation/inventory action."""
        violations: list[dict[str, str]] = []

        if proposed_action == "add_to_available_inventory":
            if current_stage == "submitted":
                violations.append(
                    {"rule_id": "DI-001", "reason": "A submitted donation is not accepted stock."}
                )
            elif current_stage == "pickup_planned":
                violations.append(
                    {
                        "rule_id": "DI-002",
                        "reason": "A planned pickup is not a completed collection.",
                    }
                )
            elif current_stage == "collected":
                violations.append(
                    {"rule_id": "DI-003", "reason": "A collected item is not necessarily accepted."}
                )
            elif current_stage != "received_pending_inspection" and current_stage != "inspected":
                violations.append(
                    {
                        "rule_id": "DI-004",
                        "reason": "Only physically received and accepted quantities may enter available inventory.",
                    }
                )
            if quantity > received_qty:
                violations.append(
                    {
                        "rule_id": "DI-004",
                        "reason": f"Requested quantity ({quantity}) exceeds physically received quantity ({received_qty}).",
                    }
                )
        elif proposed_action in INVENTORY_MUTATION_EVENTS and (
            current_stage != "inspected" or available_inventory_qty < quantity
        ):
            violations.append(
                {
                    "rule_id": "DI-004",
                    "reason": f"Cannot execute '{proposed_action}' for {quantity} units with available_inventory_qty={available_inventory_qty} at stage '{current_stage}'.",
                }
            )

        return {
            "allowed": len(violations) == 0,
            "current_stage": current_stage,
            "proposed_action": proposed_action,
            "quantity": quantity,
            "violations": violations,
        }

    def list_items(self) -> list[dict[str, Any]]:
        return [item.to_dict(include_history=False) for item in self._items.values()]

    def get_item_history(self, item_id: str) -> dict[str, Any]:
        item = self._get_item(item_id)
        return item.to_dict(include_history=True)

    def summary(self) -> dict[str, Any]:
        items = list(self._items.values())
        return {
            "pr": "PR 1.16",
            "title": "Donation and inventory rules",
            "rules_count": len(CANONICAL_RULES),
            "total_items": len(items),
            "total_submitted_qty": sum(i.submitted_qty for i in items),
            "total_collected_qty": sum(i.collected_qty for i in items),
            "total_received_qty": sum(i.received_qty for i in items),
            "total_accepted_qty": sum(i.accepted_qty for i in items),
            "total_available_inventory_qty": sum(i.available_inventory_qty for i in items),
            "total_rejected_qty": sum(i.rejected_qty for i in items),
            "total_damaged_qty": sum(i.damaged_qty for i in items),
            "total_transferred_qty": sum(i.transferred_qty for i in items),
            "total_distributed_qty": sum(i.distributed_qty for i in items),
            "violations_blocked": self._violations_blocked,
            "stage_breakdown": {
                stage: sum(1 for i in items if i.stage == stage) for stage in VALID_STAGES
            },
        }


donation_inventory_rules_engine = DonationInventoryRulesEngine(seed=True)
