
from datetime import datetime, timezone, date
from sqlalchemy import (
    String,
    Integer,
    Float,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Text,
    JSON,
    Column,
    UniqueConstraint,
    Index
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import Date as SQLDate
from backend.database.connection import Base


def utc_now():
    return datetime.now(timezone.utc)


# ==========================================
# 1. PRODUCT
# ==========================================

class Product(Base):

    __tablename__ = "products"

    product_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    gtin: Mapped[str] = mapped_column(
        String(14), unique=True, index=True
    )

    product_name: Mapped[str] = mapped_column(
        String(255)
    )

    market: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    profile_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(50), default="ACTIVE"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    lots = relationship(
        "LotBatch", back_populates="product"
    )


# ==========================================
# 2. LOT BATCH
# ==========================================

class LotBatch(Base):

    __tablename__ = "lot_batches"

    lot_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    product_id: Mapped[str] = mapped_column(
        ForeignKey("products.product_id")
    )

    batch_no: Mapped[str] = mapped_column(
        String(100), index=True
    )

    expiry_date: Mapped[Date | None] = mapped_column(
        SQLDate, nullable=True
    )

    source: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    effective_from: Mapped[Date | None] = mapped_column(
        SQLDate, nullable=True
    )

    product = relationship(
        "Product", back_populates="lots"
    )

    serialized_items = relationship(
        "SerializedItem", back_populates="lot"
    )


# ==========================================
# 3. SERIALIZED ITEM
# ==========================================

class SerializedItem(Base):

    __tablename__ = "serialized_items"

    serial_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    gtin: Mapped[str] = mapped_column(
        String(14), index=True
    )

    serial: Mapped[str] = mapped_column(
        String(255)
    )

    lot_id: Mapped[str | None] = mapped_column(
        ForeignKey("lot_batches.lot_id"),
        nullable=True
    )

    lifecycle_status: Mapped[str] = mapped_column(
        String(50), default="UNKNOWN"
    )

    lot = relationship(
        "LotBatch", back_populates="serialized_items"
    )

    __table_args__ = (
        UniqueConstraint(
            "gtin",
            "serial",
            name="uq_serial_gtin_serial"
        ),
    )


# ==========================================
# 4. TRADING PARTNER
# ==========================================

class TradingPartner(Base):

    __tablename__ = "trading_partners"

    partner_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    gln: Mapped[str] = mapped_column(
        String(13), unique=True, index=True
    )

    partner_name: Mapped[str] = mapped_column(
        String(255)
    )

    role: Mapped[str] = mapped_column(
        String(100)
    )

    qualification_status: Mapped[str] = mapped_column(
        String(50), default="PENDING"
    )


# ==========================================
# 5. LOCATION
# ==========================================

class Location(Base):

    __tablename__ = "locations"

    location_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    gln: Mapped[str | None] = mapped_column(
        String(13), nullable=True, index=True
    )

    location_name: Mapped[str] = mapped_column(
        String(255)
    )

    location_type: Mapped[str] = mapped_column(
        String(100)
    )

    jurisdiction: Mapped[str] = mapped_column(
        String(100)
    )

# ==========================================
# SHIPMENT MODEL
# ==========================================

class Shipment(Base):
    __tablename__ = "shipments"

    shipment_id = Column(
        String(100),
        primary_key=True,
    )

    sscc = Column(
        String(18),
        nullable=True,
        index=True,
    )

    origin = Column(
        String(255),
        nullable=False,
    )

    destination = Column(
        String(255),
        nullable=False,
    )

    carrier = Column(
        String(255),
        nullable=True,
    )

    route = Column(
        JSON,
        nullable=True,
    )


# ==========================================
# SENSOR OBSERVATION MODEL
# ==========================================

class SensorObservation(Base):
    __tablename__ = "sensor_observations"

    observation_id = Column(
        String(100),
        primary_key=True,
    )

    sensor_id = Column(
        String(100),
        nullable=False,
        index=True,
    )

    shipment_id = Column(
        String(100),
        ForeignKey("shipments.shipment_id"),
        nullable=False,
        index=True,
    )

    timestamp = Column(
        DateTime(timezone=True),
        nullable=False,
    )

    value = Column(
        Float,
        nullable=False,
    )

    unit = Column(
        String(50),
        nullable=False,
    )

    calibration_ref = Column(
        String(255),
        nullable=True,
    )

    device_verified = Column(
        Boolean,
        default=False,
        nullable=False,
    )


# ==========================================
# 6. EPCIS EVENT
# ==========================================

class EPCISEvent(Base):

    __tablename__ = "epcis_events"

    # Internal database primary key
    event_pk: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )

    # Original EPCIS event identifier
    event_id: Mapped[str] = mapped_column(
        String(150), nullable=False, index=True
    )

    # Partner scope prevents cross-partner event collisions.
    # "__UNASSIGNED__" is used when partner_id is not available.
    partner_scope: Mapped[str] = mapped_column(
        String(128), nullable=False
    )

    event_version: Mapped[str] = mapped_column(
        String(20), default="2.0", nullable=False
    )

    event_type: Mapped[str] = mapped_column(
        String(100)
    )

    event_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )

    record_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    biz_step: Mapped[str | None] = mapped_column(
        String(150), nullable=True
    )

    payload_hash: Mapped[str] = mapped_column(
        String(128)
    )

    partner_id: Mapped[str | None] = mapped_column(
        ForeignKey("trading_partners.partner_id"),
        nullable=True
    )

    raw_payload_ref: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    normalized_data: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )

    processing_status: Mapped[str] = mapped_column(
        String(50), default="RECEIVED"
    )

    __table_args__ = (
        UniqueConstraint(
            "partner_scope",
            "event_id",
            "event_version",
            name="uq_epcis_partner_event_version",
        ),
        Index(
            "ix_epcis_event_time_id",
            "event_time",
            "event_id",
        ),
    )



