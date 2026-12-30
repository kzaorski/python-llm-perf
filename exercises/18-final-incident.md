# Exercise 18: Final — the incident "everything slowed down on Monday morning"

> Time: ~2 h 15 min: traffic 4 min + a drain of up to ~2.5 min (2–3 runs), diagnosis and report ~60 min, repair and proof
> ~30 min, the transfer task ~20 min. You can split it after step 5.

> Block V — closing the course. Before you start, review `00-theory.md` "RED and USE for this application" and your notes from the
> mini-incidents.

## Goal
After a deployment of "minor configuration tweaks and code cleanup", the claims assistant misbehaves on several
fronts at once. You are on call. You diagnose the incident **without reading the code**, from the application's own
telemetry, you repair it, you prove it with the same traffic, and you decide: deploy the repair or roll back. The incident
contains several independent defects; how many — you do not know, just as in real life.

The contract with the customers (all shares are of the requests **sent**):

| Endpoint | Contract | k6 metric |
|---|---|---|
| summaries, 8/s | ≥ 95% with a 200 within 3 s | `contract_summary` |
| FAQ, 5/s | ≥ 95% with a 200 within 3 s | `contract_faq` |
| streamed replies, 1/s | ≥ 95% complete within 8 s, and the customer **sees text within 2 s** | `contract_stream` + a client-side measurement |
| analyses, 6/min | the client leaves after 30 s; after it leaves, no work may remain | — |

## Theory in a nutshell
- **Several flaws at once** — symptoms overlap: one flaw can widen the effects of another, and a shared symptom (slow
  responses, 503) has many possible causes. Look for a signal **specific** to the mechanism, not a generic "p99 is high".
- **Method** — RED per endpoint (who suffers and how) → USE of the resources (what is full, what is idle although it should
  not be) → traces of specific requests (where the time goes) → a hypothesis → one targeted test that could **disprove** it.
- **Report before probes** — a ready-made probe names the cause for you, and in production there is no such probe. So first
  write the report from the telemetry; the probes and the mock's statistics come afterwards, as an answer key.
- **After the traffic** — what happens when the inflow has ended is a separate source of evidence (ex. 10, 12).
- Measurement pitfall: `generator_errors` in k6 = the Docker Desktop network (`dial: i/o timeout`), not the application;
  they are excluded from the contract rates. The analyses in this traffic deliberately give up after 30 s.

## Steps
1. Stop your own app (Ctrl+C) and the queue worker, if it is running. Start the incident:
   ```bash
   ./incident.sh start final
   curl -s 127.0.0.1:8060/health
   ```
2. **Initial hypothesis:** from the description ("minor configuration tweaks and code cleanup") write down three things
   you will check first, and the metric for each.
3. Incident traffic (open model, 4 min + up to 2.5 min of draining):
   ```bash
   ./incident.sh traffic incident-before
   ```
   During the run open the dashboard "LLM perf — overview" (rows 1–4; leave row 5, the provider's side, folded for now)
   and make notes with the time. Look also at the minutes after the end of the inflow.
4. **Diagnosis.** You have: Grafana (dashboard, Explore: Prometheus and Tempo), `/diag`, the `Server-Timing` header, and
   your own requests with `curl` as a customer. You do not have: the code of the incident, `check.py`, the mock's
   `/admin/stats`. For every symptom go down the chain: which endpoint → where in its time → which resource → which mechanism.
5. **Report — before you go on** (a text file). For every defect: symptom → evidence (query + number, a trace) → cause (the
   mechanism, not a file name) → what else could give the same symptom and why it is not that → repair. In addition:
   - at least two suspects you **ruled out**, with a number;
   - one pair of defects that amplify each other;
   - the order of repairs: you have time for **two** before the 10:00 peak — which ones, by the number of customers affected?
6. **Check the report.** Now `python check.py ex18` (the probes of the exercises, a number per failed one) and row 5 of the
   dashboard. What did you miss, and which signal should have led you there? Add it to the report, do not correct the old text.
7. **Repair the incident.** `./incident.sh stop`. The copy with the defects is in `.run/incident-final/`: the configuration
   in `incident.env`, the code in `app/`. Now you may read it. Repair your causes in this copy — you may use your own modules from
   the exercises, but only for what your report names — and start the same copy again:
   ```bash
   ./incident.sh restart final
   ./incident.sh traffic incident-after
   ```
8. **Proof and decision.** In one table: before / after / the contract, the cost per 1000 results within the contract
   (`cost_per_1000_in_contract_usd` in `results/incident-*-run.json`), the drain. The reference to compare with:
   `./incident.sh start reference && ./incident.sh traffic incident-reference`. Then write three sentences: deploy or roll back,
   the number that decides, and the signal that will make you roll back in the first 15 minutes after the deployment.
9. **Transfer (~20 min).** One more incident, one flaw — a cause you know in a form you have not seen here:
   ```bash
   ./incident.sh stop; ./incident.sh start final-b
   DURATION=60s ./incident.sh traffic incident-b
   ```
   The report: a colleague says "the provider has an outage, let's switch to the backup one". Do you agree? Prove it from
   the traces and `/diag`, repair it in `.run/incident-final-b/`, show the numbers after the repair.
10. Compare your report with `solutions/ex18_answers.md` and grade yourself with the rubric at the end of that file.

## Definition of done
- [ ] The report was written before the probes and names every defect with a distinguishable signal (a number and a query)
      and a cause at the level of the mechanism; what the probes added is marked separately.
- [ ] Two suspects ruled out with a number; one amplifying pair explained.
- [ ] The repaired copy meets the contract on the same traffic; the table has before / after / cost / drain.
- [ ] A written decision: deploy or roll back, the deciding number, the rollback signal.
- [ ] `python check.py ex18`: FAIL on the incident, PASS on the repaired copy.
- [ ] Transfer: the cause of `final-b` proven, not guessed.

## Review questions
1. Some of the summaries got a 503 after ~5 s, although the provider was underloaded. How do you tell "the queue
   has a limit and works correctly" from "too few slots"? Which metric do you show the team?
2. Suppose you repaired only the slots: `contract_stream` is back at 100%, and the customers still complain about the stream. What
   is missing in that contract, and why does the k6 report not show it?
3. After the end of inflow the provider was still generating for ~2 minutes. Who pays for that work, and how do you
   show it with a number?

Answers: `solutions/questions_answers.md` and `solutions/ex18_answers.md` (the full key + rubric).

## ★ Bonus (optional)
Write alerts (PromQL) that would detect each of the defects within 5 minutes of the deployment — with no false
alarms on the reference state. Test them on both runs from step 8.

---
Stuck? `solutions/hints/ex18_hint1.md` → `hint2` → `hint3`. The full key: `solutions/ex18_answers.md`
(only after you have written your own report).
