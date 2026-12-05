
from unittest.mock import patch

from backend.core.rate_limit import check_redis_health


def test_redis_health_success():
    with patch("backend.core.rate_limit.redis.Redis.from_url") as mock_redis:
        mock_client = mock_redis.return_value

        result = check_redis_health()

        mock_client.ping.assert_called_once()
        mock_client.close.assert_called_once()

        assert result["status"] == "healthy"
        assert result["service"] == "redis"


def test_redis_health_connection_failure():
    import redis

    with patch("backend.core.rate_limit.redis.Redis.from_url") as mock_redis:
        mock_client = mock_redis.return_value
        mock_client.ping.side_effect = redis.ConnectionError(
            "Redis connection failed"
        )

        result = check_redis_health()

        assert result["status"] == "unhealthy"
        assert result["service"] == "redis"
        assert "Redis connection failed" in result["message"]
