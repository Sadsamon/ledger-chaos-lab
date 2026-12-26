"""Turn k6 summaries plus before/after /metrics scrapes into a markdown table."""
import json
import re
import sys
from pathlib import Path


def prom_value(path: Path, name: str) -> float:
    match = re.search(rf"^{name} ([0-9.e+-]+)$", path.read_text(), re.M)
    return float(match.group(1)) if match else 0.0


def metric(data: dict, name: str) -> dict:
    return data["metrics"].get(f"{name}{{scenario:load}}") or data["metrics"][name]


def main(folder: str) -> None:
    rows = []
    for summary in sorted(Path(folder).glob("*.json")):
        config, scenario = summary.stem.split("__")
        data = json.loads(summary.read_text())
        reqs, dur, failed = (metric(data, m) for m in
                             ("http_reqs", "http_req_duration", "http_req_failed"))
        before = Path(folder, f"{summary.stem}.before.prom")
        after = Path(folder, f"{summary.stem}.after.prom")
        count = prom_value(after, "ledger_account_lock_wait_seconds_count") - prom_value(
            before, "ledger_account_lock_wait_seconds_count")
        total = prom_value(after, "ledger_account_lock_wait_seconds_sum") - prom_value(
            before, "ledger_account_lock_wait_seconds_sum")
        failure = failed.get("value", failed.get("rate", 0)) * 100
        rows.append(
            f"| {config} | {scenario} | {reqs['rate']:.0f} | {dur['med']:.0f} | "
            f"{dur['p(95)']:.0f} | {dur['p(99)']:.0f} | {failure:.1f}% | "
            f"{(total / count * 1000) if count else 0:.1f} |"
        )
    print("| config | scenario | req/s | p50 ms | p95 ms | p99 ms | failed | avg lock wait ms |")
    print("|---|---|---|---|---|---|---|---|")
    print("\n".join(rows))


if __name__ == "__main__":
    main(sys.argv[1])
