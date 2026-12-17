"""Thread-safe Donor and Donation Management Service (PR QA-31)."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.donation_models import (
    AcknowledgmentRequest,
    AcknowledgmentType,
    Donation,
    DonationCreate,
    DonationLineItem,
    DonationReceiveRequest,
    DonationReport,
    DonationSource,
    DonationStatus,
    DonationType,
    Donor,
    DonorAcknowledgment,
    DonorCreate,
    DonorType,
    DonorUpdate,
    InventoryConversionRequest,
    InventoryReconciliationItem,
)
from app.inventory_models import InventoryLotCreate, MovementType, SourceType
from app.inventory_service import InventoryService, inventory_service as default_inventory_service


NON_TAX_DISCLAIMER = (
    "This acknowledgment confirms receipt of your donation only. "
    "Harborlight Big Bear Food Bank makes no tax-deductibility determination "
    "and this document is not an official tax receipt."
)

TAX_PROCESS_DISCLAIMER = (
    "Issued under an approved organizational tax-receipt process. "
    "Consult a qualified tax advisor regarding deductibility."
)


class DonationError(Exception):
    """Base error for donor and donation operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class DonorNotFoundError(DonationError):
    def __init__(self, donor_id: str) -> None:
        super().__init__(f"Donor '{donor_id}' not found", status_code=404)


class DonationNotFoundError(DonationError):
    def __init__(self, donation_id: str) -> None:
        super().__init__(f"Donation '{donation_id}' not found", status_code=404)


class AuthorizationPolicyError(DonationError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=403)


