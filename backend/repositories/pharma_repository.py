
from datetime import datetime, timezone
from uuid import uuid4
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.domain.exceptions import EPCISPayloadConflictError
from backend.database.models import (
    Product,
    LotBatch,
    SerializedItem,
    TradingPartner,
    Location,
    EPCISEvent,
    Shipment,
    SensorObservation,
    InvestigationCase,
    EvidenceReference,
    HumanDecision,
    AuditEvent
)


def utc_now():
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12].upper()}"


# ==========================================
# PRODUCT REPOSITORY
# ==========================================

class ProductRepository:

    @staticmethod
    def get_by_gtin(db: Session, gtin: str):

        return db.scalar(
            select(Product).where(Product.gtin == gtin)
        )

    @staticmethod
    def create(db: Session, data: dict):

        product = Product(
            product_id=data.get("product_id") or new_id("PROD"),
            gtin=data["gtin"],
            product_name=data["product_name"],
            market=data.get("market"),
            profile_id=data.get("profile_id"),
            status=data.get("status", "ACTIVE")
        )

        db.add(product)
        db.flush()

        return product


# ==========================================
# LOT BATCH REPOSITORY
# ==========================================

class LotBatchRepository:

    @staticmethod
    def get_by_batch(db: Session, batch_no: str):

        return db.scalar(
            select(LotBatch).where(
                LotBatch.batch_no == batch_no
            )
        )

    @staticmethod
    def create(db: Session, data: dict):

        lot = LotBatch(
            lot_id=data.get("lot_id") or new_id("LOT"),
            product_id=data["product_id"],
            batch_no=data["batch_no"],
            expiry_date=data.get("expiry_date"),
            source=data.get("source"),
            effective_from=data.get("effective_from")
        )

        db.add(lot)
        db.flush()

        return lot


# ==========================================
# SERIALIZED ITEM REPOSITORY
# ==========================================

class SerializedItemRepository:

    @staticmethod
    def get_by_gtin_serial(
        db: Session,
        gtin: str,
        serial: str
    ):

        return db.scalar(
            select(SerializedItem).where(
                SerializedItem.gtin == gtin,
                SerializedItem.serial == serial
            )
        )

    @staticmethod
    def create(db: Session, data: dict):

        item = SerializedItem(
            serial_id=data.get("serial_id") or new_id("SER"),
            gtin=data["gtin"],
            serial=data["serial"],
            lot_id=data.get("lot_id"),
            lifecycle_status=data.get(
                "lifecycle_status", "UNKNOWN"
            )
        )

        db.add(item)
        db.flush()

        return item


# ==========================================
# TRADING PARTNER REPOSITORY
# ==========================================

class TradingPartnerRepository:

    @staticmethod
    def get_by_gln(db: Session, gln: str):

        return db.scalar(
            select(TradingPartner).where(
                TradingPartner.gln == gln
            )
        )


# ==========================================
# LOCATION REPOSITORY
# ==========================================

class LocationRepository:

    @staticmethod
    def get_by_id(db: Session, location_id: str):

        return db.get(Location, location_id)


# ==========================================
# EPCIS EVENT REPOSITORY
# ==========================================

