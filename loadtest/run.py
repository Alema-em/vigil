"""Stepped ingest load test against a running Vigil API.

Builds a mixed labeled traffic list with the simulator, then POSTs it at
increasing target rates. Each step lasts 15 seconds by default and records
achieved throughput, latency percentiles and error rate.

Usage:
    python loadtest/run.py --url http://127.0.0.1:8000 --label baseline
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from simulator.generate import plan_simulation  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"
DEFAULT_RATES = (50, 100, 200, 400, 800, 1600, 3200)
KEEP_UP_RATIO = 0.90
MAX_ERROR_RATE = 0.01


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile. Empty input returns 0."""
    if not values:
        return 0.0
    if pct <= 0:
        return min(values)
    if pct >= 100:
        return max(values)
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return ordered[rank - 1]


def keeps_up(target: float, achieved: float, error_rate: float) -> bool:
    return achieved >= target * KEEP_UP_RATIO and error_rate <= MAX_ERROR_RATE


def hardware_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
    }
    if sys.platform == "win32":
        try:
            import subprocess

            raw = subprocess.check_output(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    (
                        "$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1; "
                        "$cs = Get-CimInstance Win32_ComputerSystem; "
                        "Write-Output ($cpu.Name.Trim() + '|' + "
                        "[math]::Round($cs.TotalPhysicalMemory/1GB,1))"
                    ),
                ],
                text=True,
                timeout=15,
            ).strip()
            name, ram = raw.split("|", 1)
            info["cpu"] = name
            info["ram_gb"] = float(ram)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return info


def build_payloads(*, accounts: int, days: int, seed: int, fraud_rate: float) -> list[dict[str, Any]]:
    events = plan_simulation(
        accounts=accounts,
        days=days,
        seed=seed,
        fraud_rate=fraud_rate,
        start=datetime(2026, 3, 1, tzinfo=UTC),
    )
    payloads: list[dict[str, Any]] = []
    for item in events:
        payload = item.transaction.model_dump(mode="json")
        # Fresh ids so a second run against the same database is not all 409s.
        payload["id"] = str(uuid4())
        payloads.append(payload)
    return payloads


async def wait_healthy(client: httpx.AsyncClient, url: str) -> None:
    deadline = time.perf_counter() + 60
    last = "no response"
    while time.perf_counter() < deadline:
        try:
            response = await client.get(f"{url.rstrip('/')}/health")
            if response.status_code == 200:
                return
            last = f"status {response.status_code}"
        except httpx.HTTPError as exc:
            last = str(exc)
        await asyncio.sleep(0.5)
    raise RuntimeError(f"API at {url} did not become healthy: {last}")


async def run_step(
    client: httpx.AsyncClient,
    url: str,
    payloads: list[dict[str, Any]],
    *,
    start_index: int,
    rate: float,
    duration: float,
) -> tuple[dict[str, Any], int]:
    endpoint = f"{url.rstrip('/')}/transactions"
    planned = max(1, int(rate * duration))
    available = len(payloads) - start_index
    if available <= 0:
        raise RuntimeError("ran out of prepared transactions")
    count = min(planned, available)
    latencies: list[float] = []
    errors = 0
    completed = 0
    lock = asyncio.Lock()
    concurrency = max(32, int(rate * 2))
    semaphore = asyncio.Semaphore(concurrency)

    async def one(index: int, scheduled: float) -> None:
        nonlocal errors, completed
        delay = scheduled - time.perf_counter()
        if delay > 0:
            await asyncio.sleep(delay)
        async with semaphore:
            started = time.perf_counter()
            ok = False
            try:
                response = await client.post(endpoint, json=payloads[index])
                ok = response.status_code == 201
            except httpx.HTTPError:
                ok = False
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            async with lock:
                latencies.append(elapsed_ms)
                completed += 1
                if not ok:
                    errors += 1

    wall_start = time.perf_counter()
    tasks = [
        asyncio.create_task(one(start_index + i, wall_start + i / rate)) for i in range(count)
    ]
    await asyncio.gather(*tasks)
    wall = time.perf_counter() - wall_start
    achieved = completed / wall if wall > 0 else 0.0
    error_rate = errors / completed if completed else 1.0
    step = {
        "target_tx_s": rate,
        "planned": count,
        "completed": completed,
        "errors": errors,
        "error_rate": round(error_rate, 4),
        "duration_s": round(wall, 3),
        "achieved_tx_s": round(achieved, 2),
        "p50_ms": round(percentile(latencies, 50), 2),
        "p95_ms": round(percentile(latencies, 95), 2),
        "p99_ms": round(percentile(latencies, 99), 2),
        "mean_ms": round(statistics.fmean(latencies), 2) if latencies else 0.0,
        "kept_up": keeps_up(rate, achieved, error_rate),
    }
    return step, start_index + count


