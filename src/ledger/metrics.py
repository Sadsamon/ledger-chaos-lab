from prometheus_client import Counter, Gauge, Histogram

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

HTTP_REQUESTS = Counter(
    "ledger_http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "ledger_http_request_seconds", "HTTP latency", ["method", "route"], buckets=BUCKETS
)
LOCK_WAIT = Histogram(
    "ledger_account_lock_wait_seconds", "Time spent acquiring account row locks",
    buckets=BUCKETS,
)
IDEMPOTENT_REPLAYS = Counter(
    "ledger_idempotent_replays_total", "Requests answered from a stored response"
)
REJECTIONS = Counter(
    "ledger_business_rejections_total", "Business rule rejections", ["code"]
)
RATE_LIMITED = Counter("ledger_rate_limited_total", "Requests refused with 429")
RATE_LIMIT_ERRORS = Counter(
    "ledger_rate_limit_errors_total", "Rate limiter failures (requests let through)"
)
POOL_IN_USE = Gauge("ledger_db_pool_in_use", "DB connections checked out")
POOL_SIZE = Gauge("ledger_db_pool_size", "DB pool size")
RATE_LIMIT_BREAKER_OPEN = Counter(
    "ledger_rate_limit_breaker_opened_total", "Times the rate limiter breaker opened"
)