class EPCISEventRepository:

    @staticmethod
    def get_by_id(
        db: Session,
        event_id: str,
        partner_id: str | None = None,
        event_version: str = "2.0",
    ):

        partner_scope = partner_id or "__UNASSIGNED__"

        return db.scalar(
            select(EPCISEvent).where(
                EPCISEvent.event_id == event_id,
                EPCISEvent.partner_scope == partner_scope,
                EPCISEvent.event_version == event_version,
            )
        )

    @staticmethod
    def create(db: Session, data: dict):

        partner_id = data.get("partner_id")
        partner_scope = partner_id or "__UNASSIGNED__"
        event_version = data.get("event_version", "2.0")

        existing = EPCISEventRepository.get_by_id(
            db=db,
            event_id=data["event_id"],
            partner_id=partner_id,
            event_version=event_version,
        )

        if existing:
            if existing.payload_hash != data["payload_hash"]:
                raise EPCISPayloadConflictError(
                  "Same partner event ID and version already exists with a different payload hash"
                )

            return existing, False

        event = EPCISEvent(
            event_pk=new_id("EPCIS"),
            event_id=data["event_id"],
            partner_scope=partner_scope,
            event_version=event_version,
            event_type=data["event_type"],
            event_time=data["event_time"],
            record_time=data.get("record_time", utc_now()),
            biz_step=data.get("biz_step"),
            payload_hash=data["payload_hash"],
            partner_id=partner_id,
            raw_payload_ref=data.get("raw_payload_ref"),
            normalized_data=data.get("normalized_data"),
            processing_status=data.get(
                "processing_status", "RECEIVED"
            ),
        )

        db.add(event)
        db.flush()

        return event, True

    @staticmethod
    def apply_correction(db: Session, data: dict, correction_context: dict):
        """Apply an explicitly authorized correction without weakening create()."""
        required = {
            "correction_id", "original_dlq_id", "event_id",
            "resolved_partner_id", "event_version", "normalized_event_hash",
        }
        if not isinstance(correction_context, dict) or not required.issubset(correction_context):
            raise ValueError("Complete correction authorization context is required")

        partner_id = data.get("partner_id")
        event_id = data["event_id"]
        event_version = data.get("event_version", "2.0")
        partner_scope = partner_id or "__UNASSIGNED__"

        if event_id != correction_context["event_id"]:
            raise ValueError("Corrected event ID does not match correction authorization")
        if partner_id != correction_context["resolved_partner_id"]:
            raise ValueError("Corrected partner does not match correction authorization")
        if event_version != correction_context["event_version"]:
            raise ValueError("Corrected event version does not match correction authorization")
        if data["payload_hash"] != correction_context["normalized_event_hash"]:
            raise ValueError("Corrected event hash does not match normalized correction payload")

        existing = EPCISEventRepository.get_by_id(
            db=db,
            event_id=event_id,
            partner_id=partner_id,
            event_version=event_version,
        )

        if existing is None:
            event = EPCISEvent(
                event_pk=new_id("EPCIS"),
                event_id=event_id,
                partner_scope=partner_scope,
                event_version=event_version,
                event_type=data["event_type"],
                event_time=data["event_time"],
                record_time=data.get("record_time", utc_now()),
                biz_step=data.get("biz_step"),
                payload_hash=data["payload_hash"],
                partner_id=partner_id,
                raw_payload_ref=data.get("raw_payload_ref"),
                normalized_data=data.get("normalized_data"),
                processing_status="CORRECTED_NORMALIZED",
            )
            db.add(event)
            db.flush()
            return event, True

        existing.event_type = data["event_type"]
        existing.event_time = data["event_time"]
        existing.record_time = data.get("record_time", utc_now())
        existing.biz_step = data.get("biz_step")
        existing.payload_hash = data["payload_hash"]
        existing.raw_payload_ref = data.get("raw_payload_ref")
        existing.normalized_data = data.get("normalized_data")
        existing.processing_status = "CORRECTED_NORMALIZED"
        db.flush()
        return existing, False


# ==========================================
# SHIPMENT REPOSITORY
# ==========================================

class ShipmentRepository:

    @staticmethod
    def get_by_id(db: Session, shipment_id: str):

        return db.get(Shipment, shipment_id)

    @staticmethod
    def create(db: Session, data: dict):

        shipment = Shipment(
            shipment_id=data["shipment_id"],
            sscc=data.get("sscc"),
            origin=data["origin"],
            destination=data["destination"],
            carrier=data.get("carrier"),
            route=data.get("route")
        )

        db.add(shipment)
        db.flush()

        return shipment


# ==========================================
# SENSOR OBSERVATION REPOSITORY
# ==========================================

class SensorObservationRepository:

    @staticmethod
    def create(db: Session, data: dict):

        observation = SensorObservation(
            observation_id=data.get(
                "observation_id"
            ) or new_id("SENSOR"),
            sensor_id=data["sensor_id"],
            shipment_id=data["shipment_id"],
            timestamp=data["timestamp"],
            value=data["value"],
            unit=data["unit"],
            calibration_ref=data.get("calibration_ref"),
            device_verified=data.get(
                "device_verified", False
            )
        )

        db.add(observation)
        db.flush()

        return observation


