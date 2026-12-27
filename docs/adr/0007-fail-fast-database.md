# ADR 0007: Fail fast when Postgres is unreachable
**Status:** implemented and measured (Chaos #2).

**Problem:** in Chaos #1, during a Postgres outage only 23.5% of attempts succeeded and p99
was 10,010 ms, the client timeout. Requests hung. The cause is unconfirmed; the leading
suspect is connection attempts that wait far longer than the 3 s pool timeout (asyncpg's
connect timeout defaults to 60 s).

**Change:** a 2 s connect timeout on the API's engine, and a handler that turns database
connection errors into `503 database_unavailable` with `Retry-After`, instead of a hang or
a generic 500.

**Result (Chaos #2, postgres_restart, same scenario as Chaos #1):**
| run | attempts | ok | p50 ms | p95 ms | p99 ms | ambiguous |
|---|---|---|---|---|---|---|
| #1 before | 102 | 23.5% | 32 | 144 | 10010 | 4 |
| #2 after | 189 | 15.3% | 6 | 11 | 88 | 8 |

p99 fell by two orders of magnitude and attempts nearly doubled, so requests no longer hang.
This is consistent with slow connection attempts being the cause; I did not separate DNS
from the connect itself. The lower success share is expected: the database is down, so
quick failures replace slow ones in the count. Ambiguous operations rose because the test
client now burns its 15 retries (0.5 s apart) faster than the outage lasts. The invariant
check allows for this and still passed. These are single runs.

**Not changed:** the worker and relay use their own synchronous connections.
