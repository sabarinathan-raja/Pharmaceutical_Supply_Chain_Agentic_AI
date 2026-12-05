
from enum import Enum

from fastapi import Depends, HTTPException, status

from backend.core.security import get_current_user


ROLE_PERMISSIONS = {
    "OPERATOR": {
        "trace:read",
        "investigation:create",
        "investigation:run",
    },
    "QA": {
        "product:read",
        "trace:read",
        "investigation:create",
        "investigation:run",
        "evidence:read",
        "review:submit",
        "events:quarantine:read",
    },
    "REVIEWER": {
        "trace:read",
        "evidence:read",
        "review:submit",
    },
    "QA_REVIEWER": {
        "product:read",
        "trace:read",
        "evidence:read",
        "review:submit",
    },
    "SERIALIZATION": {
        "product:read",
    },
    "INTEGRATION_ADMIN": {
        "events:dlq:read",
        "events:retry",
        "events:replay",
        "events:correct",
        "events:recover",
        "events:quarantine:read",
        "events:inbox:read",
    },
    "ADMIN": {
        "product:read",
        "trace:read",
        "investigation:create",
        "investigation:run",
        "evidence:read",
        "events:dlq:read",
        "events:retry",
        "events:replay",
        "events:correct",
        "events:recover",
        "events:quarantine:read",
        "events:inbox:read",
    },
}


def normalize_role(user) -> str:
    role = getattr(user, "role", None)

    if isinstance(role, Enum):
        role = role.value

    if not isinstance(role, str):
        return ""

    return role.strip().upper()


def has_role(user, allowed_roles: set[str]) -> bool:
    return normalize_role(user) in {
        role.strip().upper()
        for role in allowed_roles
    }


def has_permission(user, permission: str) -> bool:
    role = normalize_role(user)

    return permission in ROLE_PERMISSIONS.get(
        role,
        set(),
    )


def require_roles(*allowed_roles: str):
    allowed = {
        role.strip().upper()
        for role in allowed_roles
    }

    async def role_dependency(
        current_user=Depends(get_current_user),
    ):
        if not has_role(current_user, allowed):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have the required role",
            )

        return current_user

    return role_dependency


def require_permission(permission: str):
    async def permission_dependency(
        current_user=Depends(get_current_user),
    ):
        if not has_permission(current_user, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: {permission}",
            )

        return current_user

    return permission_dependency
