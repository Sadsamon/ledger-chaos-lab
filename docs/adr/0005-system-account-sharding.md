# ADR 0005: Shard the house and external accounts
**Status:** accepted. Benchmarked with `make bench`.

**Problem:** every deposit locks the one external account for its currency, and every FX
transfer locks two house accounts. Those rows serialise unrelated customers.

**Decision:** keep 16 shards per system account. Each request picks one at random.
`SYSTEM_ACCOUNT_SHARDS=1` reproduces the baseline, so before and after use the same code.

**Why it is safe:** the double-entry rules are unchanged, and the reconciliation test still
holds. Lock order stays by account id, so shards cannot cause deadlocks.

**Cost:** the true external or house balance is now a sum across shards. Reading it needs
an aggregate query, and a per-shard balance means nothing alone.

**Method limits:** k6 runs on the same machine as the database, with a fixed number of
users (a closed model), so latency is understated under overload. Compare configurations
from the same run, not absolute numbers.

## Results (Bench #1, one run per row)
| config | scenario | req/s | p95 ms | avg lock wait ms |
|---|---|---|---|---|
| baseline | deposits | 277 | 153 | 27.1 |
| sharded | deposits | 314 | 151 | 2.6 |
| sharded, pool 30 | deposits | 283 | 175 | 23.2 |
| baseline | transfers (control) | 325 | 144 | 1.6 |
| sharded | transfers (control) | 297 | 156 | 1.8 |

Sharding removed the lock queue (10x lower wait). It did not raise throughput beyond the
noise seen in the control, because CPU became the limit. Pool 30 moved the queue back onto
the rows, so the pool size stays at 10.