def print_table(steps: list[dict[str, Any]]) -> None:
    header = (
        f"{'target':>8} {'achieved':>10} {'p50_ms':>8} {'p95_ms':>8} "
        f"{'p99_ms':>8} {'errors':>8} {'kept_up':>8}"
    )
    print(header)
    print("-" * len(header))
    for step in steps:
        print(
            f"{step['target_tx_s']:8.0f} {step['achieved_tx_s']:10.2f} "
            f"{step['p50_ms']:8.2f} {step['p95_ms']:8.2f} {step['p99_ms']:8.2f} "
            f"{step['error_rate']:8.4f} {str(step['kept_up']):>8}"
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stepped POST /transactions load test")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--duration", type=float, default=15.0, help="seconds per step")
    parser.add_argument("--accounts", type=int, default=400)
    parser.add_argument("--days", type=int, default=40)
    parser.add_argument("--seed", type=int, default=99)
    parser.add_argument("--fraud-rate", type=float, default=0.05)
    parser.add_argument("--label", default="run", help="results file stem")
    parser.add_argument(
        "--rates",
        default=",".join(str(rate) for rate in DEFAULT_RATES),
        help="comma-separated target rates",
    )
    args = parser.parse_args(argv)
    if args.duration <= 0 or not math.isfinite(args.duration):
        parser.error("--duration must be positive")
    return args


async def async_main(args: argparse.Namespace) -> int:
    rates = [float(part) for part in args.rates.split(",") if part.strip()]
    if not rates or any(rate <= 0 for rate in rates):
        raise ValueError("rates must be positive")

    print(
        f"planning mixed traffic: {args.accounts} accounts, {args.days} days, "
        f"seed {args.seed}, fraud {args.fraud_rate}",
        file=sys.stderr,
    )
    payloads = build_payloads(
        accounts=args.accounts,
        days=args.days,
        seed=args.seed,
        fraud_rate=args.fraud_rate,
    )
    print(f"prepared {len(payloads)} transactions", file=sys.stderr)

    timeout = httpx.Timeout(30.0)
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=100)
    steps: list[dict[str, Any]] = []
    index = 0
    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        await wait_healthy(client, args.url)
        for rate in rates:
            step, index = await run_step(
                client,
                args.url,
                payloads,
                start_index=index,
                rate=rate,
                duration=args.duration,
            )
            steps.append(step)
            print(
                f"step {rate:.0f} tx/s: achieved {step['achieved_tx_s']} "
                f"p95 {step['p95_ms']} ms errors {step['errors']}",
                file=sys.stderr,
            )
            if not step["kept_up"]:
                break
            if index >= len(payloads):
                print("payload list exhausted", file=sys.stderr)
                break

    print_table(steps)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report = {
        "label": args.label,
        "url": args.url,
        "started_at": stamp,
        "duration_s": args.duration,
        "accounts": args.accounts,
        "days": args.days,
        "seed": args.seed,
        "fraud_rate": args.fraud_rate,
        "payloads": len(payloads),
        "hardware": hardware_info(),
        "steps": steps,
    }
    path = RESULTS_DIR / f"{args.label}-{stamp}.json"
    latest = RESULTS_DIR / "latest.json"
    text = json.dumps(report, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")
    latest.write_text(text, encoding="utf-8")
    print(f"wrote {path}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return asyncio.run(async_main(args))
    except (httpx.HTTPError, RuntimeError, ValueError, OSError) as exc:
        print(f"load test failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
