"""[ROZWIĄZANIE ćw. 16 — kopiuj do app/sprawa.py] Gotowa odpowiedź w sprawie zgłoszenia: kilka wywołań LLM na JEDNO żądanie klienta — endpoint POST /claims/{n}/case.

Trzy kroki: `klasyfikacja` (opcjonalna: ustawia tylko ton pisma), `streszczenie` (wymagane) i `odpowiedz`, która
korzysta z obu wyników. Kontrakt z klientem: poprawna odpowiedź w SPRAWA_BUDZET_S (8 s).

Ćw. 16 ✅ (W19): jeden budżet od wejścia do odpowiedzi, przekazywany krokom; niezależne kroki równolegle;
krok opcjonalny dostaje krótką karencję, a potem jest anulowany (częściowy wynik); bez czasu na odpowiedź nie zaczynamy jej.

Sterowanie testem (tylko z atrapą): ?wolny=<krok>&wolny_s=20 — 20 s ciszy przed pierwszym tokenem tego jednego kroku.
"""
from __future__ import annotations

import asyncio
import os
import time

from fastapi import APIRouter, Request

from . import config, dane, obsluga
from .bledy import Przeterminowane
from .llm import Wynik, Zadanie

router = APIRouter()

BUDZET_S = float(os.environ.get("SPRAWA_BUDZET_S", "8"))      # kontrakt: pełna odpowiedź w tym czasie
# Czas, który trzymamy na odpowiedź: jej p99 u atrapy to ~2.2 s. Gdy zostało mniej, generowanie jej to koszt bez wyniku.
REZERWA_ODPOWIEDZI_S = float(os.environ.get("SPRAWA_REZERWA_ODPOWIEDZI_S", "3"))
# Jak długo gotowe streszczenie czeka na opcjonalną kategorię (jej p99 to ~1 s, a wystartowała w tej samej chwili).
KARENCJA_OPCJONALNEGO_S = float(os.environ.get("SPRAWA_KARENCJA_S", "0.5"))
MAX_TOKENS = {"klasyfikacja": 16, "streszczenie": 200, "odpowiedz": 300}


# ---------------------------------------------------------------- infrastruktura (nie zmieniaj)
async def wykonaj_krok(krok: str, prompt: str, request: Request) -> Wynik:
    """Jeden krok przez całą ścieżkę LLM (slot → limiter → deadline → ponowienia → fallback)."""
    naglowki = obsluga.naglowki_atrapy(request)
    if config.MOCK_HEADERS and request.query_params.get("wolny") == krok:
        naglowki["x-mock-ttft-ms"] = str(int(float(request.query_params.get("wolny_s", "20")) * 1000))
    return await obsluga.wykonaj(request, Zadanie(klasa="krotkie", endpoint=f"case-{krok}", prompt=prompt,
                                                  max_tokens=MAX_TOKENS[krok], naglowki=naglowki))


def prompt_odpowiedzi(opis: str, skrot: Wynik, kategoria: Wynik | None) -> str:
    ton = f"Kategoria: {kategoria.tekst}\n" if kategoria else ""
    return f"Napisz odpowiedź do klienta.\n{ton}Streszczenie: {skrot.tekst}\n{opis}"


@router.post("/claims/{n}/case")
async def sprawa(n: int, request: Request):
    t0 = time.perf_counter()
    wynik = "ok"
    try:
        kategoria, skrot, odpowiedz = await obsluz(dane.opis_dla_llm(dane.zgloszenie(n)), request)
    except BaseException as e:
        wynik = obsluga.klasyfikuj_wyjatek(e)
        raise
    finally:
        # endpoint="case" = wynik dla klienta; kroki liczą się osobno jako case-<krok>
        obsluga.zapisz_wynik(request, "case", "krotkie", wynik, t0, {})
    return {"zgloszenie": dane.zgloszenie(n)["id"], "odpowiedz": odpowiedz.tekst, "streszczenie": skrot.tekst,
            "kategoria": kategoria.tekst if kategoria else None, "czesciowa": kategoria is None}


# ---------------------------------------------------------------- temat ćw. 16
async def obsluz(opis: str, request: Request) -> tuple[Wynik | None, Wynik, Wynik]:
    """Zwraca (kategoria albo None, streszczenie, odpowiedź)."""
    t_koniec = asyncio.get_running_loop().time() + BUDZET_S        # jeden punkt w czasie dla wszystkich kroków
    t_skrot = asyncio.create_task(wykonaj_krok("streszczenie", f"Streść zgłoszenie w 3 zdaniach.\n{opis}", request))
    t_kategoria = asyncio.create_task(wykonaj_krok("klasyfikacja", f"Sklasyfikuj zgłoszenie:\n{opis}", request))
    try:
        async with asyncio.timeout_at(t_koniec - REZERWA_ODPOWIEDZI_S):
            skrot = await t_skrot                               # wymagane: bez niego nie ma odpowiedzi
        await asyncio.wait({t_kategoria}, timeout=KARENCJA_OPCJONALNEGO_S)
        gotowa = t_kategoria.done() and t_kategoria.exception() is None
        kategoria = t_kategoria.result() if gotowa else None    # za wolna albo nieudana → częściowy wynik
        if not gotowa:
            t_kategoria.cancel()                                # od razu: slot i generacja przydadzą się gdzie indziej
        async with asyncio.timeout_at(t_koniec):
            odpowiedz = await wykonaj_krok("odpowiedz", prompt_odpowiedzi(opis, skrot, kategoria), request)
        return kategoria, skrot, odpowiedz
    except TimeoutError:
        raise Przeterminowane("sprawa", BUDZET_S) from None
    finally:                                                    # żaden krok nie może przeżyć żądania
        for t in (t_skrot, t_kategoria):
            t.cancel()
        await asyncio.gather(t_skrot, t_kategoria, return_exceptions=True)
