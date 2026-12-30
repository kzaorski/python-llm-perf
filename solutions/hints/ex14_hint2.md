# Ćw. 14 — podpowiedź 2 (API Redis / taskiq)

- `await r.xinfo_groups(STRUMIEN)` → słownik grupy `GRUPA`: `lag`, `pending`, `last-delivered-id`.
- Najstarszy nieodebrany: `await r.xrange(STRUMIEN, min="(" + last_delivered_id, max="+", count=1)`;
  wiek = teraz − (ID w ms, część przed `-`).
- Opcjonalnie najstarszy w toku: `await r.xpending(STRUMIEN, GRUPA)` → `min`.
- Worker: `--workers 2 --max-async-tasks 4` (2 × 4 = 8 = moc dostawcy); prefetch (`xread_count` brokera) =
  `ZADANIA_MAX_ASYNC`, nie 100.
- Wspólny budżet: L_API = 5/s × ~1.05 s ≈ 5–6 z 8 miejsc, więc worker dostaje 2 (`--workers 2 --max-async-tasks 1`).
- Porzucone zadania: `XINFO GROUPS` → `pending`; `XPENDING llmperf:zadania llmperf-worker` → najstarsze ID; czas przejęcia to
  `idle_timeout` brokera (`ZADANIA_IDLE_S` w `app/zadania.py`).
