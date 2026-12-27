# Interview notes

Every number below is from a real GitHub Actions run (Bench #1, Chaos #1).
Runs were single, on shared runners, so quote ratios and mechanisms, not absolutes.

## The pitch (30 seconds)
A multi-currency double-entry ledger in Postgres with idempotent writes, a transactional
outbox for reliable settlement, and a chaos lab that kills Redis, the worker and Postgres
under load, then proves no money was lost or doubled.

## Questions to expect
**How do you stop double spends?** Account rows are locked in id order inside one
transaction, and a database constraint refuses negative wallets. With the locks removed,
my concurrency test fails: the constraint still protects the money, but callers see server
errors instead of a clean 409.

**How does idempotency work?** The key is claimed in the same transaction as the money. A
concurrent duplicate blocks on the key's row, then replays the stored response. A crash
rolls back both. Rejections are stored too, so retrying "insufficient funds" gives the same
answer. Reusing a key with a different body is a 422.

**Why an outbox?** Publishing to a broker directly can lose events or announce rolled-back
transfers. Events commit with the ledger, and a relay publishes them. Delivery is at least
once, so the worker and the provider deduplicate.

**Why keep retry state in Postgres, not Celery?** Redis can lose messages. Attempts and
backoff live with the event, so a Redis wipe loses nothing. A sweeper re-queues events that
were published but never finished. Chaos #1: Redis wiped, drained in 4 s.

**What did the benchmarks show?** Sharding the shared accounts cut deposit lock wait about
10x (27.1 to 2.6 ms). Throughput did not clearly improve: the control moved 297 to 325 req/s,
so 277 to 314 is inside the noise. A bigger pool (30) made lock wait worse (23.2 ms). The
ceiling was CPU near 300 req/s. Honest summary: I fixed the lock queue, then found CPU.

**What did chaos testing find?** A hung Redis (not dead) made median latency 1,009 ms,
because the rate limiter waited out its 1 s timeout on every request. A circuit breaker
brought it to 8 ms. A dead Redis was harmless. Worker kills produced 3 duplicate provider
calls, absorbed by idempotency keys. During a Postgres outage, requests hung (p99 10,010 ms).
A 2 s connect timeout plus a 503 handler brought p99 to 88 ms (Chaos #2, single run).

**What is wrong with it?** A dead-lettered transfer stays `posted` with no reversal. Worker
metrics are missing. The rate limiter is a fixed window (up to 2x burst at boundaries) and
the breaker opens the door for 10 s. Faults are crude (kill, pause, stop). Benchmarks share
a machine with the database.

## Claims to avoid
- "Sharding doubled throughput." It did not.
- "Exactly once." It is at-least-once delivery with deduplication.
- Absolute req/s as capacity. They come from a small shared runner.
- Anything from my sandbox runs. Only CI numbers are in this repo.
