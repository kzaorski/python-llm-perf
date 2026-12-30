# Ćw. 16 — podpowiedź 3 (pseudokod)

```python
koniec = loop.time() + BUDZET_S
t_streszczenie, t_kategoria = create_task(krok("streszczenie", …)), create_task(krok("klasyfikacja", …))
try:
    async with timeout_at(koniec - REZERWA_ODPOWIEDZI_S):
        streszczenie = await t_streszczenie
    await asyncio.wait({t_kategoria}, timeout=KARENCJA_OPCJONALNEGO_S)
    kategoria = t_kategoria.result() if <gotowe bez wyjątku> else None      # i anuluj, gdy niegotowe
    async with timeout_at(koniec):
        odpowiedz = await krok("odpowiedz", prompt_odpowiedzi(zgloszenie, streszczenie, kategoria), request)
    return kategoria, streszczenie, odpowiedz
except TimeoutError:
    raise Przeterminowane("sprawa", BUDZET_S) from None
finally:
    <anuluj oba zadania i poczekaj na nie>
```
`python check.py ex16`.
