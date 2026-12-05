
import os

import redis
from dotenv import load_dotenv
from slowapi import Limiter
from slowapi.util import get_remote_address


# Load environment variables before creating the limiter.
load_dotenv()


REDIS_URL = os.getenv(
    "REDIS_URL",
    "redis://localhost:6379/0",
)

RATE_LIMIT_STORAGE_URI = os.getenv(
    "RATE_LIMIT_STORAGE_URI",
    "redis://localhost:6379/1",
)


limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=RATE_LIMIT_STORAGE_URI,
    strategy="fixed-window",
    default_limits=[],
    headers_enabled=True,
)


def check_redis_health() -> dict:
    """Check Redis connectivity."""

    try:
        client = redis.Redis.from_url(
            REDIS_URL,
            socket_connect_timeout=2,
            socket_timeout=2,
            decode_responses=True,
        )

        client.ping()
        client.close()

        return {
            "status": "healthy",
            "service": "redis",
            "message": "Redis connection successful",
        }

    except redis.RedisError as exc:
        return {
            "status": "unhealthy",
            "service": "redis",
            "message": str(exc),
        }
