# Ćw. 18 — podpowiedź 2 (gdzie patrzeć)

- Który endpoint traci czas **przed** wywołaniem LLM (`llm_queue_wait_seconds`) i czy w tym momencie jest wolny slot
  (`llm_inflight` — czy linia jest płaska)? Czy dostawca jest zajęty?
- Strumień: porównaj, kiedy dostawca wysłał pierwszy token (`llm_ttft_seconds{klasa="krotkie"}`), a kiedy aplikacja pierwszy
  fragment (`app_stream_first_chunk_seconds`). W roli klienta: `curl -N`, `python scripts/strumien_ttft.py -n 20 -c 5`.
- FAQ: 5 pytań i TTL 30 s — ile wywołań LLM powinno być w 4 minuty, a ile jest (`app_cache_total`)?
- Po końcu dopływu: która klasa żądań nadal trzyma sloty i czy ktoś czeka na wynik?
- `final-b`: ile trwa **jedno** żądanie, gdy nikt inny nie pyta? Ile odpowiedzi na sekundę dają 32 zajęte sloty? I otwórz trace
  żądania, które skończyło się `{span.app.wynik="timeout_dostawcy"}`: co dokładnie przekroczyło czas i po ilu sekundach?
- Wykluczenia: próby HTTP na żądanie (`llm_http_attempts_total`), statusy od dostawcy (`llm_http_responses_total`), lag pętli.
