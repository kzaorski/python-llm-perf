"""A complete case reply: several LLM calls for ONE customer request — endpoint POST /claims/{n}/case.

Three steps: `classification` (optional: only sets the tone of the letter), `summary` (required) and `reply`, which
uses the results of both. The contract with the customer: a correct reply within CASE_BUDGET_S (8 s).

Ex. 16 — TODO (F19): the steps run one after another, although the first two do not depend on each other; each has its
own 30 s deadline (ex. 10), so nobody guards the total; and a slow OPTIONAL step takes the whole reply down with it.
TODO ex. 16: one shared time budget, independent steps in parallel, a partial result without the optional step,
no reply started when there is no time left to deliver it.

Test control (only with the mock): ?slow=<step>&slow_s=20 — 20 s of silence before the first token of that one step.
"""
from __future__ import annotations

import os
import time

from fastapi import APIRouter, Request

from . import config, data, pipeline
from .llm import LLMJob, LLMResult

router = APIRouter()

BUDGET_S = float(os.environ.get("CASE_BUDGET_S", "8"))      # the contract: a complete reply within this time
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
    # F19: sequentially, with no shared budget and no plan for a slow optional step
    category = await call("classification", f"Classify the claim:\n{claim}", request)
    summary = await call("summary", f"Summarize the claim in 3 sentences.\n{claim}", request)
    reply = await call("reply", reply_prompt(claim, summary, category), request)
    return category, summary, reply
