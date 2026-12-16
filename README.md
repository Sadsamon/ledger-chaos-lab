# Fault-Tolerant Payment & Ledger Engine + Chaos Lab

## Run (GitHub Codespaces or any Docker host)
    make up
    curl localhost:8000/ready
    make test

## Status
- [x] Phase 1: architecture
- [x] Phase 2: scaffold and schema
- [ ] Phase 3: transfer and FX write path, idempotency, concurrency tests

Decisions are in `docs/adr/`.

## Engineering log
- **Phase 2:** balance is enforced by a deferred trigger. Known gaps: it cannot check that
  `accounts.balance` matches the entries, or require a transfer to have entries. It also
  lets a balanced pair be appended to an old transfer. The service layer and a
  reconciliation check must cover these.
