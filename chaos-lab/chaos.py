"""Fault injection under load. Needs: pip install httpx, and a running stack.

Every scenario applies a fault while a steady client keeps depositing, heals it,
waits for the outbox to drain, then checks that no money was lost or created.
"""
import argparse
import collections
import json
import os
import random
import subprocess
import sys
import threading
import time
import uuid

import httpx

API = os.environ.get("API_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:9000")
DRAIN_TIMEOUT = 150


class DockerDriver:
    def _dc(self, *args, env=None, check=True):
        return subprocess.run(["docker", "compose", *args], capture_output=True, text=True,
                              check=check, env={**os.environ, **(env or {})})

    def start(self, service): self._dc("start", service)
    def stop(self, service): self._dc("stop", service)
    def kill(self, service): self._dc("kill", service)
    def pause(self, service): self._dc("pause", service)
    def unpause(self, service): self._dc("unpause", service)
    def flush_redis(self): self._dc("exec", "-T", "redis", "redis-cli", "flushall")

    def recreate_api(self, env):
        self._dc("up", "-d", "--force-recreate", "api", env=env)

    def sql(self, query):
        out = self._dc("exec", "-T", "postgres", "psql", "-U", "ledger_owner", "-d", "ledger",
                       "-tA", "-c", query)
        return out.stdout.strip()

    def make_key(self):
        out = self._dc("exec", "-T", "api", "python", "-m", "ledger.seed", "chaos", "admin")
        return out.stdout.strip()


def wait_for(check, seconds, label):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if check():
                return True
        except Exception:
            pass
        time.sleep(1)
    print(f"  (gave up waiting for {label})", flush=True)
    return False


def pct(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p / 100))] * 1000 if values else 0.0


class Load:
    """Steady depositors. Each operation retries with the SAME idempotency key."""

    def __init__(self, key, wallets, workers=8, interval=0.2):
        self.key, self.wallets, self.workers, self.interval = key, wallets, workers, interval
        self.attempts, self.unexpected = [], []
        self.acked, self.ambiguous = collections.Counter(), collections.Counter()
        self.lock, self.halt, self.threads = threading.Lock(), threading.Event(), []

    def start(self):
        for _ in range(self.workers):
            thread = threading.Thread(target=self._loop, daemon=True)
            thread.start()
            self.threads.append(thread)

    def stop(self):
        self.halt.set()
        for thread in self.threads:
            thread.join(90)

    def _loop(self):
        client = httpx.Client(base_url=API, headers={"X-API-Key": self.key}, timeout=10)
        while not self.halt.is_set():
            self._operation(client)
            time.sleep(self.interval)

    def _operation(self, client):
        wallet, key = random.choice(self.wallets), str(uuid.uuid4())
        for _ in range(15):
            started = time.time()
            try:
                status = client.post("/deposits", json={"account_id": wallet, "amount": 1},
                                     headers={"Idempotency-Key": key}).status_code
            except httpx.HTTPError:
                status = 0
            with self.lock:
                self.attempts.append((started, time.time() - started, status))
            if status == 201:
                with self.lock:
                    self.acked[wallet] += 1
                return
            if status in (0, 429) or status >= 500:
                time.sleep(0.5)
                continue
            with self.lock:
                self.unexpected.append(status)
            return
        with self.lock:
            self.ambiguous[wallet] += 1

    def window(self, start, end):
        return [a for a in self.attempts if start <= a[0] <= end]


def provider(path, body=None):
    if body is None:
        return httpx.get(f"{PROVIDER}{path}", timeout=5).json()
    return httpx.post(f"{PROVIDER}{path}", json=body, timeout=5).json()


