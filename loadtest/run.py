import asyncio
import json
import os
import statistics
import sys
import time
import uuid

import httpx

GATEWAY = os.getenv("GATEWAY_URL", "http://localhost:8000")
CONTROL = os.getenv("CONTROL_URL", GATEWAY)
ADMIN = {"Authorization": f"Bearer {os.getenv('ADMIN_TOKEN', '')}"}
CONCURRENCY, TOTAL = 50, int(sys.argv[1]) if len(sys.argv) > 1 else 500


async def one(client, key, limit):
    async with limit:
        body = {"model": "auto", "stream": True, "messages": [{"role": "user", "content": uuid.uuid4().hex}]}
        started = time.perf_counter()
        async with client.stream("POST", "/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"}) as response:
            response.raise_for_status()
            await response.aread()
        return float(response.headers["x-tomato-overhead-ms"]), (time.perf_counter() - started) * 1000


async def main():
    async with httpx.AsyncClient(base_url=GATEWAY, timeout=60, limits=httpx.Limits(max_connections=CONCURRENCY)) as client:
        key = (await client.post(f"{CONTROL}/api/eval/team", json={"rpm": TOTAL * 2}, headers=ADMIN)).json()["api_key"]
        limit = asyncio.Semaphore(CONCURRENCY)
        await asyncio.gather(*(one(client, key, limit) for _ in range(CONCURRENCY * 2)))
        results = await asyncio.gather(*(one(client, key, limit) for _ in range(TOTAL)))
    report = {"requests": TOTAL, "concurrency": CONCURRENCY}
    for name, values in zip(("overhead_ms", "total_ms"), zip(*results)):
        points = statistics.quantiles(values, n=100)
        report[name] = {"p50": round(points[49], 1), "p95": round(points[94], 1)}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