# ==========================================
# 9. INVESTIGATION CASE
# ==========================================

class InvestigationCase(Base):

    __tablename__ = "investigation_cases"

    case_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    workflow_id: Mapped[str] = mapped_column(
        String(100), unique=True, index=True
    )

    trigger: Mapped[str] = mapped_column(
        Text
    )

    status: Mapped[str] = mapped_column(
        String(50), default="CREATED"
    )

    risk_summary: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )

    owner: Mapped[str | None] = mapped_column(
        String(150), nullable=True
    )

    product_gtin: Mapped[str | None] = mapped_column(
        String(14), nullable=True
    )

    serial_number: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    shipment_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    jurisdiction: Mapped[str] = mapped_column(
        String(100), default="IN"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    findings = relationship(
        "EvidenceReference", back_populates="case"
    )

    decisions = relationship(
        "HumanDecision", back_populates="case"
    )


# ==========================================
# 10. EVIDENCE REFERENCE
# ==========================================

class EvidenceReference(Base):

    __tablename__ = "evidence_references"

    evidence_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    case_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_cases.case_id")
    )

    source_type: Mapped[str] = mapped_column(
        String(100)
    )

    source_id: Mapped[str] = mapped_column(
        String(255)
    )

    version: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    hash: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )

    claim_description: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    case = relationship(
        "InvestigationCase", back_populates="findings"
    )


# ==========================================
# 11. HUMAN DECISION
# ==========================================

class HumanDecision(Base):

    __tablename__ = "human_decisions"

    decision_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    case_id: Mapped[str] = mapped_column(
        ForeignKey("investigation_cases.case_id")
    )

    actor: Mapped[str] = mapped_column(
        String(150)
    )

    role: Mapped[str] = mapped_column(
        String(100)
    )

    decision: Mapped[str] = mapped_column(
        String(100)
    )

    rationale: Mapped[str] = mapped_column(
        Text
    )

    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    authorization_context: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )

    case = relationship(
        "InvestigationCase", back_populates="decisions"
    )


# ==========================================
# 12. AUDIT EVENT
# ==========================================

class AuditEvent(Base):

    __tablename__ = "audit_events"

    audit_id: Mapped[str] = mapped_column(
        String(100), primary_key=True
    )

    actor: Mapped[str] = mapped_column(
        String(150)
    )

    action: Mapped[str] = mapped_column(
        String(150)
    )

    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    prev_hash: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )

    event_hash: Mapped[str] = mapped_column(
        String(128)
    )

    case_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    details: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )


# ==========================================
# USER AUTHENTICATION
# ==========================================

class User(Base):

    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(
        String(100),
        primary_key=True,
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
    )

    full_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    password_hash: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(50),
        default="OPERATOR",
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )
    failed_login_attempts: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    last_login_at: Mapped[datetime | None] = mapped_column(
       DateTime(timezone=True),
      nullable=True,
    )



    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )

class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(
        String(100),
        primary_key=True,
    )

    user_id: Mapped[str] = mapped_column(
        String(100),
        ForeignKey("users.user_id"),
        nullable=False,
        index=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

class UserSession(Base):

    __tablename__ = "user_sessions"

    session_id: Mapped[str] = mapped_column(
        String(100),
        primary_key=True,
    )

    user_id: Mapped[str] = mapped_column(
        String(100),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    device_name: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    user_agent: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    ip_address: Mapped[str | None] = mapped_column(
        String(45),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

class RefreshToken(Base):

    __tablename__ = "refresh_tokens"

    token_id: Mapped[str] = mapped_column(
        String(100),
        primary_key=True,
    )

    user_id: Mapped[str] = mapped_column(
        String(100),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    session_id: Mapped[str | None] = mapped_column(
        String(100),
        ForeignKey("user_sessions.session_id"),
        nullable=True,
        index=True,
    )

    token_hash: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
    )

    family_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    replaced_by: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
