
import logging
import os
from typing import Any

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token

from backend.database.connection import SessionLocal
from backend.domain.services.product_master_service import (
    get_product_master,
)
from backend.mcp.auth import (
    PharmaTokenVerifier,
    build_mcp_auth_settings,
)


logger = logging.getLogger(__name__)


# ======================================
# MCP SERVER CONFIGURATION
# ======================================

mcp = MCPServer(
    "Pharmaceutical Supply Chain MCP Server",
    token_verifier=PharmaTokenVerifier(),
    auth=build_mcp_auth_settings(),
)


# ======================================
# AUTHORIZATION HELPER
# ======================================

def require_permission(permission: str):
    """
    Require an authenticated MCP access token
    containing the requested RBAC permission.
    """

    access_token = get_access_token()

    if access_token is None:
        raise PermissionError(
            "Authentication is required"
        )

    if permission not in access_token.scopes:
        raise PermissionError(
            f"Missing permission: {permission}"
        )

    return access_token


# ======================================
# DATABASE HELPER
# ======================================

def fetch_product(
    db,
    gtin: str,
) -> dict[str, Any] | None:
    """
    Fetch product master data through the
    existing product master service.
    """

    product = get_product_master(
        db=db,
        gtin=gtin,
    )

    if product is None:
        return None

    if not isinstance(product, dict):
        raise TypeError(
            "Product master service returned an invalid response"
        )

    return product


# ======================================
# TOOL 1 - PRODUCT DETAILS
# ======================================

@mcp.tool()
def get_product_details(
    gtin: str,
) -> dict[str, Any]:
    """
    Retrieve pharmaceutical product details,
    associated batches and registered serial numbers.

    Requires product:read permission.
    """

    require_permission("product:read")

    db = SessionLocal()

    try:
        product = fetch_product(
            db=db,
            gtin=gtin,
        )

        if product is None:
            return {
                "status": "NOT_FOUND",
                "message": "Product not found",
            }

        return {
            "status": "SUCCESS",
            "data": product,
        }

    except ValueError as exc:
        raise ValueError(str(exc)) from exc

    except Exception as exc:
        logger.exception(
            "MCP product lookup failed"
        )

        raise RuntimeError(
            "Product lookup failed"
        ) from exc

    finally:
        db.close()


# ======================================
# TOOL 2 - BATCH DETAILS
# ======================================

@mcp.tool()
def get_batch_details(
    gtin: str,
    batch_no: str,
) -> dict[str, Any]:
    """
    Retrieve a specific pharmaceutical batch
    and its registered serial numbers.

    Requires product:read permission.
    """

    require_permission("product:read")

    db = SessionLocal()

    try:
        product = fetch_product(
            db=db,
            gtin=gtin,
        )

        if product is None:
            return {
                "status": "NOT_FOUND",
                "message": "Product not found",
            }

        batches = product.get("batches", [])

        matching_batch = next(
            (
                batch
                for batch in batches
                if batch.get("batch_no") == batch_no
            ),
            None,
        )

        if matching_batch is None:
            return {
                "status": "NOT_FOUND",
                "message": "Batch not found",
            }

        return {
            "status": "SUCCESS",
            "gtin": product.get("gtin"),
            "product_name": product.get("product_name"),
            "batch": matching_batch,
        }

    except ValueError as exc:
        raise ValueError(str(exc)) from exc

    except Exception as exc:
        logger.exception(
            "MCP batch lookup failed"
        )

        raise RuntimeError(
            "Batch lookup failed"
        ) from exc

    finally:
        db.close()


# ======================================
# SERVER STARTUP
# ======================================

if __name__ == "__main__":

    host = os.getenv(
        "MCP_HOST",
        "127.0.0.1",
    )

    port = int(
        os.getenv("MCP_PORT", "8001")
    )

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO")
    )

    logger.info(
        "Starting Pharmaceutical Supply Chain MCP Server"
    )

    mcp.run(
        transport="streamable-http",
        host=host,
        port=port,
    )
