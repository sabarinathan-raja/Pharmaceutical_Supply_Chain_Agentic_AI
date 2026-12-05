
import os
import logging

from fastapi import HTTPException
from pydantic import AnyHttpUrl

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings

from backend.database.connection import SessionLocal
from backend.core.security import (
    decode_access_token,
    get_current_user,
)
from backend.core.permissions import (
    ROLE_PERMISSIONS,
    normalize_role,
)

logger = logging.getLogger(__name__)


MCP_RESOURCE_URL = os.getenv(
    "MCP_RESOURCE_URL",
    "http://127.0.0.1:8001/mcp",
)

MCP_AUTH_ISSUER_URL = os.getenv(
    "MCP_AUTH_ISSUER_URL",
    "http://127.0.0.1:8000",
)


class PharmaTokenVerifier(TokenVerifier):
    """
    Verify existing Pharmaceutical API JWT tokens.

    Reuses the existing authentication and authorization system:
    - JWT signature, issuer, audience and expiry validation
    - Token revocation checking
    - Active user validation
    - Active session validation
    - Database-backed RBAC permissions
    """

    async def verify_token(
        self,
        token: str,
    ) -> AccessToken | None:

        db = SessionLocal()

        try:
            # Validate JWT signature, issuer, audience and expiry.
            payload = decode_access_token(token)

            # Validate user, token revocation and active session.
            user = get_current_user(
                token=token,
                db=db,
            )

            # Resolve permissions from the database user role.
            role = normalize_role(user)

            if not role:
                logger.warning(
                    "MCP authentication rejected: invalid user role"
                )
                return None

            permissions = sorted(
                ROLE_PERMISSIONS.get(role, set())
            )

            return AccessToken(
                token=token,
                client_id="pharmaceutical-supply-chain-api",
                subject=str(user.user_id),
                scopes=permissions,
                expires_at=int(payload["exp"]),
                claims={
                    "user_id": str(user.user_id),
                    "role": role,
                    "session_id": str(payload["sid"]),
                },
            )

        except HTTPException:
            return None

        except Exception:
            logger.exception(
                "MCP token verification failed"
            )
            return None

        finally:
            db.close()


def build_mcp_auth_settings() -> AuthSettings:
    """
    Configure MCP protected-resource authentication.

    Individual MCP tools must enforce their own RBAC permissions.
    """

    return AuthSettings(
        issuer_url=AnyHttpUrl(MCP_AUTH_ISSUER_URL),
        resource_server_url=AnyHttpUrl(
            MCP_RESOURCE_URL
        ),

        # Do not force product:read on every MCP request.
        # Tool handlers enforce their individual permissions.
        required_scopes=[],

        validate_token_resource=False,
    )
