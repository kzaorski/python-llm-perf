# Exercise 16: Several calls, one deadline — a reply made of three LLM steps

> Time: ~60 min (two runs of 60 s + draining, one code change)

> Block V. Reading `12a-backpressure-and-streaming.md` "The deadline and its propagation"; `08a` "timeouts".

## Goal
Until now one customer request was one LLM call. The endpoint `POST /claims/{n}/case` makes three: it classifies the
claim, summarizes it and writes a reply from both results. The contract with the customer: **a correct reply within
8 s**. Each step has a sensible timeout of its own — and yet the whole has none. You measure what one slow step does to
the whole request and to the bill, and you introduce a shared budget, parallel steps and a partial result.

## Theory in a nutshell
- **Critical path** — the time of a request with several steps is the longest chain of steps that wait for each other,
  not the sum of all the steps. Independent steps can run at the same time. Pitfall: parallel steps take 2 slots at
  once, so L per customer grows — recalculate the pool (ex. 6).
- **Fan-out amplifies the tail** — when a request needs three calls and each is slow in 1% of cases, the request is
  slow in 1 − 0.99³ ≈ 3% of cases. With ten calls: ~10%.
- **Deadline propagation** — one point in time for the whole request; every step gets what is left, not its own full
  timeout. Three steps × 30 s of deadline = up to 90 s, although every step is "within the limit".
- **Required vs optional step** — without the summary there is no reply; without the category the reply is merely less
  well tuned. An optional step gets a short grace and is then cancelled: a **partial result** in time beats a complete
  one after the deadline. Pitfall: a partial result has to be visible (`partial: true`, a metric), otherwise nobody
  notices that quality has dropped.
- **Do not start what you will not finish** — when less time is left than the reply takes, starting it is a pure cost.
- **Cost per result within the contract** — the whole bill (failed, late and abandoned generations included) divided
  by the results the customer could use. Cost per call says nothing here: a late reply costs as much as a good one.

## Steps
1. State after ex. 15, application on 8060. Look at `app/case.py` → `handle()`. Draw the steps as a graph: which one
   really needs the result of which?
2. **Hypothesis:** the steps take ~0.5 s, ~1.3 s and ~1.7 s. How long will a complete reply take? How long will it
   take when the classification stays silent for 20 s — and what will the customer get?
   ```bash
   curl -s -w '  [%{http_code} %{time_total} s]\n' -X POST 127.0.0.1:8060/claims/7/case | tail -c 120
   curl -s -w '  [%{http_code} %{time_total} s]\n' -X POST '127.0.0.1:8060/claims/7/case?slow=classification&slow_s=20' | tail -c 120
   ```
   `?slow=<step>` is a test control: it slows down one chosen step at the mock.
3. **Hypothesis:** open traffic of 3/s for 60 s, every tenth request has a slow classification. What share of the
   customers gets a reply within 8 s? What does one such reply cost compared with a run without slow steps?
   ```bash
   python scripts/measure.py ex16-before --brief --inflow-s 60 -- run -q -o experimental-prometheus-rw /scripts/case.js
   ```
   `contract_case` = the share of requests with a correct reply within 8 s. `cost_usd` counts every generated token,
   also of the abandoned generations, at the prices from ex. 17.
4. In Tempo open a trace of a slow request (`{name="POST /claims/{n}/case" && duration > 8s}`). Which `llm.call` spans
   lie one after another although they do not have to?
5. **The change (F19).** In `handle()` (`TODO ex. 16`):
   - one end time for the whole: `loop.time() + BUDGET_S`, checked with `asyncio.timeout_at(...)`;
   - the classification and the summary as two tasks at the same time;
   - the summary is required: when it does not arrive before `end − reserve for the reply`, raise `DeadlineExceeded`
     (504) and do **not** start the reply;
   - the category is optional: once the summary is ready, wait for it 0.5 s longer at most, then cancel it and go on
     with `None`;
   - in `finally` cancel and await both tasks — no step may outlive the request.
   Where does the reserve come from? From the p99 of the reply, not from its mean.
6. Restart, repeat steps 2 and 3 with the name `ex16-after`. In my run (180 requests, 18 of them with a slow step):

   | | before | after |
   |---|---|---|
   | a correct reply within 8 s (`contract_case`) | **90%** | **100%** |
   | no reply at all | 10% (a 504 after 30 s) | 0% |
   | partial replies (without the category) | 0% | 10% |
   | time p50 / p99 | 3.04 / 30.0 s | **2.43 / 3.33 s** |
   | drain after the end of the inflow | 32 s | 4 s |
   | bill (tokens) | $0.0430 | $0.0463 |
   | cost per 1000 results within the contract | $0.265 | $0.260 |

   Read the last two rows together: the total bill went **up** (18 more customers got a full reply), and the cost of a
   usable result went slightly down. The difference is small, because here the slow step stays silent — an abandoned
   generation that produced no tokens costs a slot, not money. (2 requests after the change = `generator_errors`, the
   Docker network; they are outside the contract rate.)

7. **The decision.** A colleague proposes: "let's drop the category completely, it would be simpler and cheaper".
   Which number from your table supports that, which one speaks against it, and what do you have to measure that this
   table does not contain? Write down two sentences: what you deploy, and what would make you roll it back.
8. `python check.py ex16`

## Definition of done
- [ ] With a slow optional step the customer gets a partial reply within 8 s, with a slow required one a 504 within 8 s.
- [ ] After a 504 nothing is left generating at the provider, and the reply was not started.
- [ ] You have a table before/after: share within the contract, partial replies, cost per 1000 results within the contract.
- [ ] `python check.py ex16` passes.

## Review questions
1. The steps run in parallel now. How does the number of slots needed for the same 3 requests/s change, and why less
   than you might fear?
2. Every step has a 30 s deadline (ex. 10) and the limiter a 5 s wait budget (ex. 12). Why is that not enough for the 8 s
   contract?
3. The share of partial replies rises from 10% to 60%, and `contract_case` still shows 99%. Is the system healthy? What
   do you set an alert on?

Answers: `solutions/questions_answers.md`.

## ★ Bonus (optional)
Exercise `16b-batching.md` (a batch window and size, ~35 min). Or: hedging — when the summary has not arrived after its
p95, send a second copy and take the first result. Measure what it does to `contract_case` with
`-e SLOW_STEP=summary` and to the cost per 1000 results within the contract.

---
Stuck? `solutions/hints/ex16_hint1.md` → `hint2` → `hint3`. The ready-made solution:
`solutions/ex16_case.py` → `app/case.py`.
