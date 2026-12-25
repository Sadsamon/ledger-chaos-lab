import time

from ledger.metrics import RATE_LIMIT_ERRORS


async def check(redis, client_id, limit: int, window: int = 60) -> tuple[bool, int]:
    """Fixed-window counter per client. Fails OPEN: Redis trouble must not stop payments.

    Returns (allowed, seconds_until_reset).
    """
    now = time.time()
    bucket = int(now // window)
    retry_after = max(1, int((bucket + 1) * window - now))
    try:
        pipe = redis.pipeline()
        pipe.incr(f"rl:{client_id}:{bucket}")
        pipe.expire(f"rl:{client_id}:{bucket}", window * 2)
        count, _ = await pipe.execute()
    except Exception:
        RATE_LIMIT_ERRORS.inc()
        return True, retry_after
    return count <= limit, retry_after
