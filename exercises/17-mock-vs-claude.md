# Exercise 17: Mock vs real Claude — calibrating the capacity model

> Time: ~30 min. No key is needed: the course contains a real sample of 24 calls. **Your own measurement on real Claude is
> optional** and requires an `ANTHROPIC_API_KEY`; 8 × 3 tasks on `claude-haiku-5-5` cost ≈ **$0.005**.

> Block V. Reading `14a-task-queues-cache-batching.md`; `00-theory.md` "LLM specifics: TTFT, tokens,
> minutes, limits, cost".

## Goal
The whole course stands on a mock: repeatable, with controlled limits and delays. Conclusions about capacity
(how many slots, what wait budget, what timeouts) are worth only as much as the mock's agreement with reality.
You measure the same set of tasks on the mock and on the real API, compare the distribution of TTFT, total time,
token rate and the limit headers — and check whether the numbers from ex. 3 and 6 need recalculating.

## Theory in a nutshell
- **Capacity model** — L = λ·W holds for **averages**: to count the slots you insert the mean service time. The
  spread (percentiles) serves something else: headroom for the slots, timeouts and the SLO. Pitfall: "λ × p99" is
  not the number of slots — it is an unexplained headroom.
- **Eight samples** — the p90 of eight measurements is almost the largest one, and "p99" does not exist. With a small
  sample look at every point, state n, and draw careful conclusions: the mean and the order of magnitude yes, the tail no.
- **The mock** gives a log-normal TTFT distribution and a constant token rate; the real API has its own tail, variation
  during the day and account limits. The **mechanisms** carry over 1:1 (queues, slots, timeouts, cancellation), the
  **numbers** have to be calibrated.
- **The `anthropic-ratelimit-*` headers** — the mock exposes the same names (ex. 8), so the limiter works the same way;
  the values depend on the account.
- The trap: a sequential comparison measures W, not behavior under load — you do not test that on the real API (cost,
  account limits, impact on other users).

## Steps
1. The mock (free, always possible):
   ```bash
   python scripts/compare_with_claude.py --mock-only
   ```
   8 sequential streaming calls for each of three tasks (classification max 16 tokens, summary 200, reply 700) →
   `results/ex17-comparison.json`; every task has the raw `samples`, the mean, p50 and p90.
2. **Hypothesis (write it down):** on real Claude — is the TTFT higher or lower? And the token rate? For which task will the
   mean total time differ the most from the mock?
3. A real measurement — the course contains one, so you do not need a key:
   `exercises/data/ex17_claude_sample.json` (`claude-haiku-5-5`, 2026-10-31, 24 calls, the same tasks). Look at the points first:
   ```bash
   python - <<'E'
   import json, statistics as st
   src = {"claude": json.load(open("exercises/data/ex17_claude_sample.json"))["tasks"],
          "mock": json.load(open("results/ex17-comparison.json"))["mock"]["tasks"]}
   for name, tasks in src.items():
       for task, t in tasks.items():
           total = sorted(s["total_s"] for s in t["samples"])
           print(f"{name:7s}{task:15s} n={len(total)} mean={st.fmean(total):.2f}  ", *[f"{x:.2f}" for x in total])
   E
   ```
   The Claude sample:

   | Task | TTFT median / max | total: mean | total: median / max | tok/s median |
   |---|---|---|---|---|
   | classification (4 tokens) | 0.72 / 0.87 s | 0.72 s | 0.72 / 0.87 s | — (too short) |
   | summary (200) | 0.52 / 1.16 s | **1.34 s** | 1.23 / 1.80 s | 301 |
   | reply (700) | 0.48 / 0.77 s | **3.62 s** | 3.62 / 4.03 s | 225 |

   For the summary the mean is 9% higher than the median: two slow calls out of eight. That is what a right-skewed
   distribution looks like — and why L = λ·W with the median gives too few slots.
4. **Calculation:** how many slots does the traffic of 20/s need for summaries, and how many for 700-token replies — with the
   mean from the mock and from Claude? Are the 32 slots from ex. 6 enough? What headroom do you add, and what do you
   base it on, since the sample is too small for a p99?
5. **Calibration without a key.** Make the mock similar to the sample, then measure it again:
   ```bash
   curl -s -X PATCH '127.0.0.1:8061/admin/config?provider=a' -H 'content-type: application/json' \
     -d '{"ttft_median_ms": 565, "ttft_sigma": 0.24, "tokens_per_s": 240}'
   python scripts/compare_with_claude.py --mock-only
   ```
   565 ms = the median TTFT of all 24 samples, 0.24 = the standard deviation of ln(TTFT), 240 tok/s — a compromise between
   301 and 225. Compare the means per task again. In my run:

   | mean total time | mock, default | mock, calibrated | Claude |
   |---|---|---|---|
   | classification | 0.55 s | 0.65 s | 0.72 s |
   | summary | 1.08 s | 1.20 s | 1.34 s |
   | reply | 2.75 s | **2.92 s** | **3.62 s** |

   Before you blame the rate, look at `tok_out` in the samples: Claude always wrote the full 700 tokens, the mock draws the
   length of every response (`max_tokens` is only the ceiling).

   Which task still does not fit, and why can one pair (TTFT, rate) not match all three? Which of your decisions from
   the course would this difference change — and which would it not?
6. **(Optional, cost ≈ $0.005)** Your own measurement, with a key only in the current shell, never in the repo:
   ```bash
   read -s ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
   python scripts/compare_with_claude.py
   unset ANTHROPIC_API_KEY
   ```
   The result gets a `claude` section (+ `cost_usd`; a later `--mock-only` run does not erase it). Compare it with the sample
   from the course: a different day, a different network, a different account. In my run the account had RPM 13,000,
   ITPM 10 M, OTPM 2 M — at the course's traffic a 429 is practically unreachable there; that is why you practice the
   limits on the mock.
7. `curl -s -X POST 127.0.0.1:8061/admin/reset` and `python check.py ex17` — it checks that the local measurement
   with raw samples exists; the paid part is not required.

## Definition of done
- [ ] You have `results/ex17-comparison.json` with raw samples and a table of the means: mock vs Claude.
- [ ] You have calculated the slots for summaries and replies from the **mean**, with a justified headroom.
- [ ] You can say which numbers from the course need recalculating for the real API and which mechanisms do not.
- [ ] `python check.py ex17` passes.

## Review questions
1. Why do you make the comparison sequentially, rather than with k6 at 20/s against the real API?
2. Claude's TTFT has a max of 1.16 s with a median of 0.52 s. What value will you set the read timeout of the short calls to (ex. 10), and why not 1.2 s?
3. The mock has 250 tok/s, Claude 225–301. How does this difference translate into the number of slots for a reply of 700 tokens?

Answers: `solutions/questions_answers.md`.

## ★ Bonus (optional)
Set the mock as in step 5 and repeat ex. 3 (the ramp). Has the knee of the curve moved as Little's law predicts?

---
Stuck? `solutions/hints/ex17_hint1.md` → `hint2` → `hint3`. There is no code to copy in this exercise.
