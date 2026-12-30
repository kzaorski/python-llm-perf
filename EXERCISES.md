# Index of exercises and readings — python-llm-perf

The order is progressive — every exercise builds on the previous one (you can also assemble the application's
state "after ex. NN" with the script `scripts/overlay.py --after NN`). The theory readings (no tasks) come
before the blocks they cover. After each block there is a mini-incident: one flaw, diagnosed without reading
the code (`./incident.sh`).

## Skills map

After completing the course you can:
- read the trace of an LLM request: slot wait vs service vs TTFT; RED in Grafana (ex. 01)
- recognize the generator's closed model and coordinated omission; choose a k6 executor (ex. 02)
- derive capacity from Little's law and find the knee of the utilization → waiting curve (ex. 03)
- detect event loop blocking from the system's side: throughput, queue, p99 in open-model traffic (ex. 04)
- detect exhaustion of the anyio thread pool (40) — waiting without CPU (ex. 05)
- detect too few slots / too small a connection pool — slot wait, PoolTimeout (ex. 06)
- choose gunicorn's process model (sync vs UvicornWorker) and the number of processes (ex. 07)
- read the provider's limits (429, `anthropic-ratelimit-*`) and limit the rate on your side (ex. 08)
- recognize a retry storm (SDK × application, no jitter) and measure the amplification (ex. 09)
- set a timeout budget for second-long and multi-minute calls: read ≠ deadline, cancellation on disconnect,
  ping vs inactivity, k6/gunicorn timeouts (ex. 10)
- build a fallback with a circuit breaker (states, half-open) (ex. 11)
- introduce backpressure and load shedding; separate the pools of short and multi-minute calls (ex. 12)
- measure end-to-end TTFT and detect stream buffering that k6 does not see (ex. 13)
- observe a task queue (lag, age of the oldest) and tune the worker's concurrency (ex. 14)
- detect a cache stampede and fix it with single-flight (ex. 15)
- divide one provider account between the API and background tasks; say what happens to the task of a dead worker (ex. 14)
- keep one deadline over several LLM calls: parallel steps, a partial result, the cost per result within the contract (ex. 16)
- (optional) choose the batch window and size by measuring both ends (ex. 16b)
- calibrate the capacity model against real Claude: means for the slots, the spread for the headroom (ex. 17, no key needed)
- diagnose an incident with several flaws from telemetry, repair it, prove it on the same traffic, decide: deploy or roll
  back (ex. 18)

## Exercises

| # | File | Time | What you do |
|---|---|---|---|
| — | `exercises/00-theory.md` | ~35 min | **Reading before ex. 1:** the sections from "Latency, throughput, concurrency" to "Open vs closed model" (the rest: see below the table) |
| — | `exercises/01a-queueing-theory-in-practice.md` | ~30 min | **Reading:** queueing theory in practice (before Block I) |
| 1 | `exercises/01-first-trace.md` | ~45 min | Start the stack, the first trace; the `llm.queue_wait` span, waiting in metrics |
| 2 | `exercises/02-open-vs-closed-model.md` | ~45 min | k6: open vs closed model, coordinated omission (F14) |
| 3 | `exercises/03-littles-law-capacity.md` | ~45 min + ~20 | Ramp, Little's law, the knee of the curve; **mini-incident I** |
| — | `exercises/04a-asyncio-loop-and-pools.md` | ~30 min | **Reading:** asyncio, the event loop and pools (before Block II) |
| 4 | `exercises/04-sync-client-in-async.md` | ~45 min | A synchronous client in `async def` — the system-level effect (F1) |
| 5 | `exercises/05-anyio-thread-pool.md` | ~30 min | The anyio thread pool of 40 (F2) |
| 6 | `exercises/06-slot-and-connection-pools.md` | ~45 min | Too few slots / connection pool, PoolTimeout (F3) |
| 7 | `exercises/07-gunicorn-process-model.md` | ~45 min + ~20 | gunicorn sync vs UvicornWorker (F13); **mini-incident II** |
| — | `exercises/08a-limits-retries-timeouts.md` | ~30 min | **Reading:** limits, retries, timeouts, fallback (before Block III) |
| 8 | `exercises/08-provider-limits.md` | ~45 min | 429, limit headers, rate limiter (F4) |
| 9 | `exercises/09-retry-storm.md` | ~50 min | Retry storm, jitter, budget; a decision under two contracts (F5) |
| 10 | `exercises/10-timeouts-and-deadlines.md` | ~80 min | Timeouts, deadline, cancellation — multi-minute tests (F6, F16, F17) |
| 11 | `exercises/11-fallback-circuit-breaker.md` | ~45 min + ~20 | Fallback with a circuit breaker (F12); **mini-incident III** |
| — | `exercises/12a-backpressure-and-streaming.md` | ~30 min | **Reading:** backpressure, load shedding, streaming (before Block IV) |
| 12 | `exercises/12-backpressure-load-shedding.md` | ~100 min | Mixed traffic of seconds and minutes, 3-min inflow + drain; no side doors (F7, F8, F18, F20) |
| 13 | `exercises/13-streaming-ttft.md` | ~40 min + ~20 | Client-side TTFT, stream buffering (F9); **mini-incident IV** |
| — | `exercises/14a-task-queues-cache-batching.md` | ~25 min | **Reading:** task queues, cache, batching (before Block V) |
| 14 | `exercises/14-task-queue-worker.md` | ~90 min | taskiq: queue metrics, worker concurrency (F15); one budget for the API and the worker; a killed worker |
| 15 | `exercises/15-cache-stampede.md` | ~40 min | Cache stampede, single-flight that survives a client leaving (F10) |
| 16 | `exercises/16-several-calls-one-deadline.md` | ~60 min | Three LLM calls, one 8 s budget, a partial result, cost per usable result (F19) |
| 16b | `exercises/16b-batching.md` | (~35 min) | **Optional:** batch window and size (F11) |
| 17 | `exercises/17-mock-vs-claude.md` | ~30 min | Mock vs a real sample of Claude, calibration (your own paid run is optional, ≈ $0.005) |
| 18 | `exercises/18-final-incident.md` | ~2 h 15 | **Final:** an incident with several flaws: a report from telemetry, repair, proof, decision, a transfer task |

**The rest of `00-theory.md`** — read each section when the course reaches it: "RED and USE", "How to read traces, metrics and
profiles" before ex. 3; "LLM specifics" before Block III; "Multi-minute calls" before ex. 10; "Diagnosis method" before the
first mini-incident. The block readings `NNa` begin with what you need for the exercises; the "Common mistake" paragraphs
are good for a second pass, after the block.

In total: the exercises with mini-incidents ~18 h, the readings ~3.5 h spread over the course (estimates; without ex. 16b).
Short on time? The core is ex. 1–4, 6, 8–10, 12, 14, 16, 18 (~13.5 h); for the rest take the state from `scripts/overlay.py`. The longest exercises (10, 12, 18) contain real multi-minute tests — do not shorten them with the
second-long profile, which is only for a quick preview.

Concepts in a nutshell: `glossary.md`. Solutions and hints: the `solutions/` directory (`solutions/README.md`).
"Done" verification: `python check.py exNN` (or `python check.py --all`).
