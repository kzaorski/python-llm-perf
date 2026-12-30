# Ex. 18 — answer key: the incident "everything slowed down on Monday morning"

> Read only after you have written your own report.

`./incident.sh start final` builds the state after ex. 17 in `.run/incident-final/` and restores four flaws: one in the
configuration (`LLM_SLOTS=4` in `incident.env`) and three in the code. In addition `FAQ_TTL_S=30` — not a defect, it only makes
the cache expire often enough to be visible in a 4-minute test.

The numbers below are from my runs: the same traffic (240 s, open model) on the incident, on `reference`, and — for 60 s — on
the copy after one repair and after all of them. Yours will differ; the order of magnitude and the direction should not.

## The table from step 8

| | Contract | `final` | only the slots repaired | everything repaired | `reference` |
|---|---|---|---|---|---|
| summaries ≤ 3 s | ≥ 95% | **1.2%** (22/1849) | 100% | 100% (474/474) | 100% (1895) |
| FAQ ≤ 3 s | ≥ 95% | **70.3%** (809/1151) | 100% | 100% (294/294) | 100% (1184) |
| stream complete ≤ 8 s | ≥ 95% | **6.5%** (15/230) | 100% | 100% (59/59) | 100% (234) |
| stream: text visible to the customer, p50 | ≤ 2 s | — | **2.24 s** (100% of the total time) | 0.47 s (19%) | ≈ 0.46 s |
| cost per 1000 results within the contract | — | $0.144 | $0.085 | $0.074 | $0.073 |
| drain after the end of the inflow | short | **126 s** | **127 s** | 32 s | 31 s |

Look at the column "only the slots repaired": after **one** repair all three k6 contracts are at 100%, and two defects are still there. One is visible
only at the customer's (the text appears all at once), the other only after the traffic has ended.

The bill: the incident cost *less* in total ($0.12 vs $0.24) because it did less. Per usable result it was twice as expensive —
that is why the denominator matters.

## Defects — symptom → evidence → cause → repair

### 1. Too few LLM slots (`LLM_SLOTS=4`) — ex. 6
- **Symptom:** every short endpoint suffers: 1333 × 503 next to 1667 × 200, and the 200s come after ~5 s.
- **Evidence:** `max by (request_class) (llm_inflight)` → short **4**, a flat line for the whole run (reference: up to 14, moving
  with the traffic); slot wait p50 **3.97 s** (reference ≈ 0); `rejected` in all three short endpoints. In a trace: a long
  `llm.queue_wait` next to a normal `llm.call`.
- **What else could give it:** a slow provider (then `llm.call` would be long — it is not), a 429/529 (only 200s from the
  provider), a queue limit that is too small (then the wait would be short; here it uses the whole 5 s budget).
- **Cause:** L = λ·W: 8/s of summaries alone at ~1 s need ~8 slots, plus the stream and FAQ. The 503s are the **correct**
  reaction of a bounded queue to a lack of capacity (ex. 12). Raising the queue limit would only turn them into slower failures.
- **Repair:** delete `LLM_SLOTS=4` from `incident.env` (the default is 32).

### 2. The stream is buffered (F9) — ex. 13
- **Symptom:** the reply appears all at once. `http_req_waiting` in k6 is low, because the headers go out immediately.
- **Evidence:** first chunk sent by the application (`app_stream_first_chunk_seconds`) p50 **7.8 s**, while the provider's first
  token (`llm_ttft_seconds{request_class="short"}`) comes after **0.47 s** (reference: 0.46 vs 0.46 s). Part of the 7.8 s is the slot
  wait (defect 1), so subtract it: ~4 s of wait + 0.5 s ≪ 7.8 s. After the repair of the slots the gap is clean: the
  first chunk at the customer's = 100% of the total time.
- **What else could give it:** a slow model start (no: TTFT 0.47 s), a proxy that buffers (then the application would report an early
  first chunk).
- **Pitfall:** without the filter `request_class="short"` the TTFT is mixed with the analyses, whose first token takes ~2 s.
- **Cause:** the generator collects the chunks and sends them at the end. **Repair:** `yield` every chunk at once + check for a
  disconnect.

### 3. FAQ cache without single-flight (F10) — ex. 15
- **Symptom:** FAQ is slow in waves every ~30 s.
- **Evidence:** `sum by (outcome) (increase(app_cache_total[5m]))` → `miss` **≈ 283** with 5 questions and a 30 s TTL (≈ 5 × 240/30
  = 40 expected), no `shared` at all. Reference: 36 misses, 35 shared, 1107 hits.
- **What else could give it:** a TTL that is too short (then there would be ~40 misses, not 283), questions that differ (there are five).
- **Cause:** everybody who sees a miss calls the LLM. **Repair:** single-flight — a shared task in the process, a lock in Redis
  between processes.

### 4. No cancellation after the client leaves (F16) — ex. 10
- **Symptom:** the traffic has ended and the system keeps working for two minutes.
- **Evidence without the provider's side:** `llm_inflight{request_class="long"}` climbs to **12** (reference 3) and is still 12 at
  the end of the inflow, although every client of an analysis leaves after 30 s: 6/min × 0.5 min = at most ~3 should be in flight.
  In `/diag` no analysis ends as `cancelled` — they are all `ok`, delivered to nobody. The drain: **126 s**.
