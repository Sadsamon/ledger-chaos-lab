#!/usr/bin/env bash
# Starts the full stack with fast sweeping, then runs every fault scenario.
set -euo pipefail
cd "$(dirname "$0")/.."
test -f .env || cp .env.example .env
mkdir -p results
export RATE_LIMIT_PER_MINUTE=100000000 SWEEP_AFTER_SECONDS=10
docker compose up -d --build --wait postgres redis api relay worker provider
for _ in $(seq 1 60); do curl -sf localhost:8000/ready >/dev/null && break; sleep 1; done
python3 chaos-lab/chaos.py "$@" | tee results/chaos.md
