"""Gotowa odpowiedź w sprawie zgłoszenia: kilka wywołań LLM na JEDNO żądanie klienta — endpoint POST /claims/{n}/case.

Trzy kroki: `klasyfikacja` (opcjonalna: ustawia tylko ton pisma), `streszczenie` (wymagane) i `odpowiedz`, która
korzysta z obu wyników. Kontrakt z klientem: poprawna odpowiedź w SPRAWA_BUDZET_S (8 s).

Ćw. 16 — TODO (W19): kroki idą jeden po drugim, choć dwa pierwsze nie zależą od siebie; każdy ma własny deadline
30 s (ćw. 10), więc sumy nie pilnuje nikt; a wolny krok OPCJONALNY pociąga za sobą całą odpowiedź.
TODO ćw. 16: jeden wspólny budżet czasu, niezależne kroki równolegle, częściowy wynik bez kroku opcjonalnego,
bez zaczynania odpowiedzi, na której dostarczenie nie ma już czasu.

Sterowanie testem (tylko z atrapą): ?wolny=<krok>&wolny_s=20 — 20 s ciszy przed pierwszym tokenem tego jednego kroku.
"""
from __future__ import annotations

import os
import time

from fastapi import APIRouter, Request

from . import config, dane, obsluga
from .llm import Wynik, Zadanie

router = APIRouter()

BUDZET_S = float(os.environ.get("SPRAWA_BUDZET_S", "8"))      # kontrakt: pełna odpowiedź w tym czasie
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
    # W19: po kolei, bez wspólnego budżetu i bez planu na wolny krok opcjonalny
    kategoria = await wykonaj_krok("klasyfikacja", f"Sklasyfikuj zgłoszenie:\n{opis}", request)
    skrot = await wykonaj_krok("streszczenie", f"Streść zgłoszenie w 3 zdaniach.\n{opis}", request)
    odpowiedz = await wykonaj_krok("odpowiedz", prompt_odpowiedzi(opis, skrot, kategoria), request)
    return kategoria, skrot, odpowiedz
