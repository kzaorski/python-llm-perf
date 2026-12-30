# Ex. 15 — hint 2 (API)

- Within a process: `_inflight: dict[str, asyncio.Task]`; the first request creates the task, everyone (the first one
  too) does `await asyncio.shield(task)` — cancelling one waiter does not cancel the shared work.
- The shared work must not depend on one client: `pipeline.execute(None, job)` instead of `request`.
- Across processes: `await r.set(k + ":lock", owner, nx=True, px=45_000)` — whoever did not get it polls `r.get(k)`
  every 50 ms. `owner` is a random value; delete the lock only when it still holds yours (a short Lua script: compare and
  delete in one step).
- Counter: `telemetry.record(telemetry.C_CACHE, 1, outcome="shared")`; the query
  `sum by (outcome) (app_cache_total)` (a counter since the process start — after a fresh restart `increase()` loses the first series).
- An error reaches every waiter by itself: `await` on a finished task raises its exception.
