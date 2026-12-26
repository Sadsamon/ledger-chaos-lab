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
- [ ] Phase 7: failure injection (Redis, worker and database faults)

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
- **Phase 6 first look (laptop-class sandbox, not published results):** sharding cut average
  lock wait about 9x on deposits (66 ms to 7.5 ms), but throughput barely moved. The API
  process, not the lock, was the next limit. Real numbers come from `make bench` in CI.

## Benchmarks
Run the **Bench** workflow in GitHub Actions, or `make bench`. The results table appears
in the run summary. Configurations: baseline (1 shard, pool 10), sharded (16, pool 10) and
sharded with pool 30. Deposits hit the hot rows; transfers are the control.

## API
Create keys: `docker compose exec api python -m ledger.seed me admin`.
Send it as `X-API-Key`. Money-moving POSTs also need `Idempotency-Key`.
Interactive docs: port 8000, path `/docs`.
