
import os

import pytest
import redis

from dotenv import load_dotenv


# Load the same environment configuration as the application.
load_dotenv()


@pytest.fixture(autouse=True)
def reset_test_rate_limits():
    """
    Reset the dedicated Redis rate-limit database
    before and after every test.
    """

    storage_uri = os.getenv(
        "RATE_LIMIT_STORAGE_URI",
        "redis://localhost:6379/1",
    )

    if not storage_uri.startswith(("redis://", "rediss://")):
        pytest.fail(
            "Rate limit storage must use Redis during integration tests."
        )

    client = redis.Redis.from_url(
        storage_uri,
        socket_connect_timeout=2,
        socket_timeout=2,
    )

    try:
        client.ping()
        client.flushdb()
    except redis.RedisError as exc:
        client.close()
        pytest.fail(
            f"Could not reset test rate-limit Redis: {exc}"
        )

    yield

    try:
        client.flushdb()
    finally:
        client.close()