# ==========================================
# INVESTIGATION CASE REPOSITORY
# ==========================================

class InvestigationRepository:

    @staticmethod
    def get_by_id(db: Session, case_id: str):

        return db.get(
            InvestigationCase,
            case_id
        )

    @staticmethod
    def get_by_workflow_id(
        db: Session,
        workflow_id: str
    ):

        return db.scalar(
            select(InvestigationCase).where(
                InvestigationCase.workflow_id == workflow_id
            )
        )

    @staticmethod
    def create(db: Session, data: dict):

        case = InvestigationCase(
            case_id=data.get("case_id") or new_id("CASE"),
            workflow_id=data["workflow_id"],
            trigger=data["trigger"],
            status=data.get("status", "CREATED"),
            risk_summary=data.get("risk_summary"),
            owner=data.get("owner"),
            product_gtin=data.get("product_gtin"),
            serial_number=data.get("serial_number"),
            shipment_id=data.get("shipment_id"),
            jurisdiction=data.get("jurisdiction", "IN")
        )

        db.add(case)
        db.flush()

        return case

    @staticmethod
    def update_status(
        db: Session,
        case_id: str,
        status: str,
        risk_summary: dict | None = None
    ):

        case = db.get(InvestigationCase, case_id)

        if not case:
            return None

        case.status = status

        if risk_summary is not None:
            case.risk_summary = risk_summary

        db.flush()

        return case


# ==========================================
# EVIDENCE REPOSITORY
# ==========================================

class EvidenceRepository:

    @staticmethod
    def create(db: Session, data: dict):

        evidence = EvidenceReference(
            evidence_id=data.get("evidence_id") or new_id("EVID"),
            case_id=data["case_id"],
            source_type=data["source_type"],
            source_id=data["source_id"],
            version=data.get("version"),
            hash=data.get("hash"),
            claim_description=data.get("claim_description")
        )

        db.add(evidence)
        db.flush()

        return evidence

    @staticmethod
    def get_by_case(db: Session, case_id: str):

        return db.scalars(
            select(EvidenceReference).where(
                EvidenceReference.case_id == case_id
            )
        ).all()


# ==========================================
# HUMAN DECISION REPOSITORY
# ==========================================

class HumanDecisionRepository:

    @staticmethod
    def create(db: Session, data: dict):

        decision = HumanDecision(
            decision_id=data.get("decision_id") or new_id("DEC"),
            case_id=data["case_id"],
            actor=data["actor"],
            role=data["role"],
            decision=data["decision"],
            rationale=data["rationale"],
            authorization_context=data.get(
                "authorization_context"
            )
        )

        db.add(decision)
        db.flush()

        return decision


# ==========================================
# AUDIT REPOSITORY
# ==========================================

class AuditRepository:

    @staticmethod
    def create(
        db: Session,
        actor: str,
        action: str,
        case_id: str | None = None,
        details: dict | None = None
    ):

        previous = db.scalars(
            select(AuditEvent)
            .order_by(AuditEvent.timestamp.desc())
            .limit(1)
        ).first()

        previous_hash = (
            previous.event_hash if previous else None
        )

        audit_id = new_id("AUDIT")
        timestamp = utc_now()

        canonical_data = {
            "audit_id": audit_id,
            "actor": actor,
            "action": action,
            "timestamp": timestamp.isoformat(),
            "prev_hash": previous_hash,
            "case_id": case_id,
            "details": details or {}
        }

        event_hash = hashlib.sha256(
            json.dumps(
                canonical_data,
                sort_keys=True,
                default=str
            ).encode("utf-8")
        ).hexdigest()

        event = AuditEvent(
            audit_id=audit_id,
            actor=actor,
            action=action,
            timestamp=timestamp,
            prev_hash=previous_hash,
            event_hash=event_hash,
            case_id=case_id,
            details=details or {}
        )

        db.add(event)
        db.flush()

        return event
