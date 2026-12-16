# ADR 0002: Locked, single-use FX quotes
**Status:** accepted.

**Decision:** a conversion spends an expiring quote. Each currency balances separately
through house accounts. Amounts are integer minor units; payouts round down.

**Why:** the customer knows the result up front, and history can be reproduced.

**Cost:** the house carries rate risk until expiry; extra rows and locks.
