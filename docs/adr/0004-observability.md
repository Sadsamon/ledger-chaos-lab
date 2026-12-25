# ADR 0004: Observability and rate limiting
**Status:** accepted.

**Decisions**
- RED metrics come from one ASGI middleware, labelled by route template so labels stay bounded.
- Domain metrics: account lock wait, idempotent replays, business rejections, DB pool use.
- Outbox health is measured by the relay (pending, oldest age, dead letters), using cheap queries.
- Celery worker metrics are skipped: prefork workers need Prometheus multiprocess mode.
  Settlement outcomes are in the JSON logs instead.
- Rate limiting is a fixed window per client in Redis. It fails open, with an error counter.

**Costs**
- A fixed window allows up to 2x the limit across a window boundary.
- A slow (not dead) Redis adds up to its 1 s timeout to every request. The chaos lab will measure it.
- `/metrics` is unauthenticated and shares the public port. Fine for a lab, not for production.
