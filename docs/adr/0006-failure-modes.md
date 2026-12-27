# ADR 0006: Failure modes and what the chaos suite proves
**Status:** accepted. Run with `make chaos`.

| fault | expected behaviour | guaranteed by |
|---|---|---|
| Redis down | payments continue, rate limiter fails open, events wait | outbox in Postgres |
| Redis hung | requests slow by the 1 s timeout, unless the breaker is open | circuit breaker |
| Worker killed | unfinished events are re-queued and settled once | sweeper, provider idempotency key |
| Redis data lost | queued messages vanish, then reappear | sweeper |
| Postgres restarted | errors during the outage, then recovery, no lost or doubled money | idempotent retries |

**Checks after every scenario:** balances equal ledger entries, every transfer balances, no
acknowledged deposit is missing, no deposit is applied twice, the outbox drains, and every
transfer settles.

**Breaker trade-off:** while open (10 s) the limiter allows everything, so abusive clients
get a free window. Availability wins over strictness here, and the metric
`ledger_rate_limit_breaker_opened_total` makes it visible.

**Limits of the method:** faults are crude (kill, pause, stop), not partial packet loss or
latency spikes; a Toxiproxy-style tool would be the next step. Everything runs on one
machine, so there is no network partition.

## Results (Chaos #1, CI)
| scenario | attempts | ok | p50 ms | p95 ms | p99 ms | drain s | provider dupes |
|---|---|---|---|---|---|---|---|
| redis_down | 427 | 100% | 7 | 25 | 80 | 1 | 0 |
| redis_hang_no_breaker | 102 | 100% | 1009 | 1016 | 1079 | 1 | 0 |
| redis_hang_breaker | 389 | 100% | 8 | 22 | 1008 | 1 | 0 |
| worker_crash | 427 | 100% | 9 | 17 | 23 | 9 | 3 |
| redis_data_loss | 516 | 100% | 9 | 15 | 34 | 4 | 0 |
| postgres_restart | 102 | 23.5% | 32 | 144 | 10010 | 0 | 0 |

The 3 provider duplicates in worker_crash were absorbed by the provider's idempotency key.
The breaker's p99 of about 1 s is the occasional probe that still waits out the timeout.
