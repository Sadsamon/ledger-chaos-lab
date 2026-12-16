# ADR 0003: Transactional outbox, retry state in Postgres
**Status:** accepted and implemented.

**Decision:** events commit with the ledger. A relay publishes them to Celery. Attempts,
backoff and dead letters are stored in Postgres, not in Celery retries. After 5 failed
attempts an event is dead-lettered for manual replay.

**Why:** direct publishing can lose events. Redis can also lose queued messages, so it
must not own retry state. A sweeper re-queues published events that never finished.

**Cost:** at-least-once delivery, so the worker and provider deduplicate. The worker holds
a row lock and a DB connection during the provider call (3 s timeout). A deep queue makes
the sweeper send duplicates, which adds load when the system is already slow.
