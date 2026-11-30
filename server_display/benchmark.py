#!/usr/bin/env python3
"""Simple load testing script for comparing old vs new server."""
import argparse
import asyncio
import statistics
import time
from urllib.request import urlopen
from urllib.error import URLError
import json


def sync_request(url: str) -> float:
    """Make a synchronous request and return response time in ms."""
    start = time.perf_counter()
    try:
        with urlopen(url, timeout=10) as resp:
            resp.read()
        return (time.perf_counter() - start) * 1000
    except Exception as e:
        return -1


def run_sync_benchmark(url: str, num_requests: int, concurrency: int) -> dict:
    """Run synchronous benchmark (for old server comparison)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    times = []
    errors = 0
    start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(sync_request, url) for _ in range(num_requests)]
        for future in as_completed(futures):
            t = future.result()
            if t < 0:
                errors += 1
            else:
                times.append(t)

    elapsed = time.perf_counter() - start

    if not times:
        return {"error": "All requests failed"}

    return {
        "total_requests": num_requests,
        "successful": len(times),
        "errors": errors,
        "total_time_s": round(elapsed, 2),
        "requests_per_sec": round(num_requests / elapsed, 1),
        "latency_ms": {
            "min": round(min(times), 1),
            "max": round(max(times), 1),
            "mean": round(statistics.mean(times), 1),
            "p50": round(statistics.median(times), 1),
            "p95": round(sorted(times)[int(len(times) * 0.95)] if len(times) > 20 else max(times), 1),
            "p99": round(sorted(times)[int(len(times) * 0.99)] if len(times) > 100 else max(times), 1),
        },
    }


async def async_request(session, url: str) -> float:
    """Make an async request and return response time in ms."""
    start = time.perf_counter()
    try:
        async with session.get(url) as resp:
            await resp.read()
        return (time.perf_counter() - start) * 1000
    except Exception:
        return -1


async def run_async_benchmark(url: str, num_requests: int, concurrency: int) -> dict:
    """Run async benchmark using aiohttp."""
    try:
        import aiohttp
    except ImportError:
        return {"error": "aiohttp not installed, using sync benchmark"}

    times = []
    errors = 0
    start = time.perf_counter()

    connector = aiohttp.TCPConnector(limit=concurrency)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [async_request(session, url) for _ in range(num_requests)]
        results = await asyncio.gather(*tasks)

    for t in results:
        if t < 0:
            errors += 1
        else:
            times.append(t)

    elapsed = time.perf_counter() - start

    if not times:
        return {"error": "All requests failed"}

    return {
        "total_requests": num_requests,
        "successful": len(times),
        "errors": errors,
        "total_time_s": round(elapsed, 2),
        "requests_per_sec": round(num_requests / elapsed, 1),
        "latency_ms": {
            "min": round(min(times), 1),
            "max": round(max(times), 1),
            "mean": round(statistics.mean(times), 1),
            "p50": round(statistics.median(times), 1),
            "p95": round(sorted(times)[int(len(times) * 0.95)] if len(times) > 20 else max(times), 1),
            "p99": round(sorted(times)[int(len(times) * 0.99)] if len(times) > 100 else max(times), 1),
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Load test the inventory server")
    parser.add_argument("--url", default="http://localhost:8000/api/search?limit=10")
    parser.add_argument("--requests", "-n", type=int, default=500)
    parser.add_argument("--concurrency", "-c", type=int, default=50)
    parser.add_argument("--sync", action="store_true", help="Use sync requests (ThreadPool)")
    args = parser.parse_args()

    print(f"Benchmarking: {args.url}")
    print(f"Requests: {args.requests}, Concurrency: {args.concurrency}")
    print("-" * 50)

    if args.sync:
        result = run_sync_benchmark(args.url, args.requests, args.concurrency)
    else:
        try:
            import aiohttp
            result = asyncio.run(run_async_benchmark(args.url, args.requests, args.concurrency))
        except ImportError:
            print("aiohttp not available, falling back to sync")
            result = run_sync_benchmark(args.url, args.requests, args.concurrency)

    if "error" in result:
        print(f"Error: {result['error']}")
        return 1

    print(f"Completed: {result['successful']}/{result['total_requests']} ({result['errors']} errors)")
    print(f"Total time: {result['total_time_s']}s")
    print(f"Throughput: {result['requests_per_sec']} req/s")
    print(f"Latency (ms):")
    print(f"  Min: {result['latency_ms']['min']}")
    print(f"  Mean: {result['latency_ms']['mean']}")
    print(f"  P50: {result['latency_ms']['p50']}")
    print(f"  P95: {result['latency_ms']['p95']}")
    print(f"  P99: {result['latency_ms']['p99']}")
    print(f"  Max: {result['latency_ms']['max']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
