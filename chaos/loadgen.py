"""Open-loop load generator: fires requests at a fixed rate regardless of response time (like real users),
so a slow dependency shows up as latency and pile-up instead of silently lowering throughput."""

from __future__ import annotations

import argparse
import asyncio
import logging
import random

import httpx

log = logging.getLogger(__name__)


async def _one(client: httpx.AsyncClient) -> None:
    try:
        if random.random() < 0.4:
            await client.post("/orders")
        else:
            await client.get(f"/orders/ord_{random.getrandbits(40):010x}")
        if random.random() < 0.05:
            await client.get("/health")
    except httpx.HTTPError as e:
        log.debug("request failed: %s", e)


async def generate(base_url: str, rps: float, seconds: float) -> None:
    async with httpx.AsyncClient(base_url=base_url, timeout=10) as client:
        tasks = []
        for _ in range(int(rps * seconds)):
            tasks.append(asyncio.create_task(_one(client)))
            await asyncio.sleep(1 / rps)
        await asyncio.gather(*tasks)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--rps", type=float, default=20)
    p.add_argument("--seconds", type=float, default=30)
    a = p.parse_args()
    asyncio.run(generate(a.url, a.rps, a.seconds))
