"""[ROZWIĄZANIE ćw. 15 — kopiuj do app/cache.py] Odpowiedzi na częste pytania klientów (FAQ) z cache w Redisie — endpoint GET /faq?q=…

Ćw. 15 (W10): cache bez single-flight. Gdy klucz wygaśnie (albo jeszcze go nie ma), każde z N
równoczesnych identycznych pytań widzi „miss" i SAMO woła LLM — N wywołań zamiast jednego
(cache stampede). Przy popularnym pytaniu to fala ruchu do dostawcy co TTL sekund.
✅ ćw. 15: single-flight (w procesie wspólne zadanie, między procesami blokada SET NX w Redisie z właścicielem).
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, Request

from . import config, obsluga, telemetry
from .llm import Zadanie

router = APIRouter()
r = aioredis.from_url(config.REDIS_URL, decode_responses=True)
TTL_S = int(os.environ.get("FAQ_TTL_S", "60"))


def klucz(q: str) -> str:
    return "faq:" + hashlib.sha1(q.strip().lower().encode()).hexdigest()[:16]


async def policz(q: str, naglowki: dict) -> str:
    # request=None: wspólne obliczenie nie ma jednego właściciela, więc strażnik rozłączenia JEDNEGO klienta (ćw. 10)
    # nie może go anulować. Deadline klasy krótkiej nadal obowiązuje.
    z = Zadanie(klasa="krotkie", endpoint="faq", max_tokens=300,
               prompt=f"Odpowiedz klientowi ubezpieczyciela na pytanie: {q}", naglowki=naglowki)
    return (await obsluga.wykonaj(None, z)).tekst


_w_toku: dict[str, asyncio.Task] = {}
BLOKADA_S = 45            # blokada między procesami: dłuższa niż budżet czekania (5 s) + deadline klasy krótkiej (30 s)
# Zwalniamy blokadę tylko wtedy, gdy wciąż jest NASZA: po BLOKADA_S może ją już mieć inny proces.
_ZWOLNIJ = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


async def _policz_raz(k: str, q: str, naglowki: dict) -> tuple[str, str]:
    """Jedno obliczenie między procesami: blokada w Redisie; kto jej nie dostał, sprawdza cache co 50 ms."""
    wlasciciel = uuid.uuid4().hex
    while True:
        if await r.set(k + ":blokada", wlasciciel, nx=True, px=BLOKADA_S * 1000):
            try:
                v = await r.get(k)                  # ktoś mógł skończyć między naszym missem a naszą blokadą
                if v is not None:
                    return v, "wspolne"
                v = await policz(q, naglowki)
                await r.set(k, v, ex=TTL_S)
                return v, "miss"
            finally:
                await r.eval(_ZWOLNIJ, 1, k + ":blokada", wlasciciel)
        await asyncio.sleep(0.05)
        v = await r.get(k)
        if v is not None:
            return v, "wspolne"
        # nie ma wartości ani (może) blokady: właściciel zawiódł albo zginął → następny obrót próbuje ją przejąć


def _po(k: str, task: asyncio.Task) -> None:
    _w_toku.pop(k, None)
    if not task.cancelled():
        task.exception()                            # oznacz jako odebrane, nawet gdy odeszli wszyscy klienci


async def pobierz_albo_policz(k: str, q: str, request: Request) -> tuple[str, str]:
    """ćw. 15 (W10) ✅ single-flight: jedno wywołanie LLM na klucz, reszta czeka na jego wynik.

    Obliczenie to osobne ZADANIE (task), które nie należy do nikogo: każdy klient, także pierwszy, tylko na nie czeka
    (`shield` — odejście go nie anuluje). Gdy odejdą wszyscy, działa najwyżej do swojego deadline'u i wypełnia cache.
    Zwraca (odpowiedź, źródło) — źródło: hit | miss | wspolne (czekał na cudze wywołanie).
    """
    v = await r.get(k)
    if v is not None:
        telemetry.zapisz(telemetry.C_CACHE, 1, wynik="hit")
        return v, "hit"
    task, pierwszy = _w_toku.get(k), False
    if task is None:
        pierwszy = True
        task = _w_toku[k] = asyncio.create_task(_policz_raz(k, q, obsluga.naglowki_atrapy(request)))
        task.add_done_callback(lambda t: _po(k, t))
    v, skad = await asyncio.shield(task)
    skad = skad if pierwszy else "wspolne"
    telemetry.zapisz(telemetry.C_CACHE, 1, wynik=skad)
    return v, skad


@router.get("/faq")
async def faq(q: str, request: Request):
    v, skad = await pobierz_albo_policz(klucz(q), q, request)
    return {"pytanie": q, "odpowiedz": v, "cache": skad}
