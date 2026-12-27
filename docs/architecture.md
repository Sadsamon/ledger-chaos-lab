# Architecture

## Components
```mermaid
flowchart LR
  C[Client] -->|X-API-Key, Idempotency-Key| API[FastAPI API]
  API -->|one transaction| PG[(PostgreSQL)]
  API -.->|rate limit counters| R[(Redis)]
  REL[Relay and sweeper] -->|poll outbox, SKIP LOCKED| PG
  REL -->|publish event id| R
  R --> W[Celery worker]
  W -->|settle with idempotency key| P[Fake provider]
  W -->|processed_events, status| PG
  PROM[Prometheus] -->|scrape| API
  PROM -->|scrape| REL
  GR[Grafana] --> PROM
```
PostgreSQL is the only source of truth. Redis holds rate-limit counters and the message
queue, and everything in it can be rebuilt.

## The write path (one transaction)
```mermaid
sequenceDiagram
  participant C as Client
  participant A as API
  participant D as PostgreSQL
  C->>A: POST /transfers with Idempotency-Key
  A->>D: BEGIN
  A->>D: claim the key (INSERT ON CONFLICT DO NOTHING)
  A->>D: lock accounts in id order
  A->>D: check balance, write transfer and entries, update balances
  A->>D: write outbox event and audit record
  A->>D: store the response on the key, COMMIT
  A-->>C: 201, or the stored response on a replay
```
A duplicate request waits on the key's row, then replays the stored response. A crash
before COMMIT rolls back the key together with the money.

## Event lifecycle
```mermaid
stateDiagram-v2
  [*] --> Pending: committed with the transfer
  Pending --> Published: relay publishes
  Published --> Settled: worker succeeds
  Published --> Pending: failure, backoff, attempts + 1
  Published --> Pending: sweeper, no result in time
  Published --> Dead: fifth failure
  Dead --> Pending: admin replay
```
Delivery is at least once. The worker and the provider both deduplicate on the event id.