- **The answer key (row 5):** `mock_llm_cancelled_total` = 0 (reference 24), `mock_llm_generating` falls to zero only at the end of the drain.
- **What else could give it:** analyses that are simply long and wanted (then the clients would still be connected; k6 says 25 × gave up).
- **Cause:** the call does not learn that the client has left. **Repair:** watch the disconnect and cancel the call; a deadline per class.

## Interactions
- **1 amplifies 3:** with 4 slots a miss lasts ~5 s instead of ~0.6 s, so the window in which other customers also see a miss is ~8×
  wider; and every superfluous FAQ call takes one of the 4 slots. The loop closes: the stampede makes the slot wait worse.
- **1 hides 2:** while everything is slow, a stream that starts after 8 s looks like "the same problem".
- **4 does not amplify 1**, because the pools are separate (ex. 12). With one shared pool 12 dead analyses would take all 4 slots.
  A bulkhead does not repair a defect; it stops it from spreading.

## Two repairs before 10:00
The slots first, without a discussion: one line of configuration, all three contracts, every customer. The second one is a judgement,
and both answers can be defended:
- **the stream** — customers feel it now, on every reply (~7% of the traffic);
- **the cancellation** — nobody feels it now, but you pay for it, and the long pool (16) was already 12/16 full after 4 minutes at
  6/min; with a bit more traffic analyses start getting 503s.

The FAQ comes last. With 32 slots a miss lasts ~0.6 s again, and at 5 questions/s the stampede almost disappears by itself: in 60 s
550 short calls without single-flight and 543 with it. The flaw is still in the code — it will come back with more traffic on one question or
with a slower provider (ex. 15: 50 at once → 50 calls) — but it is not what you fix at 9:50.

## What you should have ruled out (and with what)
- **Retry storm:** attempts ≈ calls (`llm_http_attempts_total`), and the provider answers only with 200.
- **Provider limits:** no 429/529 in `llm_http_responses_total`.
- **A blocked event loop:** `app_event_loop_lag_seconds` p99 = 5 ms.
- **An unbounded queue:** at most 63 waiting (the limit is 64), the oldest 5.0 s (the budget is 5 s).
- **The network of the generator:** `generator_errors` 131 of ~3 360 here, 50 on the reference — the application has not seen
  these requests; they are excluded from the contract rates. The 25 analyses with `status 0` are the clients that gave up.

## The decision (an example)
> Deploy the repaired version. The deciding number: `contract_summary` 1.2% → 100% on the same traffic at half the cost per usable
> result. Roll back if within the first 15 minutes `llm_queue_wait_seconds` p95 for the short class goes above 1 s, or
> `llm_inflight{request_class="short"}` stays flat at any value.

"Roll back to the version from Friday" is an equally good answer if you have it and it takes less time than the repair — then
the repair goes out later, calmly. A weak answer is one without a number.

## Transfer: `final-b`
**The provider is healthy; switching to the backup would change nothing.** The timeouts come from our own process.

- **Symptom:** contracts: FAQ 73%, summaries 1%, stream 28%; statuses 549 × 200, 170 × 503, 60 × 504; the breaker has opened twice.
  It really looks like an outage: `outcome="provider_timeout"`, the traffic switches to `b`.
- **What does not fit:** `b` is "slow" in the same way as `a`; a single request on an idle system takes ~1 s; `llm_inflight` short = **32**, yet
  only ~5–6 calls/s end. By Little that agrees with 32 in flight at p50 ≈ 6 s — but a real call takes ~1 s, and 32 busy slots would then
  give ~30/s. So most of what is "in flight" is waiting for something.
- **Evidence:** open a trace `{span.app.outcome="provider_timeout"}`. The HTTP span `POST` lasts exactly **5.00 s** and carries the exception
  `httpx2.PoolTimeout` — not a read timeout. The request never left our process.
  The answer key: the provider returned only 200s and has never seen ~110 of the ~460 attempts.
- **Cause:** `LLM_CONNECTIONS=4`: the connection pool is smaller than the number of slots. The wait has moved from the visible queue (the
  semaphore) to an invisible one (the pool), where it is counted as "call time". The breaker counts it as an outage of `a` and moves the
  traffic to `b`, whose pool is equally small. Switching to the backup provider would have changed nothing.
- **Repair:** remove `LLM_CONNECTIONS=4` from `.run/incident-final-b/incident.env`; the rule from ex. 6: connections ≥ slots.
- **How it differs from defect 1 of the final:** there `llm.queue_wait` was long and `llm.call` normal; here `llm.call` is long and
  the time inside it is not the provider's. The same symptom, a different place in the trace.

## Self-assessment rubric
| Level | Criterion |
|---|---|
| ⭐ | ≥ 2 defects with the correct cause, but without numbers or with a generic signal ("p99 is high"). |
| ⭐⭐ | All 4 defects, each with a specific signal and a number, **before** running the probes. |
| ⭐⭐⭐ | As above + two exclusions with a number + the interaction 1 → 3 explained + the repaired copy meets the contract on the same traffic. |
| ⭐⭐⭐⭐ | As above + a decision with a number and a rollback signal + `final-b` proven from a trace, without switching the provider. |

Found 3 of 4 and learned about the fourth from the probes? That is ⭐⭐ minus one, and a valuable lesson: write down which signal you
did not look at. Most often it is defect 4 — nobody complains about it.
