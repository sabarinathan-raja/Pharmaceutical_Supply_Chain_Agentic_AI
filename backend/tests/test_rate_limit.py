
import pytest
import redis

from uuid import uuid4
from fastapi.testclient import TestClient

from backend.main import app


REDIS_URL = "redis://localhost:6379/1"


@pytest.fixture(autouse=True)
def clear_rate_limit_storage():
    client = redis.Redis.from_url(REDIS_URL)

    try:
        client.flushdb()
    except redis.RedisError:
        pytest.skip("Redis is not available")

    yield

    client.flushdb()
    client.close()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_register_rate_limit(client):
    """
    Registration limit: 3 requests per minute.
    Fourth request should return HTTP 429.
    """
    unique_id = uuid4().hex

    responses = []

    for index in range(4):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"{unique_id}_{index}@example.com",
                "full_name": "Rate Limit Test",
                "password": "SecurePassword123!",
            },
        )

        responses.append(response.status_code)

    assert responses[:3] == [201, 201, 201]
    assert responses[3] == 429


def test_rate_limit_response_contains_detail(client):
    """
    Verify rate-limit response returns HTTP 429.
    """
    unique_id = uuid4().hex

    for index in range(4):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"{unique_id}_{index}@example.com",
                "full_name": "Rate Limit Test",
                "password": "SecurePassword123!",
            },
        )

    assert response.status_code == 429

    data = response.json()

    assert "error" in data
    assert "Rate limit exceeded" in data["error"]
