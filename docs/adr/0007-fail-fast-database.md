# ADR 0007: Fail fast when Postgres is unreachable
**Status:** implemented. Measurement pending (Chaos #2).

**Problem:** in Chaos #1, during a Postgres outage only 23.5% of attempts succeeded and p99
was 10,010 ms, the client timeout. Requests hung. The cause is unconfirmed; the leading
suspect is connection attempts that wait far longer than the 3 s pool timeout (asyncpg's
connect timeout defaults to 60 s).

**Change:** a 2 s connect timeout on the API's engine, and a handler that turns database
connection errors into `503 database_unavailable` with `Retry-After`, instead of a hang or
a generic 500.

**Expected result:** p99 during the outage drops from about 10 s to a few seconds. If it
does not, the hang is somewhere else (DNS, the Docker network, or the client), and this ADR
will say so.

**Not changed:** the worker and relay use their own synchronous connections.
