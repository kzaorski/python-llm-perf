# Ex. 15 — hint 3 (pseudocode)

```python
async def _compute_once(k, q, headers):              # runs as a task
    while True:
        if await r.set(k + ":lock", owner, nx=True, px=LOCK_S * 1000):
            try:
                if v := await r.get(k): return v     # somebody finished between our miss and our lock
                v = await compute(q, headers); await r.set(k, v, ex=TTL_S); return v
            finally: <delete the lock if the value is still owner>
        await asyncio.sleep(0.05)
        if v := await r.get(k): return v             # no value and no lock → the next lap takes over

async def get_or_compute(k, q, request):
    if v := await r.get(k): return v, "hit"
    task = _inflight.get(k)
    if task is None:
        task = _inflight[k] = asyncio.create_task(_compute_once(k, q, …))
        task.add_done_callback(lambda t: _inflight.pop(k, None))
    return await asyncio.shield(task), ...
```
`LOCK_S` > the wait budget + the deadline of the short calls (5 + 30 s). `python check.py ex15` (50 questions → 1 call;
the first client leaves → the others get their answer).
