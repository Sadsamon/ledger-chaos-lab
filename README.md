# Fault-Tolerant Payment & Ledger Engine + Chaos Lab

A multi-currency double-entry ledger (FastAPI, PostgreSQL, Redis, Celery) with idempotent
writes, a transactional outbox, observability, and a lab that breaks it on purpose.
Everything here was measured in CI, and the log below includes what went wrong.

## Guarantees
| guarantee | how | proven by |
|---|---|---|
| no double spend, no negative wallet | row locks in id order plus a CHECK constraint | concurrency tests |
| a retry never applies twice | idempotency key committed with the money | concurrency tests, chaos |
| every transfer balances per currency | deferred trigger, checked at COMMIT | schema tests, chaos |
| the ledger cannot be edited | append-only triggers, low-privilege app role | schema tests |
| events are not lost | transactional outbox, retries in Postgres, sweeper, dead letters | `make demo`, chaos |
| survives Redis, worker and Postgres faults | fail-open limiter with breaker, idempotent retries | `make chaos` |

## Run (any Docker host, or GitHub Actions)
    make up       # stack, plus Prometheus :9090 and Grafana :3000
    make test     # 20 tests
    make demo     # provider outage, dead letter, replay
    make bench    # k6, three configurations
    make chaos    # six fault scenarios

Create an API key: `docker compose exec api python -m ledger.seed me admin`.
Send it as `X-API-Key`; money-moving POSTs also need `Idempotency-Key`. Docs at `/docs`.

## More
- Architecture diagrams: `docs/architecture.md`
- Decisions: `docs/adr/` (0001 to 0007)
- Interview notes: `docs/interview-notes.md`

## Headline results (single CI runs, shared runner)
- Sharding shared accounts: deposit lock wait 27.1 ms to 2.6 ms. Throughput change is
  within noise (about 300 req/s everywhere; CPU is the ceiling).
- Hung Redis: median latency 1,009 ms without a circuit breaker, 8 ms with one.
- Postgres outage: p99 10,010 ms before a 2 s connect timeout, 88 ms after.
- All six chaos scenarios kept every money invariant, including a Postgres outage, a
  killed worker and a wiped Redis.

## Engineering log
- **Phase 2:** balance is enforced by a deferred trigger. Known gaps: it cannot check that
  `accounts.balance` matches the entries, or require a transfer to have entries. It also
  lets a balanced pair be appended to an old transfer. The service layer and a
  reconciliation check must cover these.
- **Phase 2 bug:** the lock file lacked `greenlet`, which SQLAlchemy's async engine needs.
  Fixed by depending on `sqlalchemy[asyncio]`.
- **Phase 3 experiment:** with account row locks removed, `test_no_double_spend` fails.
  Requests pass the stale balance check and hit the `wallet_not_negative` constraint,
  surfacing as server errors. The constraint protects the money; the lock gives a clean 409.
- **Phase 3 limits:** no rate limiting yet; rejected and replayed requests are not audited.
- **Phase 4 race (caught in design):** a worker can receive a message before the relay
  commits. With `SKIP LOCKED` it would drop it, so the worker blocks on the row instead.
- **Phase 4 limits:** a dead-lettered transfer stays `posted`; there is no automatic reversal.
- **Phase 5 limits:** worker-side metrics are missing (see ADR 0004). The Grafana dashboard
  needs a host with open ports; CI checks the metrics instead.
- **Phase 6 result (Bench #1, GitHub Actions runner, 32 users, 20 s per row, one run each):**
  sharding cut average lock wait on deposits from 27.1 ms to 2.6 ms (about 10x). Throughput
  went from 277 to 314 req/s, but the control scenario (transfers, untouched by sharding)
  moved between 297 and 325 req/s, so that gain is inside the noise. p95 did not change.
- **Phase 6 surprise:** a bigger DB pool (30) made things worse: deposit lock wait rose back
  to 23.2 ms and p99 to 258 ms. A small pool queues requests outside the database; a big
  one lets them all pile onto the same rows.
- **Phase 6 conclusion:** throughput stays near 300 req/s in every row, so the ceiling is CPU
  (one API process, the database and the load generator share a small runner), not locks.
  Next levers: more API workers, fewer database round trips per transfer, and repeat runs.
- **Phase 7 result (Chaos #1, GitHub Actions):** all six scenarios passed every money check.
  A hung (paused) Redis without the breaker made median latency 1,009 ms and cut completed
  attempts to 102, against 427 for a dead Redis. With the breaker: median 8 ms, 389 attempts.
  A dead Redis is harmless because connections fail fast; a hung one is the dangerous case.
- **Phase 7 correction:** in my sandbox the outbox drained slowly after a Redis outage. In CI
  it drained in 1 s, so that was an artefact of my test setup, not a system fault.
- **Phase 7 open question:** during the Postgres outage only 23.5% of attempts succeeded and
  p99 reached 10,010 ms (the client timeout), so requests hang instead of failing fast. The
  cause is not yet confirmed. Phase 8 added a 2 s connect timeout and a 503 handler (ADR 0007).
- **Phase 8 result (Chaos #2):** during the same outage p99 fell from 10,010 ms to 88 ms and
  completed attempts rose from 102 to 189, because requests now fail fast instead of hanging.
  The success share went down (23.5% to 15.3%) for a good reason: a Postgres outage cannot be
  served, and quick failures count as attempts. Ambiguous operations rose from 4 to 8 because the
  test client gives up after 15 retries at 0.5 s, which is now shorter than the outage; the money
  checks still held.
- **Phase 7 limits:** crude faults only (see ADR 0006).

## Known limits
- A dead-lettered transfer stays `posted`; there is no automatic reversal.
- No worker-side metrics; Grafana needs a host with open ports.
- Fixed-window rate limiting; the breaker lets everything through for 10 s.
- Chaos faults are crude; benchmarks share a machine with the database.
- The external and house balances are spread over 16 rows, so a true total needs a sum.
