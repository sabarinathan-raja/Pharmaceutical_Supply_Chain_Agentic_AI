
from datetime import datetime, timedelta, timezone


MAX_RETRIES = 3
BASE_RETRY_DELAY_SECONDS = 30
MAX_RETRY_DELAY_SECONDS = 300


def calculate_retry_delay(retry_count: int) -> int:
    """
    Exponential backoff:
    Retry 1 = 30 seconds
    Retry 2 = 60 seconds
    Retry 3 = 120 seconds
    """

    retry_count = max(1, retry_count)

    delay = BASE_RETRY_DELAY_SECONDS * (
        2 ** (retry_count - 1)
    )

    return min(
        delay,
        MAX_RETRY_DELAY_SECONDS,
    )


def calculate_next_retry_time(
    retry_count: int,
) -> datetime:
    delay = calculate_retry_delay(retry_count)

    return (
        datetime.now(timezone.utc)
        + timedelta(seconds=delay)
    )
