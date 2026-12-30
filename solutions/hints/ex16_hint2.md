# Ćw. 16 — podpowiedź 2 (API)

- `koniec = asyncio.get_running_loop().time() + BUDZET_S` i `async with asyncio.timeout_at(koniec - rezerwa):` — punkt w
  czasie, nie długość, więc czas już zużyty liczy się sam.
- `asyncio.create_task(...)` startuje krok od razu; `await asyncio.wait({zadanie}, timeout=0.5)` czeka, ale nie anuluje i nie
  rzuca wyjątku (inaczej niż `wait_for`).
- `TaskGroup` tu nie pasuje: porażka kroku opcjonalnego anulowałaby wymagany.
- `zadanie.cancel()` tylko prosi; dopiero `await asyncio.gather(..., return_exceptions=True)` czeka, aż slot naprawdę wróci.
- Zamień `TimeoutError` na `Przeterminowane("sprawa", BUDZET_S)` — aplikacja zrobi z tego 504.
