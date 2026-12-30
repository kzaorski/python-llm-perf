# Ćw. 15 — podpowiedź 3 (pseudokod)

```python
async def _policz_raz(k, q, naglowki):               # działa jako osobne zadanie
    while True:
        if await r.set(k + ":blokada", wlasciciel, nx=True, px=BLOKADA_S * 1000):
            try:
                if v := await r.get(k): return v     # ktoś skończył między naszym chybieniem a naszą blokadą
                v = await policz(q, naglowki); await r.set(k, v, ex=TTL_S); return v
            finally: <usuń blokadę, jeśli wartość to nadal wlasciciel>
        await asyncio.sleep(0.05)
        if v := await r.get(k): return v             # nie ma wartości ani blokady → następny obieg przejmuje

async def pobierz_lub_policz(k, q, request):
    if v := await r.get(k): return v, "hit"
    zadanie = _w_toku.get(k)
    if zadanie is None:
        zadanie = _w_toku[k] = asyncio.create_task(_policz_raz(k, q, …))
        zadanie.add_done_callback(lambda t: _w_toku.pop(k, None))
    return await asyncio.shield(zadanie), ...
```
`BLOKADA_S` > budżet czekania + deadline krótkich wywołań (5 + 30 s). `python check.py ex15` (50 pytań → 1 wywołanie;
pierwszy klient odchodzi → pozostali dostają odpowiedź).
