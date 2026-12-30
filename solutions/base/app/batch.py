"""Claim priority assessment in batches (batching) — endpoint POST /claims/{n}/priority.

We collect single priority requests into a batch and send ONE LLM call for many claims:
fewer requests to the provider (the RPM limit), shared overhead. The price is waiting for the batch to fill up.

Ex. 16b (F11): a 2 s window and a batch of up to 100 claims — with low traffic every request waits the full window
(+2 s of latency), and with high traffic one call carries 100 claims (input ~100× larger, a long
generation; with a token limit — a 429 for the whole batch at once).
TODO ex. 16b: pick the window and batch size for the traffic and the SLO (measure both ends).
"""
from __future__ import annotations

import asyncio
import os
import time

from fastapi import APIRouter

from . import data, pipeline, telemetry
from .llm import LLMJob

router = APIRouter()

WINDOW_S = float(os.environ.get("BATCH_WINDOW_S", "2.0"))         # F11
MAX_BATCH = int(os.environ.get("BATCH_MAX", "100"))            # F11
LEVELS = ("high", "medium", "low")


class Batch:
    def __init__(self, window_s: float, max_size: int):
        self.window_s = window_s
        self.max = max_size
        self._pending: list[tuple[int, asyncio.Future, float]] = []
        self._timer: asyncio.TimerHandle | None = None

    async def prioritize(self, n: int) -> dict:
        fut = asyncio.get_running_loop().create_future()
        self._pending.append((n, fut, time.perf_counter()))
        if len(self._pending) >= self.max:
            self._flush()
        elif self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(self.window_s, self._flush)
        return await fut

    def _flush(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        batch, self._pending = self._pending, []
        if batch:
            asyncio.ensure_future(self._run(batch))

    async def _run(self, batch: list) -> None:
        t_sent = time.perf_counter()
        telemetry.record(telemetry.H_BATCH, len(batch))
        descriptions = "\n\n".join(f"[{i + 1}] {data.describe_for_llm(data.claim(n))}" for i, (n, _, _) in enumerate(batch))
        z = LLMJob(request_class="short", endpoint="priority-batch", max_tokens=8 * len(batch) + 16,
                   prompt=f"Rate the priority (high/medium/low) of each claim:\n{descriptions}")
        try:
            w = await pipeline.execute(None, z)
        except Exception as e:  # noqa: BLE001 — the error of the whole batch goes to every waiting request
            for _, fut, _ in batch:
                if not fut.done():
                    fut.set_exception(e)
            return
        for n, fut, t_in in batch:
            if not fut.done():
                fut.set_result({"claim": data.claim(n)["id"],
                                "priority": LEVELS[int(data.claim(n)["estimated_amount_usd"]) % 3],   # the mock returns random words
                                "batch_size": len(batch),
                                "batch_wait_ms": round((t_sent - t_in) * 1000, 1)})


BATCH = Batch(WINDOW_S, MAX_BATCH)


@router.post("/claims/{n}/priority")
async def priority(n: int):
    return await BATCH.prioritize(n)
