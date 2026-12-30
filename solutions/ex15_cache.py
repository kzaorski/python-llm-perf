"""[SOLUTION ex. 15 — copy to app/cache.py] Answers to frequently asked customer questions (FAQ) with a Redis cache — endpoint GET /faq?q=…

Ex. 15 (F10): a cache without single-flight. When a key expires (or does not exist yet), each of N
concurrent identical questions sees a "miss" and calls the LLM ITSELF — N calls instead of one
(cache stampede). With a popular question that is a wave of traffic to the provider every TTL seconds.
✅ ex. 15: single-flight (a shared task in the process, across processes a SET NX lock in Redis with an owner).
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, Request

from . import config, pipeline, telemetry
from .llm import LLMJob

router = APIRouter()
r = aioredis.from_url(config.REDIS_URL, decode_responses=True)
TTL_S = int(os.environ.get("FAQ_TTL_S", "60"))


def cache_key(q: str) -> str:
    return "faq:" + hashlib.sha1(q.strip().lower().encode()).hexdigest()[:16]


async def compute(q: str, headers: dict) -> str:
    # request=None: a shared computation has no single owner, so the disconnect guard of ONE client (ex. 10)
    # must not cancel it. The deadline of the short class still applies.
    z = LLMJob(request_class="short", endpoint="faq", max_tokens=300,
               prompt=f"Answer the insurance customer's question: {q}", headers=headers)
    return (await pipeline.execute(None, z)).text


_inflight: dict[str, asyncio.Task] = {}
LOCK_S = 45            # a cross-process lock: longer than the wait budget (5 s) + the short-class deadline (30 s)
# Release the lock only if it is still OURS: after LOCK_S another process may already hold it.
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


async def _compute_once(k: str, q: str, headers: dict) -> tuple[str, str]:
    """One computation across processes: a lock in Redis; whoever did not get it polls the cache every 50 ms."""
    owner = uuid.uuid4().hex
    while True:
        if await r.set(k + ":lock", owner, nx=True, px=LOCK_S * 1000):
            try:
                v = await r.get(k)                  # someone may have finished between our miss and our lock
                if v is not None:
                    return v, "shared"
                v = await compute(q, headers)
                await r.set(k, v, ex=TTL_S)
                return v, "miss"
            finally:
                await r.eval(_RELEASE, 1, k + ":lock", owner)
        await asyncio.sleep(0.05)
        v = await r.get(k)
        if v is not None:
            return v, "shared"
        # neither a value nor (maybe) a lock: the owner failed or died → the next lap tries to take over


def _done(k: str, task: asyncio.Task) -> None:
    _inflight.pop(k, None)
    if not task.cancelled():
        task.exception()                            # mark as retrieved, even when every client has left


async def get_or_compute(k: str, q: str, request: Request) -> tuple[str, str]:
    """ex. 15 (F10) ✅ single-flight: one LLM call per key, the rest wait for its result.

    The computation is a separate TASK that belongs to nobody: every client, the first one too, only waits for it
    (`shield` — leaving does not cancel it). When everybody leaves, it runs to its deadline at most and fills the cache.
    Returns (answer, source) — source: hit | miss | shared (waited for someone else's call).
    """
    v = await r.get(k)
    if v is not None:
        telemetry.record(telemetry.C_CACHE, 1, outcome="hit")
        return v, "hit"
    task, first = _inflight.get(k), False
    if task is None:
        first = True
        task = _inflight[k] = asyncio.create_task(_compute_once(k, q, pipeline.mock_headers(request)))
        task.add_done_callback(lambda t: _done(k, t))
    v, source = await asyncio.shield(task)
    source = source if first else "shared"
    telemetry.record(telemetry.C_CACHE, 1, outcome=source)
    return v, source


@router.get("/faq")
async def faq(q: str, request: Request):
    v, source = await get_or_compute(cache_key(q), q, request)
    return {"question": q, "answer": v, "cache": source}
