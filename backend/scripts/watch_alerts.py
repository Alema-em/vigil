"""Print one line per live alert from the WebSocket stream.

Usage:
    python -m scripts.watch_alerts --url ws://127.0.0.1:8000/ws/alerts
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

import websockets


async def watch(url: str) -> None:
    async with websockets.connect(url) as socket:
        async for raw in socket:
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict) or message.get("type") != "alert":
                continue
            data = message.get("data")
            if not isinstance(data, dict):
                continue
            reasons = data.get("reasons") or []
            first = reasons[0] if reasons else ""
            print(
                f"{data.get('level')}  risk={data.get('risk')}  "
                f"amount={data.get('amount')}  {first}",
                flush=True,
            )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Watch Vigil alerts on the WebSocket")
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws/alerts")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        asyncio.run(watch(args.url))
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"watch failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
