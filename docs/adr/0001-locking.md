# ADR 0001: Pessimistic row locks under READ COMMITTED
**Status:** accepted, to be benchmarked against SERIALIZABLE.

**Decision:** lock affected accounts with `SELECT ... FOR UPDATE` in ascending ID order.

**Why:** predictable waiting, no serialization retry loop, ordering prevents deadlocks.

**Cost:** house and external accounts become hot rows. We will measure this before fixing it.