class DonationService:
    """In-memory thread-safe donor registry & donation management service."""

    def __init__(self, inv_service: Optional[InventoryService] = None) -> None:
        self._lock = threading.RLock()
        self._inventory = inv_service or default_inventory_service
        self._donors: Dict[str, Donor] = {}
        self._donations: Dict[str, Donation] = {}
        self._acknowledgments: Dict[str, DonorAcknowledgment] = {}

    def reset(self) -> None:
        with self._lock:
            self._donors.clear()
            self._donations.clear()
            self._acknowledgments.clear()

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Donor Management (strictly separated from household intake records)
    # ------------------------------------------------------------------

    def create_donor(self, payload: DonorCreate) -> Donor:
        with self._lock:
            now = self._now()
            donor = Donor(
                id=f"dnr-{uuid.uuid4().hex[:10]}",
                record_domain="donor_registry",
                name=payload.name.strip(),
                donor_type=payload.donor_type,
                contact_email=payload.contact_email,
                contact_phone=payload.contact_phone,
                organization_name=payload.organization_name,
                mailing_address=payload.mailing_address,
                authorized_for_reporting=payload.authorized_for_reporting,
                authorized_for_acknowledgment=payload.authorized_for_acknowledgment,
                notes=payload.notes,
                created_at=now,
                updated_at=now,
            )
            self._donors[donor.id] = donor
            return donor.model_copy(deep=True)

    def get_donor(self, donor_id: str) -> Donor:
        with self._lock:
            donor = self._donors.get(donor_id)
            if not donor:
                raise DonorNotFoundError(donor_id)
            return donor.model_copy(deep=True)

    def list_donors(
        self,
        donor_type: Optional[DonorType] = None,
        authorized_for_reporting: Optional[bool] = None,
    ) -> List[Donor]:
        with self._lock:
            results = list(self._donors.values())
            if donor_type is not None:
                results = [d for d in results if d.donor_type == donor_type]
            if authorized_for_reporting is not None:
                results = [
                    d for d in results if d.authorized_for_reporting == authorized_for_reporting
                ]
            results.sort(key=lambda d: d.created_at, reverse=True)
            return [d.model_copy(deep=True) for d in results]

    def update_donor(self, donor_id: str, payload: DonorUpdate) -> Donor:
        with self._lock:
            donor = self._donors.get(donor_id)
            if not donor:
                raise DonorNotFoundError(donor_id)
            data = payload.model_dump(exclude_unset=True)
            for field, value in data.items():
                setattr(donor, field, value)
            donor.updated_at = self._now()
            return donor.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Donation Creation & Receiving
    # ------------------------------------------------------------------

    def create_donation(self, payload: DonationCreate) -> Donation:
        with self._lock:
            donor = self._donors.get(payload.donor_id)
            if not donor:
                raise DonorNotFoundError(payload.donor_id)

            if payload.donation_type == DonationType.MONETARY:
                if payload.monetary_amount_usd is None or payload.monetary_amount_usd <= 0:
                    raise DonationError(
                        "Monetary donations require a positive monetary_amount_usd."
                    )
                if payload.items:
                    raise DonationError(
                        "Monetary donations cannot include physical line items."
                    )
            else:
                if not payload.items:
                    raise DonationError(
                        f"{payload.donation_type.value} donations require at least one line item."
                    )

            now = self._now()
            items = [
                DonationLineItem(
                    id=f"dli-{uuid.uuid4().hex[:10]}",
                    sku=item.sku.strip(),
                    item_name=item.item_name.strip(),
                    category=item.category,
                    quantity=round(item.quantity, 6),
                    unit_of_measure=item.unit_of_measure,
                    expiration_date=item.expiration_date,
                    storage_location=item.storage_location.strip(),
                    condition=item.condition,
                    lot_number=item.lot_number,
                    notes=item.notes,
                )
                for item in payload.items
            ]

            status = (
                DonationStatus.RECEIVED if payload.receive_immediately else DonationStatus.PLEDGED
            )
            donation = Donation(
                id=f"don-{uuid.uuid4().hex[:10]}",
                donor_id=donor.id,
                donor_name=donor.name,
                donation_type=payload.donation_type,
                donation_source=payload.donation_source,
                source_detail=payload.source_detail,
                status=status,
                items=items,
                monetary_amount_usd=(
                    round(payload.monetary_amount_usd, 2)
                    if payload.monetary_amount_usd is not None
                    else None
                ),
                currency=payload.currency.upper(),
                payment_method=payload.payment_method,
                payment_reference=payload.payment_reference,
                fund_designation=payload.fund_designation,
                received_by=payload.received_by if payload.receive_immediately else None,
                received_at=now if payload.receive_immediately else None,
                notes=payload.notes,
                created_at=now,
                updated_at=now,
            )
            self._donations[donation.id] = donation
            return donation.model_copy(deep=True)

    def get_donation(self, donation_id: str) -> Donation:
        with self._lock:
            donation = self._donations.get(donation_id)
            if not donation:
                raise DonationNotFoundError(donation_id)
            return donation.model_copy(deep=True)

    def list_donations(
        self,
        donor_id: Optional[str] = None,
        donation_type: Optional[DonationType] = None,
        donation_source: Optional[DonationSource] = None,
        status: Optional[DonationStatus] = None,
    ) -> List[Donation]:
        with self._lock:
            results = list(self._donations.values())
            if donor_id is not None:
                results = [d for d in results if d.donor_id == donor_id]
            if donation_type is not None:
                results = [d for d in results if d.donation_type == donation_type]
            if donation_source is not None:
                results = [d for d in results if d.donation_source == donation_source]
            if status is not None:
                results = [d for d in results if d.status == status]
            results.sort(key=lambda d: d.created_at, reverse=True)
            return [d.model_copy(deep=True) for d in results]

    def receive_donation(
        self, donation_id: str, payload: DonationReceiveRequest
    ) -> Donation:
        with self._lock:
            donation = self._donations.get(donation_id)
            if not donation:
                raise DonationNotFoundError(donation_id)
            if donation.status == DonationStatus.CANCELLED:
                raise DonationError("Cannot receive a cancelled donation.", status_code=409)
            if donation.status in (
                DonationStatus.RECEIVED,
                DonationStatus.PARTIALLY_CONVERTED,
                DonationStatus.CONVERTED,
            ):
                raise DonationError(
                    f"Donation '{donation_id}' is already received (status={donation.status.value}).",
                    status_code=409,
                )

            now = self._now()
            donation.status = DonationStatus.RECEIVED
            donation.received_by = payload.received_by.strip()
            donation.received_at = now
            donation.receiving_notes = payload.receiving_notes
            donation.updated_at = now
            return donation.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Inventory Conversion & Reconciliation
    # ------------------------------------------------------------------

    def convert_to_inventory(
        self, donation_id: str, payload: InventoryConversionRequest
    ) -> Donation:
        with self._lock:
            donation = self._donations.get(donation_id)
            if not donation:
                raise DonationNotFoundError(donation_id)
            if donation.donation_type == DonationType.MONETARY:
                raise DonationError(
                    "Monetary donations cannot be converted into physical inventory lots."
                )
            if donation.status not in (
                DonationStatus.RECEIVED,
                DonationStatus.PARTIALLY_CONVERTED,
            ):
                raise DonationError(
                    f"Donation must be received before inventory conversion (current status={donation.status.value}).",
                    status_code=409,
                )

            target_ids = set(payload.line_item_ids) if payload.line_item_ids else None
            converted_any = False

            for item in donation.items:
                if target_ids is not None and item.id not in target_ids:
                    continue
                if item.converted_to_inventory:
                    continue

                storage_loc = (
                    payload.default_storage_location.strip()
                    if payload.default_storage_location
                    else item.storage_location
                )
                lot_payload = InventoryLotCreate(
                    sku=item.sku,
                    item_name=item.item_name,
                    category=item.category,
                    supplier_name=donation.donor_name,
                    donation_source=f"{donation.donation_source.value}:{donation.id}",
                    source_type=SourceType.DONATION,
                    unit_of_measure=item.unit_of_measure,
                    quantity=item.quantity,
                    lot_number=item.lot_number or f"DON-{donation.id[-6:].upper()}",
                    expiration_date=item.expiration_date,
                    storage_location=storage_loc,
                    condition=item.condition,
                    actor=payload.actor.strip(),
                    notes=item.notes or f"Converted from donation {donation.id}",
                )
                lot = self._inventory.receive_lot(lot_payload)
                movements = self._inventory.get_history(
                    lot_id=lot.id, movement_type=MovementType.RECEIVE
                )
                mv_id = movements[0].id if movements else None

                item.converted_to_inventory = True
                item.inventory_lot_id = lot.id
                item.inventory_movement_id = mv_id
                item.converted_at = self._now()
                converted_any = True

            if not converted_any:
                raise DonationError(
                    "No eligible unconverted line items found for inventory conversion.",
                    status_code=409,
                )

            if all(i.converted_to_inventory for i in donation.items):
                donation.status = DonationStatus.CONVERTED
            else:
                donation.status = DonationStatus.PARTIALLY_CONVERTED
            donation.updated_at = self._now()
            return donation.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Donor Acknowledgments (with strict tax-receipt guardrails)
    # ------------------------------------------------------------------

    def issue_acknowledgment(
        self, donation_id: str, payload: AcknowledgmentRequest
    ) -> DonorAcknowledgment:
        with self._lock:
            donation = self._donations.get(donation_id)
            if not donation:
                raise DonationNotFoundError(donation_id)
            donor = self._donors.get(donation.donor_id)
            if not donor:
                raise DonorNotFoundError(donation.donor_id)

            if not donor.authorized_for_acknowledgment:
                raise AuthorizationPolicyError(
                    f"Donor '{donor.id}' is not authorized to receive acknowledgments."
                )

            if donation.status == DonationStatus.PLEDGED:
                raise DonationError(
                    "Cannot issue an acknowledgment before a donation is received.",
                    status_code=409,
                )

            is_tax_receipt = payload.acknowledgment_type == AcknowledgmentType.TAX_RECEIPT
            if is_tax_receipt:
                if not payload.approved_tax_process_enabled or not (
                    payload.approved_process_reference
                    and payload.approved_process_reference.strip()
                ):
                    raise AuthorizationPolicyError(
                        "Cannot issue tax receipts or make tax-deductibility determinations "
                        "without an approved organizational process and process reference."
                    )

            default_msg = (
                f"Thank you, {donor.name}, for your {donation.donation_type.value} donation "
                f"(ref {donation.id}) to Harborlight Big Bear Food Bank."
            )
            ack = DonorAcknowledgment(
                id=f"ack-{uuid.uuid4().hex[:10]}",
                donation_id=donation.id,
                donor_id=donor.id,
                acknowledgment_type=payload.acknowledgment_type,
                authorized_by=payload.authorized_by.strip(),
                channel=payload.channel.strip(),
                message=payload.message.strip() if payload.message else default_msg,
                tax_deductibility_determined=False,
                tax_receipt_issued=is_tax_receipt,
                approved_process_reference=(
                    payload.approved_process_reference.strip()
                    if is_tax_receipt and payload.approved_process_reference
                    else None
                ),
                disclaimer=TAX_PROCESS_DISCLAIMER if is_tax_receipt else NON_TAX_DISCLAIMER,
                issued_at=self._now(),
            )
            self._acknowledgments[ack.id] = ack
            donation.acknowledgment_ids.append(ack.id)
            donation.updated_at = self._now()
            return ack.model_copy(deep=True)

    def list_acknowledgments(
        self,
        donor_id: Optional[str] = None,
        donation_id: Optional[str] = None,
    ) -> List[DonorAcknowledgment]:
        with self._lock:
            results = list(self._acknowledgments.values())
            if donor_id is not None:
                results = [a for a in results if a.donor_id == donor_id]
            if donation_id is not None:
                results = [a for a in results if a.donation_id == donation_id]
            results.sort(key=lambda a: a.issued_at, reverse=True)
            return [a.model_copy(deep=True) for a in results]

    # ------------------------------------------------------------------
    # Donation History & Reporting + Inventory Reconciliation
    # ------------------------------------------------------------------

    def get_donor_history(self, donor_id: str) -> Dict[str, object]:
        with self._lock:
            donor = self.get_donor(donor_id)
            donations = self.list_donations(donor_id=donor_id)
            acknowledgments = self.list_acknowledgments(donor_id=donor_id)
            total_monetary = round(
                sum(d.monetary_amount_usd or 0.0 for d in donations), 2
            )
            total_items = sum(len(d.items) for d in donations)
            return {
                "donor": donor,
                "total_donations": len(donations),
                "total_monetary_usd": total_monetary,
                "total_physical_line_items": total_items,
                "donations": donations,
                "acknowledgments": acknowledgments,
            }

    def generate_report(self) -> DonationReport:
        with self._lock:
            counts_by_type: Dict[str, int] = {t.value: 0 for t in DonationType}
            counts_by_source: Dict[str, int] = {s.value: 0 for s in DonationSource}
            counts_by_status: Dict[str, int] = {s.value: 0 for s in DonationStatus}

            total_monetary_usd = 0.0
            total_food_units = 0.0
            total_non_food_units = 0.0
            converted_line_items = 0
            unconverted_line_items = 0
            discrepancies: List[InventoryReconciliationItem] = []

            for donation in self._donations.values():
                counts_by_type[donation.donation_type.value] += 1
                counts_by_source[donation.donation_source.value] += 1
                counts_by_status[donation.status.value] += 1

                if donation.monetary_amount_usd:
                    total_monetary_usd += donation.monetary_amount_usd

                for item in donation.items:
                    if donation.donation_type == DonationType.FOOD:
                        total_food_units += item.quantity
                    elif donation.donation_type == DonationType.NON_FOOD:
                        total_non_food_units += item.quantity

                    if item.converted_to_inventory:
                        converted_line_items += 1
                        reconciled = False
                        mv_delta: Optional[float] = None
                        reason: Optional[str] = None

                        if item.inventory_lot_id and item.inventory_movement_id:
                            mvs = self._inventory.get_history(
                                lot_id=item.inventory_lot_id,
                                movement_type=MovementType.RECEIVE,
                            )
                            matched = next(
                                (m for m in mvs if m.id == item.inventory_movement_id),
                                None,
                            )
                            if matched is None:
                                reason = "Linked inventory receive movement not found"
                            elif round(matched.quantity_delta, 6) != round(item.quantity, 6):
                                mv_delta = matched.quantity_delta
                                reason = (
                                    f"Quantity mismatch: donated={item.quantity}, "
                                    f"inventory_movement={matched.quantity_delta}"
                                )
                            else:
                                mv_delta = matched.quantity_delta
                                reconciled = True
                        else:
                            reason = "Missing inventory_lot_id or inventory_movement_id"

                        if not reconciled:
                            discrepancies.append(
                                InventoryReconciliationItem(
                                    donation_id=donation.id,
                                    line_item_id=item.id,
                                    sku=item.sku,
                                    donated_quantity=item.quantity,
                                    inventory_lot_id=item.inventory_lot_id,
                                    inventory_movement_id=item.inventory_movement_id,
                                    movement_quantity_delta=mv_delta,
                                    reconciled=False,
                                    discrepancy_reason=reason,
                                )
                            )
                    else:
                        unconverted_line_items += 1

            authorized_summaries: List[Dict[str, object]] = []
            for donor in self._donors.values():
                if not donor.authorized_for_reporting:
                    continue
                donor_dons = [
                    d for d in self._donations.values() if d.donor_id == donor.id
                ]
                authorized_summaries.append(
                    {
                        "donor_id": donor.id,
                        "donor_name": donor.name,
                        "donor_type": donor.donor_type.value,
                        "donation_count": len(donor_dons),
                        "total_monetary_usd": round(
                            sum(d.monetary_amount_usd or 0.0 for d in donor_dons), 2
                        ),
                        "total_physical_units": round(
                            sum(i.quantity for d in donor_dons for i in d.items), 6
                        ),
                    }
                )

            return DonationReport(
                generated_at=self._now(),
                total_donors=len(self._donors),
                authorized_reporting_donors=len(authorized_summaries),
                total_donations=len(self._donations),
                counts_by_type=counts_by_type,
                counts_by_source=counts_by_source,
                counts_by_status=counts_by_status,
                total_monetary_usd=round(total_monetary_usd, 2),
                total_food_units=round(total_food_units, 6),
                total_non_food_units=round(total_non_food_units, 6),
                converted_line_items=converted_line_items,
                unconverted_line_items=unconverted_line_items,
                inventory_reconciled=len(discrepancies) == 0,
                reconciliation_discrepancies=discrepancies,
                authorized_donor_summaries=authorized_summaries,
            )


donation_service = DonationService()
