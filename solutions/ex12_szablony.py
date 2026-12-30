"""[ROZWIĄZANIE ćw. 12 (zawiera 05) — kopiuj do app/szablony.py] Pisma do klientów z szablonów — endpoint POST /claims/{n}/letter.

Moduł „szablonów" był synchroniczny (renderowanie + synchroniczny klient LLM), a handler był
zwykłym `def`. FastAPI uruchamia takie handlery w puli wątków anyio, której limit to 40 wątków.

Ćw. 05 (W2): przy > 40 równoległych żądaniach nadmiar czeka na wolny wątek — bez zużycia CPU,
bez śladu w kodzie aplikacji; czas odpowiedzi rośnie schodkami co ~40 żądań.
✅ ćw. 05: `async def` + asynchroniczny klient.
✅ ćw. 12: przez obsluga.wykonaj, jak każdy inny endpoint — dopuszczenie, slot, limiter, deadline, anulowanie, wyłącznik.
   Bezpośrednie klient.zapytaj to boczne drzwi: seria pism ominęłaby wszystkie limity z ćw. 6–12.
"""
from __future__ import annotations

from string import Template

from fastapi import APIRouter, Request

from . import dane, obsluga
from .llm import Zadanie

router = APIRouter()

SZABLON = Template("Szanowna Pani / Szanowny Panie $klient,\n\nw sprawie zgłoszenia $id (polisa $polisa) "
                   "informujemy:\n$tresc\n\nZ poważaniem\nDział Likwidacji Szkód")


def _prompt(z: dict) -> str:
    return f"Napisz krótką, uprzejmą informację o dalszych krokach likwidacji.\n{dane.opis_dla_llm(z)}"


def renderuj(z: dict, tresc: str) -> str:
    return SZABLON.substitute(klient=z["klient"], id=z["id"], polisa=z["polisa"], tresc=tresc.strip())


@router.post("/claims/{n}/letter")
async def pismo(n: int, request: Request):
    # ćw. 05 (W2) ✅: `async def` + AsyncAnthropic — żądanie nie zajmuje wątku z puli anyio (40)
    # na czas czekania na LLM. Renderowanie szablonu jest szybkie (µs CPU), więc może zostać w pętli.
    z = dane.zgloszenie(n)
    w = await obsluga.wykonaj(request, Zadanie(klasa="krotkie", endpoint="letter", max_tokens=300, prompt=_prompt(z),
                                               naglowki=obsluga.naglowki_atrapy(request)))
    return {"zgloszenie": z["id"], "pismo": renderuj(z, w.tekst)}
