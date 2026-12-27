# Fault-Tolerant Payment & Ledger Engine + Chaos Lab

## Run (GitHub Codespaces or any Docker host)
    make up
    curl localhost:8000/ready
    make test
    make demo   # provider outage, dead letter, replay

## Status
- [x] Phase 1: architecture
- [x] Phase 2: scaffold and schema
- [x] Phase 3: transfer and FX write path, idempotency, concurrency tests
- [x] Phase 4: outbox relay, workers, retries, dead-letter queue
- [x] Phase 5: metrics, structured logs, dashboards, rate limiting
- [x] Phase 6: load tests (k6) and tuning
- [x] Phase 7: failure injection (Redis, worker and database faults)
- [ ] Phase 8: final polish (architecture diagram, write-up, interview notes)

Decisions are in `docs/adr/`.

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
  cause is not yet confirmed. Next experiment: a short connect timeout, then re-measure.
- **Phase 7 limits:** crude faults only (see ADR 0006).

## Chaos
Run the **Chaos** workflow in GitHub Actions, or `make chaos`. Any broken money invariant
fails the run.

## Benchmarks
Run the **Bench** workflow in GitHub Actions, or `make bench`. The results table appears
in the run summary. Results above. Configurations: baseline (1 shard, pool 10), sharded (16, pool 10) and
sharded with pool 30. Deposits hit the hot rows; transfers are the control.

## API
Create keys: `docker compose exec api python -m ledger.seed me admin`.
Send it as `X-API-Key`. Money-moving POSTs also need `Idempotency-Key`.
Interactive docs: port 8000, path `/docs`.
