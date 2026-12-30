"""[SOLUTION ex. 11 — copy to app/llm/fallback.py] A fallback provider with a circuit breaker.

Ex. 11 (F12) ✅ — the states of the circuit breaker for provider `a`:
- CLOSED: traffic goes to `a`; we count consecutive failures;
- OPEN: after FAILURE_THRESHOLD consecutive failures, for OPEN_DURATION_S we do not ask `a` at all — straight to `b`
  (the request does not pay `a`'s timeout, and `a` gets time to recover);
- HALF-OPEN: after the open time ONE probe request goes to `a`; success closes the breaker,
  failure opens it again, and a CANCELLED probe (deadline, client gone) says nothing about `a` — it only
  frees the place for the next probe. Without that one cancellation blocks the breaker in half-open forever.
Results of calls that started before the breaker opened no longer change its state (only the probe decides).
The breaker state: the `llm.cb.state` attribute on the `llm.call` span and in /diag (a counter of state changes).
"""
from __future__ import annotations

import os
import time

import anthropic
import httpx2
from opentelemetry import trace

from .. import config, state
from . import LLMJob, LLMResult, client

# A stream (the long calls, ex. 10) raises raw httpx2 exceptions, not the ones of the SDK: without TransportError a hung
# multi-minute call would neither count as an outage nor reach `b`.
OUTAGE_ERRORS = (anthropic.APIConnectionError, anthropic.InternalServerError, httpx2.TransportError)
FAILURE_THRESHOLD = int(os.environ.get("CB_THRESHOLD", "5"))
OPEN_DURATION_S = float(os.environ.get("CB_OPEN_S", "30"))


def _is_outage(e: Exception) -> bool:
    if isinstance(e, anthropic.OverloadedError):
        return False   # 529 overloaded = overload, not an outage — a fallback would move the storm to `b`
    if isinstance(e, httpx2.PoolTimeout):
        return False   # our own connection pool is too small (ex. 06) — `a` has nothing to do with it
    return isinstance(e, OUTAGE_ERRORS)


class CircuitBreaker:
    def __init__(self) -> None:
        self.state = "closed"
        self.failures = 0
        self.open_until = 0.0
        self.probe_in_flight = False

    def _set_state(self, new_state: str) -> None:
        if new_state != self.state:
            state.OUTCOMES[("cb", "a", f"{self.state}->{new_state}")] += 1
            self.state = new_state

    def should_try_a(self) -> bool:
        if self.state == "closed":
            return True
        if self.state == "open" and time.monotonic() >= self.open_until:
            self._set_state("half_open")
        if self.state == "half_open" and not self.probe_in_flight:
            self.probe_in_flight = True
            return True
        return False

    def release_probe(self) -> None:
        self.probe_in_flight = False

    def success(self, probe: bool) -> None:
        if not probe and self.state != "closed":
            return                      # a late result of a call from before the breaker opened
        self.failures = 0
        self._set_state("closed")

    def failure(self, probe: bool) -> None:
        if not probe and self.state != "closed":
            return
        self.failures += 1
        if probe or self.failures >= FAILURE_THRESHOLD:
            self.open_until = time.monotonic() + OPEN_DURATION_S
            self._set_state("open")


BREAKER = CircuitBreaker()


async def invoke(z: LLMJob) -> LLMResult:
    trace.get_current_span().set_attribute("llm.cb.state", BREAKER.state)
    if not config.LLM_FALLBACK:
        return await client.complete(z, "a")
    if BREAKER.should_try_a():
        probe = BREAKER.state == "half_open"
        try:
            w = await client.complete(z, "a")
            BREAKER.success(probe)
            return w
        except Exception as e:
            if not _is_outage(e):
                raise
            BREAKER.failure(probe)
        finally:
            if probe:                   # also on CancelledError, which `except Exception` does not catch
                BREAKER.release_probe()
    return await client.complete(z, "b")
