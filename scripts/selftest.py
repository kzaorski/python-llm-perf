#!/usr/bin/env python3
"""selftest.py — tests of the course itself (no Docker, no network, ~3 s). For the course maintainer; smoke.sh runs it.

    python scripts/selftest.py             # incidents, probes, solutions
    python scripts/selftest.py --release   # additionally: solutions/base/ is identical to app/ (before a release)

1. An incident depends only on the course files: every flaw really rolls a module back, and app/ is not read.
2. The probes of check.py do not pass on a total failure ("few attempts" or "fast" because nothing works).
3. The solutions: a cancelled half-open probe does not block the circuit breaker; a long call waiting for tokens does not
   hold up a short one; the wait budget covers the limiter.
"""
from __future__ import annotations

import filecmp
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO, os.path.join(REPO, "scripts")]
import check  # noqa: E402
import overlay  # noqa: E402


def test_release() -> None:
    for root, _, files in os.walk(os.path.join(REPO, "app")):
        for f in files:
            if f.endswith(".py"):
                p = os.path.relpath(os.path.join(root, f), REPO)
                assert filecmp.cmp(os.path.join(REPO, p), os.path.join(overlay.BASE, p), shallow=False), f"{p} ≠ solutions/base/{p}"
    assert filecmp.cmp(os.path.join(REPO, "gunicorn.conf.py"), os.path.join(overlay.BASE, "gunicorn.conf.py"), shallow=False)


def test_flaws() -> None:
    healthy = overlay.plan(18, [])
    assert all(healthy.values()), f"modules without a solution: {[m for m, f in healthy.items() if not f]}"
    for flaw, (module, _) in overlay.FLAWS.items():
        assert overlay.plan(18, [flaw])[module] != healthy[module], f"{flaw} does not roll back {module}"


def test_probes_reject_total_failure() -> None:
    """The app answers everything instantly with an error: no probe of behavior may pass."""
    def failure(urls, **_):
        return [{"status": 503, "t": 0.01, "st": {}, "json": {"error": "x"}} for _ in urls]
    stats = {p: {"responses": {"200": 0, "529": 0}, "generating": 0} for p in "ab"}
    replaced = {"traffic": failure, "require_app": lambda *a, **k: None, "mock_reset": lambda: None,
                "mock": lambda path, *a, **k: stats, "mock_responses": lambda p="a": {}}
    calls = iter(range(10 ** 6))
    old = {k: getattr(check, k) for k in replaced}
    try:
        for k, v in replaced.items():
            setattr(check, k, v)
        # ex. 09: there were 529s, few attempts — and no client got a reply
        check.mock_responses = lambda p="a": {"529": 50 * next(calls)}
        for name in ("ex05", "ex06", "ex09", "ex16", "ex16b"):
            try:
                getattr(check, name)()
            except check.Fail:
                continue
            raise AssertionError(f"{name} passes although every request failed")
    finally:
        for k, v in old.items():
            setattr(check, k, v)


SOLUTION_TESTS = r'''
import asyncio, os
os.environ.update(CB_OPEN_S="0", OTEL_SDK_DISABLED="true")
from app import config
from app.errors import Rejected
from app.llm import LLMJob, fallback, limiter

async def breaker():
    config.LLM_FALLBACK = True
    hang = asyncio.Event()
    async def complete(z, provider):
        if provider == "a" and not hang.is_set():
            await asyncio.sleep(60)
        return provider
    fallback.client.complete = complete
    b = fallback.BREAKER
    for _ in range(fallback.FAILURE_THRESHOLD):
        b.failure(False)
    assert b.state == "open"
    z = LLMJob(request_class="short", endpoint="x", prompt="x", max_tokens=10)
    probe = asyncio.create_task(fallback.invoke(z))
    await asyncio.sleep(0.05)
    assert await fallback.invoke(z) == "b", "a second request during the probe should go to b"
    probe.cancel()
    await asyncio.gather(probe, return_exceptions=True)
    hang.set()
    assert await fallback.invoke(z) == "a" and b.state == "closed", "a cancelled probe blocked the breaker"

async def tokens():
    limiter._OUTPUT_TOKENS.sync(6000, 1000)
    async def take(cls, n, budget):
        async with limiter.slot(cls, n, budget) as wait:
            return wait
    long_call = asyncio.create_task(take("long", 4000, 1.0))
    await asyncio.sleep(0.1)
    assert await take("short", 200, 5.0) < 0.5, "a short call waits behind a long one in the limiter"
    try:
        await long_call
    except Rejected as e:
        assert e.reason == "limit_wait_timeout", e.reason
    else:
        raise AssertionError("the wait budget does not cover the limiter")

asyncio.run(breaker())
asyncio.run(tokens())
'''


def test_solutions() -> None:
    with tempfile.TemporaryDirectory() as d:
        target = os.path.join(d, "app18")
        overlay.build(18, [], target)
        r = subprocess.run([sys.executable, "-c", SOLUTION_TESTS], cwd=target, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-1500:]


def main() -> None:
    tests = [test_flaws, test_probes_reject_total_failure, test_solutions]
    if "--release" in sys.argv:
        tests.insert(0, test_release)
    for t in tests:
        t()
        print(f"  ok  {t.__name__}")


if __name__ == "__main__":
    main()
