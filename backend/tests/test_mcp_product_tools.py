
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base
from backend.database.models import (
    Product,
    LotBatch,
    SerializedItem,
)
from backend.mcp import server


@pytest.fixture
def isolated_db(monkeypatch):
    """
    Create an isolated in-memory SQLite database.
    No production database access or writes.
    """

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(
        bind=engine,
        tables=[
            Product.__table__,
            LotBatch.__table__,
            SerializedItem.__table__,
        ],
    )

    TestSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    monkeypatch.setattr(
        server,
        "SessionLocal",
        TestSessionLocal,
    )

    db = TestSessionLocal()

    try:
        product = Product(
            product_id="PROD-MCP-001",
            gtin="08901234567890",
            product_name="Paracetamol 500mg",
            market="IN",
            profile_id="PROFILE-001",
            status="ACTIVE",
        )

        batch = LotBatch(
            lot_id="LOT-MCP-001",
            product_id="PROD-MCP-001",
            batch_no="BATCH2026",
            expiry_date=date(2027, 12, 31),
            source="TEST_SOURCE",
            effective_from=date(2026, 1, 1),
        )

        serials = [
            SerializedItem(
                serial_id="SER-MCP-001",
                gtin="08901234567890",
                serial="SN10001",
                lot_id="LOT-MCP-001",
                lifecycle_status="ACTIVE",
            ),
            SerializedItem(
                serial_id="SER-MCP-002",
                gtin="08901234567890",
                serial="SN10002",
                lot_id="LOT-MCP-001",
                lifecycle_status="ACTIVE",
            ),
        ]

        db.add(product)
        db.add(batch)
        db.add_all(serials)
        db.commit()

        yield db

    finally:
        db.close()
        Base.metadata.drop_all(
            bind=engine,
            tables=[
                SerializedItem.__table__,
                LotBatch.__table__,
                Product.__table__,
            ],
        )
        engine.dispose()


@pytest.fixture
def authorized_mcp(monkeypatch):
    """Provide test-only product:read permission."""

    token = SimpleNamespace(
        scopes=["product:read"]
    )

    monkeypatch.setattr(
        server,
        "get_access_token",
        lambda: token,
    )


def test_mcp_product_lookup_success(
    isolated_db,
    authorized_mcp,
):
    result = server.get_product_details(
        "08901234567890"
    )

    assert result["status"] == "SUCCESS"

    data = result["data"]

    assert data["gtin"] == "08901234567890"
    assert data["product_name"] == "Paracetamol 500mg"
    assert len(data["batches"]) == 1

    assert data["batches"][0]["batch_no"] == "BATCH2026"

    assert set(
        data["batches"][0]["serial_numbers"]
    ) == {"SN10001", "SN10002"}


def test_mcp_batch_lookup_success(
    isolated_db,
    authorized_mcp,
):
    result = server.get_batch_details(
        gtin="08901234567890",
        batch_no="BATCH2026",
    )

    assert result["status"] == "SUCCESS"
    assert result["gtin"] == "08901234567890"
    assert result["product_name"] == "Paracetamol 500mg"

    batch = result["batch"]

    assert batch["batch_no"] == "BATCH2026"
    assert set(batch["serial_numbers"]) == {
        "SN10001",
        "SN10002",
    }


def test_mcp_product_not_found(
    isolated_db,
    authorized_mcp,
):
    result = server.get_product_details(
        "09999999999999"
    )

    assert result["status"] == "NOT_FOUND"
    assert result["message"] == "Product not found"


def test_mcp_batch_not_found(
    isolated_db,
    authorized_mcp,
):
    result = server.get_batch_details(
        gtin="08901234567890",
        batch_no="UNKNOWN-BATCH",
    )

    assert result["status"] == "NOT_FOUND"
    assert result["message"] == "Batch not found"


def test_mcp_rejects_missing_permission(
    isolated_db,
    monkeypatch,
):
    token = SimpleNamespace(scopes=[])

    monkeypatch.setattr(
        server,
        "get_access_token",
        lambda: token,
    )

    with pytest.raises(
        PermissionError,
        match="Missing permission: product:read",
    ):
        server.get_product_details(
            "08901234567890"
        )


def test_mcp_rejects_missing_authentication(
    isolated_db,
    monkeypatch,
):
    monkeypatch.setattr(
        server,
        "get_access_token",
        lambda: None,
    )

    with pytest.raises(
        PermissionError,
        match="Authentication is required",
    ):
        server.get_product_details(
            "08901234567890"
        )


def test_mcp_rejects_invalid_gtin(
    isolated_db,
    authorized_mcp,
):
    with pytest.raises(
        ValueError,
        match="GTIN must contain exactly 14 digits",
    ):
        server.get_product_details("12345")
