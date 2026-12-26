#!/usr/bin/env bash
# Benchmarks the write path under three configurations. Relay and worker are
# left stopped so the numbers measure the API and database only.
set -euo pipefail
cd "$(dirname "$0")/.."
K6_IMAGE="grafana/k6:1.0.0"
OUT=results
rm -rf "$OUT"; mkdir -p "$OUT"; chmod 777 "$OUT"
test -f .env || cp .env.example .env

docker compose up -d --build --wait postgres redis
docker compose run --rm --build migrate

run_config() {
  local name=$1 shards=$2 pool=$3
  echo "== $name (shards=$shards, pool=$pool)"
  SYSTEM_ACCOUNT_SHARDS=$shards DB_POOL_SIZE=$pool RATE_LIMIT_PER_MINUTE=100000000 \
    docker compose up -d --force-recreate api
  for _ in $(seq 1 60); do curl -sf localhost:8000/ready >/dev/null && break; sleep 1; done
  local key
  key=$(docker compose exec -T api python -m ledger.seed bench admin | tr -d '\r\n')
  for scenario in deposits transfers; do
    local run="${name}__${scenario}"
    curl -s localhost:8000/metrics > "$OUT/$run.before.prom"
    docker run --rm --network host \
      -v "$PWD/chaos-lab/load:/scripts:ro" -v "$PWD/$OUT:/out" \
      -e BASE_URL=http://localhost:8000 -e API_KEY="$key" -e SCENARIO="$scenario" \
      "$K6_IMAGE" run --quiet --summary-export="/out/$run.json" /scripts/k6.js
    curl -s localhost:8000/metrics > "$OUT/$run.after.prom"
  done
}

run_config a-baseline 1 10
run_config b-sharded 16 10
run_config c-sharded-pool30 16 30

python3 chaos-lab/summarize.py "$OUT" | tee "$OUT/summary.md"
