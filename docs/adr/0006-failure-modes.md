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
