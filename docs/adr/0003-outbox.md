# ADR 0003: Transactional outbox
**Status:** accepted, not yet implemented.

**Decision:** write events in the same transaction as the ledger; a relay publishes them.

**Why:** publishing directly can lose events or announce rolled-back transfers.

**Cost:** delivery is at least once, so consumers deduplicate. Redis can lose a published
message, so a sweeper must re-send events with no processed record.
