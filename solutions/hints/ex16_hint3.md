# Ex. 16 — hint 3 (pseudocode)

```python
t_end = loop.time() + BUDGET_S
summary_task, category_task = create_task(call("summary", …)), create_task(call("classification", …))
try:
    async with timeout_at(t_end - REPLY_RESERVE_S):
        summary = await summary_task
    await asyncio.wait({category_task}, timeout=OPTIONAL_GRACE_S)
    category = category_task.result() if <done without an exception> else None   # and cancel when not ready
    async with timeout_at(t_end):
        reply = await call("reply", reply_prompt(claim, summary, category), request)
    return category, summary, reply
except TimeoutError:
    raise DeadlineExceeded("case", BUDGET_S) from None
finally:
    <cancel both tasks and wait for them>
```
`python check.py ex16`.
