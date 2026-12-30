"""[SOLUTION ex. 16 — copy to app/case.py] A complete case reply: several LLM calls for ONE customer request — endpoint POST /claims/{n}/case.

Three steps: `classification` (optional: only sets the tone of the letter), `summary` (required) and `reply`, which
uses the results of both. The contract with the customer: a correct reply within CASE_BUDGET_S (8 s).

Ex. 16 ✅ (F19): one budget from the entry to the reply, handed down to the steps; the independent steps in parallel;
the optional step gets a short grace and is then cancelled (a partial result); without time for the reply we do not start it.

Test control (only with the mock): ?slow=<step>&slow_s=20 — 20 s of silence before the first token of that one step.
"""
from __future__ import annotations

import asyncio
import os
import time

from fastapi import APIRouter, Request

from . import config, data, pipeline
from .errors import DeadlineExceeded
from .llm import LLMJob, LLMResult

router = APIRouter()

BUDGET_S = float(os.environ.get("CASE_BUDGET_S", "8"))      # the contract: a complete reply within this time
# The time we keep for the reply: its p99 on the mock is ~2.2 s. When less is left, generating it is a cost without a result.
REPLY_RESERVE_S = float(os.environ.get("CASE_REPLY_RESERVE_S", "3"))
# How long the ready summary waits for the optional category (its p99 is ~1 s, and it started at the same time).
OPTIONAL_GRACE_S = float(os.environ.get("CASE_OPTIONAL_GRACE_S", "0.5"))
MAX_TOKENS = {"classification": 16, "summary": 200, "reply": 300}


# ---------------------------------------------------------------- infrastructure (do not change)
async def call(step: str, prompt: str, request: Request) -> LLMResult:
    """One step through the whole LLM path (slot → limiter → deadline → retries → fallback)."""
    headers = pipeline.mock_headers(request)
    if config.MOCK_HEADERS and request.query_params.get("slow") == step:
        headers["x-mock-ttft-ms"] = str(int(float(request.query_params.get("slow_s", "20")) * 1000))
    return await pipeline.execute(request, LLMJob(request_class="short", endpoint=f"case-{step}", prompt=prompt,
                                                  max_tokens=MAX_TOKENS[step], headers=headers))


def reply_prompt(claim: str, summary: LLMResult, category: LLMResult | None) -> str:
    tone = f"Category: {category.text}\n" if category else ""
    return f"Write a reply to the customer.\n{tone}Summary: {summary.text}\n{claim}"


@router.post("/claims/{n}/case")
async def case(n: int, request: Request):
    t0 = time.perf_counter()
    outcome = "ok"
    try:
        category, summary, reply = await handle(data.describe_for_llm(data.claim(n)), request)
    except BaseException as e:
        outcome = pipeline.classify_exception(e)
        raise
    finally:
        # endpoint="case" = the outcome for the customer; the steps are counted separately as case-<step>
        pipeline.record_outcome(request, "case", "short", outcome, t0, {})
    return {"claim": data.claim(n)["id"], "reply": reply.text, "summary": summary.text,
            "category": category.text if category else None, "partial": category is None}


# ---------------------------------------------------------------- the topic of ex. 16
async def handle(claim: str, request: Request) -> tuple[LLMResult | None, LLMResult, LLMResult]:
    """Returns (category or None, summary, reply)."""
    t_end = asyncio.get_running_loop().time() + BUDGET_S        # one point in time for all the steps
    summary_task = asyncio.create_task(call("summary", f"Summarize the claim in 3 sentences.\n{claim}", request))
    category_task = asyncio.create_task(call("classification", f"Classify the claim:\n{claim}", request))
    try:
        async with asyncio.timeout_at(t_end - REPLY_RESERVE_S):
            summary = await summary_task                        # required: without it there is no reply
        await asyncio.wait({category_task}, timeout=OPTIONAL_GRACE_S)
        ready = category_task.done() and category_task.exception() is None
        category = category_task.result() if ready else None    # too slow or failed → a partial result
        if not ready:
            category_task.cancel()                              # right away: the slot and the generation are needed elsewhere
        async with asyncio.timeout_at(t_end):
            reply = await call("reply", reply_prompt(claim, summary, category), request)
        return category, summary, reply
    except TimeoutError:
        raise DeadlineExceeded("case", BUDGET_S) from None
    finally:                                                    # no step may outlive the request
        for t in (summary_task, category_task):
            t.cancel()
        await asyncio.gather(summary_task, category_task, return_exceptions=True)
