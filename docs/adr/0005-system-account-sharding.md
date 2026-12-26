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
