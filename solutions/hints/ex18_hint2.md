# Ex. 18 — hint 2 (where to look)

- Which endpoint loses its time **before** the LLM call (`llm_queue_wait_seconds`), and is any slot free at that moment
  (`llm_inflight` — is the line flat)? Is the provider busy?
- The stream: compare when the provider sent the first token (`llm_ttft_seconds{request_class="short"}`) with when the application sent the
  first chunk (`app_stream_first_chunk_seconds`). As a customer: `curl -N`, `python scripts/stream_ttft.py -n 20 -c 5`.
- FAQ: 5 questions and a TTL of 30 s — how many LLM calls should there be in 4 minutes, and how many are there
  (`app_cache_total`)?
- After the inflow has ended: which class of requests still holds slots, and is anybody waiting for the result?
- `final-b`: how long does **one** request take when nobody else is asking? How many responses per second do 32 busy slots give? And open the
  trace of a request that ended with `{span.app.outcome="provider_timeout"}`: what exactly timed out, and after how many seconds?
- Exclusions: HTTP attempts per request (`llm_http_attempts_total`), the statuses of the provider (`llm_http_responses_total`),
  the event loop lag.