def run_scenario(d, key, name, inject, heal, fault_s=10, pre=None, min_availability=None):
    print(f"\n== {name}", flush=True)
    if pre:
        pre()
        wait_for(lambda: httpx.get(f"{API}/ready", timeout=3).status_code in (200, 503), 60, "api")
    http = httpx.Client(base_url=API, headers={"X-API-Key": key}, timeout=10)
    wallets = [http.post("/accounts", json={"currency": "USD"}).json()["id"] for _ in range(10)]
    before = provider("/stats")
    load = Load(key, wallets)
    load.start()
    time.sleep(3)
    t_fault = time.time()
    inject()
    time.sleep(fault_s)
    t_heal = time.time()
    heal()
    time.sleep(5)
    load.stop()

    window = load.window(t_fault, t_heal + 1)
    ok = [a for a in window if a[2] == 201]
    latencies = [a[1] for a in window]
    availability = len(ok) / len(window) if window else 0.0

    ids = ",".join(f"'{w}'" for w in wallets)
    pending = (
        "SELECT count(*) FROM outbox_events o JOIN transfers t ON t.id = o.aggregate_id "
        f"WHERE t.dest_account_id IN ({ids}) "
        "AND NOT EXISTS (SELECT 1 FROM processed_events p WHERE p.event_id = o.id) "
        "AND NOT EXISTS (SELECT 1 FROM dead_letters x WHERE x.event_id = o.id AND x.replayed_at IS NULL)"
    )
    started = time.time()
    drained = wait_for(lambda: d.sql(pending) == "0", DRAIN_TIMEOUT, "outbox drain")
    drain_s = time.time() - started

    failures = []
    if load.unexpected:
        failures.append(f"unexpected statuses {sorted(set(load.unexpected))}")
    if not drained:
        failures.append("outbox did not drain")
    unsettled = d.sql(f"SELECT count(*) FROM transfers WHERE dest_account_id IN ({ids}) "
                      "AND status <> 'settled'")
    if drained and unsettled != "0":
        failures.append(f"{unsettled} transfers not settled")
    if d.sql("SELECT count(*) FROM (SELECT a.id FROM accounts a LEFT JOIN ledger_entries e "
             "ON e.account_id = a.id GROUP BY a.id HAVING a.balance <> COALESCE(SUM(CASE "
             "e.direction WHEN 'credit' THEN e.amount ELSE -e.amount END), 0)) x") != "0":
        failures.append("balances differ from ledger entries")
    if d.sql("SELECT count(*) FROM (SELECT transfer_id, currency FROM ledger_entries GROUP BY 1, 2 "
             "HAVING sum(CASE direction WHEN 'credit' THEN amount ELSE -amount END) <> 0) x") != "0":
        failures.append("unbalanced transfer found")
    balances = dict(line.split("|") for line in
                    d.sql(f"SELECT id, balance FROM accounts WHERE id IN ({ids})").splitlines())
    for wallet in wallets:
        low, high = load.acked[wallet], load.acked[wallet] + load.ambiguous[wallet]
        if not low <= int(balances[wallet]) <= high:
            failures.append(f"wallet {wallet[:8]}: balance {balances[wallet]} not in [{low}, {high}]")
    if min_availability is not None and availability < min_availability:
        failures.append(f"availability {availability:.1%} below {min_availability:.0%}")

    after = provider("/stats")
    calls, unique = after["calls"] - before["calls"], after["unique"] - before["unique"]
    row = {
        "scenario": name, "attempts": len(window), "ok": f"{availability:.1%}",
        "p50": round(pct(latencies, 50)), "p95": round(pct(latencies, 95)),
        "p99": round(pct(latencies, 99)), "drain_s": round(drain_s),
        "acked": sum(load.acked.values()), "ambiguous": sum(load.ambiguous.values()),
        "provider_dupes": calls - unique, "result": "PASS" if not failures else "FAIL",
    }
    print(json.dumps(row), flush=True)
    for failure in failures:
        print(f"  FAILED: {failure}", flush=True)
    return row, failures


def scenarios(d, key):
    api_env = lambda breaker: (lambda: d.recreate_api({"RATE_LIMIT_BREAKER": breaker}))

    def flush_then_start():
        d.flush_redis()
        d.start("worker")

    def provider_slow(value):
        return lambda: provider("/mode", {"delay": value})

    def worker_crash_pre():
        provider("/mode", {"delay": 0.05})

    return {
        "redis_down": dict(inject=lambda: d.kill("redis"), heal=lambda: d.start("redis"),
                           pre=api_env("1"), min_availability=0.99),
        "redis_hang_no_breaker": dict(inject=lambda: d.pause("redis"),
                                      heal=lambda: d.unpause("redis"), pre=api_env("0")),
        "redis_hang_breaker": dict(inject=lambda: d.pause("redis"),
                                   heal=lambda: d.unpause("redis"), pre=api_env("1"),
                                   min_availability=0.99),
        "worker_crash": dict(inject=lambda: d.kill("worker"), heal=lambda: d.start("worker"),
                             pre=worker_crash_pre),
        "redis_data_loss": dict(inject=lambda: d.stop("worker"), heal=flush_then_start,
                                pre=provider_slow(0)),
        "postgres_restart": dict(inject=lambda: d.stop("postgres"),
                                 heal=lambda: (d.start("postgres"),
                                               wait_for(lambda: d.sql("SELECT 1") == "1", 60, "postgres"))),
    }


def main(d, only=None):
    key = d.make_key()
    table, failed = [], False
    for name, spec in scenarios(d, key).items():
        if only and name not in only:
            continue
        row, failures = run_scenario(d, key, name, **spec)
        table.append(row)
        failed = failed or bool(failures)
    provider("/mode", {})
    print("\n| scenario | attempts | ok | p50 ms | p95 ms | p99 ms | drain s | acked | ambiguous | provider dupes | result |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in table:
        print(f"| {r['scenario']} | {r['attempts']} | {r['ok']} | {r['p50']} | {r['p95']} | "
              f"{r['p99']} | {r['drain_s']} | {r['acked']} | {r['ambiguous']} | "
              f"{r['provider_dupes']} | {r['result']} |")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*")
    main(DockerDriver(), parser.parse_args().only)
