
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException

from backend.core.security import (
    JWT_SECRET_KEY,
    JWT_ALGORITHM,
    JWT_ISSUER,
    JWT_AUDIENCE,
    create_access_token,
    decode_access_token,
)


TEST_USER_ID = "test-user-001"
TEST_SESSION_ID = "test-session-001"


def make_payload(**overrides):
    now = datetime.now(timezone.utc)

    payload = {
        "sub": TEST_USER_ID,
        "sid": TEST_SESSION_ID,
        "iat": now,
        "exp": now + timedelta(minutes=10),
        "jti": str(uuid4()),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
    }

    payload.update(overrides)
    return payload


def test_create_access_token_has_required_claims():
    token = create_access_token(
        TEST_USER_ID,
        TEST_SESSION_ID,
    )

    payload = decode_access_token(token)

    assert payload["sub"] == TEST_USER_ID
    assert payload["sid"] == TEST_SESSION_ID
    assert payload["iss"] == JWT_ISSUER
    assert payload["aud"] == JWT_AUDIENCE
    assert payload["jti"]
    assert payload["exp"] > payload["iat"]


def test_token_contains_unique_jti():
    token1 = create_access_token(
        TEST_USER_ID,
        TEST_SESSION_ID,
    )

    token2 = create_access_token(
        TEST_USER_ID,
        TEST_SESSION_ID,
    )

    payload1 = decode_access_token(token1)
    payload2 = decode_access_token(token2)

    assert payload1["jti"] != payload2["jti"]


def test_expired_token_rejected():
    now = datetime.now(timezone.utc)

    payload = make_payload(
        iat=now - timedelta(minutes=10),
        exp=now - timedelta(minutes=5),
    )

    token = jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)

    assert exc.value.status_code == 401


def test_wrong_audience_rejected():
    token = jwt.encode(
        make_payload(aud="wrong-client"),
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)

    assert exc.value.status_code == 401


def test_wrong_issuer_rejected():
    token = jwt.encode(
        make_payload(iss="wrong-issuer"),
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)

    assert exc.value.status_code == 401


def test_missing_jti_rejected():
    payload = make_payload()
    payload.pop("jti")

    token = jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)

    assert exc.value.status_code == 401


def test_missing_session_id_rejected():
    payload = make_payload()
    payload.pop("sid")

    token = jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)

    assert exc.value.status_code == 401


def test_invalid_signature_rejected():
    token = jwt.encode(
        make_payload(),
        "wrong-secret-key-that-is-long-enough-123456",
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)

    assert exc.value.status_code == 401
