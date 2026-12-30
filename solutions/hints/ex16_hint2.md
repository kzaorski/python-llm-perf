# Ex. 16 — hint 2 (API)

- `t_end = asyncio.get_running_loop().time() + BUDGET_S` and `async with asyncio.timeout_at(t_end - reserve):` — a point
  in time, not a duration, so the time already spent counts by itself.
- `asyncio.create_task(...)` starts a step right away; `await asyncio.wait({task}, timeout=0.5)` waits but neither cancels
  nor raises (unlike `wait_for`).
- `TaskGroup` does not fit here: the failure of the optional step would cancel the required one.
- `task.cancel()` only asks; `await asyncio.gather(..., return_exceptions=True)` waits until the slot is really released.
- Turn `TimeoutError` into `DeadlineExceeded("case", BUDGET_S)` — the application makes a 504 of it.
