import argparse
import asyncio
import os
import statistics
import time

import httpx
from dotenv import load_dotenv

load_dotenv()


async def run_load_test(url: str, tenant_id: str, total: int, concurrency: int) -> None:
    sem = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    errors: list[str] = []

    async def send_one(client: httpx.AsyncClient, idx: int) -> None:
        async with sem:
            t0 = time.perf_counter()
            try:
                resp = await client.post(
                    url,
                    json={"tenant_id": tenant_id, "ticket_text": f"Load test ticket #{idx}: how do rate limits work?"},
                    headers={"X-Service-Key": os.getenv("SERVICE_API_KEY", "")},
                )
                dt = time.perf_counter() - t0
                latencies.append(dt)
                if resp.status_code != 200:
                    errors.append(f"#{idx}: HTTP {resp.status_code}")
            except Exception as exc:
                latencies.append(time.perf_counter() - t0)
                errors.append(f"#{idx}: {type(exc).__name__}: {exc}")

    t_start = time.perf_counter()
    async with httpx.AsyncClient(timeout=120.0) as client:
        await asyncio.gather(*[send_one(client, i) for i in range(total)])
    total_time = time.perf_counter() - t_start

    latencies.sort()
    p50 = statistics.median(latencies) if latencies else 0.0
    p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0.0
    rpm = (total / total_time) * 60 if total_time > 0 else 0.0

    print(f"Total: {total} | Concurrency: {concurrency} | Wall: {total_time:.2f}s | Throughput: {rpm:.1f} req/min")
    print(f"p50: {p50:.2f}s | p95: {p95:.2f}s | Errors: {len(errors)}")
    for err in errors[:10]:
        print(" ", err)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000/tickets/process")
    parser.add_argument("--tenant-id", default=os.getenv("TENANT_ID", ""))
    parser.add_argument("--total", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()
    asyncio.run(run_load_test(args.url, args.tenant_id, args.total, args.concurrency))
