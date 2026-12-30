# Ćw. 15 — podpowiedź 2 (API)

- W procesie: `_w_toku: dict[str, asyncio.Task]`; pierwsze żądanie tworzy zadanie, a wszyscy (pierwszy też) robią
  `await asyncio.shield(zadanie)` — anulowanie jednego czekającego nie anuluje wspólnej pracy.
- Wspólna praca nie może zależeć od jednego klienta: `obsluga.wykonaj(None, z)` zamiast `request`.
- Między procesami: `await r.set(k + ":blokada", wlasciciel, nx=True, px=45_000)` — kto nie zdobył, odpytuje `r.get(k)`
  co 50 ms. `wlasciciel` to losowa wartość; usuwaj blokadę tylko wtedy, gdy nadal trzyma Twoją (krótki skrypt Lua: porównaj i
  usuń w jednym kroku).
- Licznik: `telemetry.zapisz(telemetry.C_CACHE, 1, wynik="wspolne")`; zapytanie
  `sum by (wynik) (app_cache_total)` (licznik od startu procesu — po świeżym restarcie `increase()` gubi pierwszą serię).
- Błąd dociera do każdego czekającego sam: `await` na zakończonym zadaniu rzuca jego wyjątek.
