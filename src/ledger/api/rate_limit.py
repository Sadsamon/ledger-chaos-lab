import time

from ledger.metrics import RATE_LIMIT_BREAKER_OPEN, RATE_LIMIT_ERRORS

FAILURES_TO_OPEN = 3
OPEN_SECONDS = 10.0

_failures = 0
_open_until = 0.0


def reset() -> None:
    global _failures, _open_until
    _failures, _open_until = 0, 0.0


async def check(
    redis, client_id, limit: int, window: int = 60, breaker: bool = True
) -> tuple[bool, int]:
    """Fixed-window counter per client. Fails OPEN: Redis trouble must not stop payments.

    After a few consecutive failures the breaker skips Redis for a while, so a hung
    Redis costs one timeout per 10 s instead of one per request.
    Returns (allowed, seconds_until_reset).
    """
    global _failures, _open_until
    now = time.time()
    bucket = int(now // window)
    retry_after = max(1, int((bucket + 1) * window - now))
    if breaker and time.monotonic() < _open_until:
        return True, retry_after
    try:
        pipe = redis.pipeline()
        pipe.incr(f"rl:{client_id}:{bucket}")
        pipe.expire(f"rl:{client_id}:{bucket}", window * 2)
        count, _ = await pipe.execute()
    except Exception:
        RATE_LIMIT_ERRORS.inc()
        _failures += 1
        if breaker and _failures >= FAILURES_TO_OPEN:
            _open_until = time.monotonic() + OPEN_SECONDS
            _failures = 0
            RATE_LIMIT_BREAKER_OPEN.inc()
        return True, retry_after
    _failures = 0
    return count <= limit, retry_after
