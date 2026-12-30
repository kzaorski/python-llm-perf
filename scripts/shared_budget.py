#!/usr/bin/env python3
"""Ex. 14 — one provider account, two consumers: the API and the task queue worker at the same time.

    python scripts/shared_budget.py api-only --tasks 0      # interactive traffic alone
    python scripts/shared_budget.py worker-2x4              # + 150 background tasks enqueued after 5 s
    (variables: --rps 5 --duration 45 --slo 3 --profile overload)

The provider's budget is constant (the `overload` profile: 8 generations at once + a queue of 8). The report:
- the API: the share of ALL requests sent that got a 200 within the SLO (not "p99 of the successful ones"), the statuses;
- the tasks: finished / failed, the time from the first enqueue to the last finish, the max age of the oldest waiting one;
- the provider: responses by status (529 = both consumers together exceeded the budget).
Requires: the app on 8060, the worker and `python -m app.queue_metrics` (8063). Result: results/ex14-shared-<name>.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from collections import Counter

import httpx2

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.environ.get("APP_URL", "http://127.0.0.1:8060")
MOCK = os.environ.get("MOCK_URL", "http://127.0.0.1:8061")
METRICS = os.environ.get("WORKER_METRICS_URL", "http://127.0.0.1:8063/metrics")


def pct(xs: list[float], p: float) -> float | None:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p / 100))], 2) if xs else None


async def run(a) -> dict:
    limits = httpx2.Limits(max_connections=1000, max_keepalive_connections=1000)
    async with httpx2.AsyncClient(limits=limits, timeout=60) as c:
        await c.post(f"{MOCK}/admin/reset")
        (await c.post(f"{MOCK}/admin/profile/{a.profile}")).raise_for_status()
        t0 = time.perf_counter()
        ages, tasks = [0.0], {}

        async def request(i: int):
            t = time.perf_counter()
            try:
                status = (await c.post(f"{APP}/claims/{1 + i}/summary")).status_code
            except httpx2.HTTPError as e:
                status = type(e).__name__
            return status, time.perf_counter() - t

        async def background():
            if not a.tasks:
                return None
            await asyncio.sleep(5)
            start = time.perf_counter()
            for i in range(a.tasks):
                tasks[(await c.post(f"{APP}/claims/{5000 + i}/summary/async")).json()["task"]] = "pending_or_running"
            while (waiting := [t for t, s in tasks.items() if s == "pending_or_running"]) and time.perf_counter() - start < 300:
                for t in waiting:
                    tasks[t] = (await c.get(f"{APP}/jobs/{t}")).json()["state"]
                await asyncio.sleep(1)
            return round(time.perf_counter() - start, 1)

        async def age():
            while True:
                try:
                    for line in (await c.get(METRICS)).text.splitlines():
                        if line.startswith("queue_oldest_age_seconds "):
                            ages.append(float(line.split()[1]))
                except httpx2.HTTPError:
                    pass
                await asyncio.sleep(1)

        sampler = asyncio.create_task(age())
        bg = asyncio.create_task(background())
        api = []
        for i in range(int(a.rps * a.duration)):
            api.append(asyncio.create_task(request(i)))
            await asyncio.sleep(max(0.0, t0 + (i + 1) / a.rps - time.perf_counter()))
        res = await asyncio.gather(*api)
        finished_after = await bg
        sampler.cancel()
        provider = (await c.get(f"{MOCK}/admin/stats")).json()["a"]["responses"]
        await c.post(f"{MOCK}/admin/reset")
    times = [t for s, t in res if s == 200]
    return {"name": a.name, "rps": a.rps, "slo_s": a.slo,
            "api": {"sent": len(res), "within_slo_pct": round(100 * sum(1 for t in times if t <= a.slo) / len(res), 1),
                    "statuses": {str(k): v for k, v in Counter(s for s, _ in res).items()},
                    "p50_s": pct(times, 50), "p99_s": pct(times, 99)},
            "tasks": {**Counter(tasks.values()), "all_settled_after_s": finished_after, "oldest_age_max_s": round(max(ages), 1)},
            "provider_responses": provider}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--rps", type=float, default=5)
    ap.add_argument("--duration", type=float, default=45)
    ap.add_argument("--tasks", type=int, default=150)
    ap.add_argument("--slo", type=float, default=3.0)
    ap.add_argument("--profile", default="overload")
    r = asyncio.run(run(ap.parse_args()))
    os.makedirs(os.path.join(REPO, "results"), exist_ok=True)
    with open(os.path.join(REPO, "results", f"ex14-shared-{r['name']}.json"), "w") as f:
        json.dump(r, f, indent=1)
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
