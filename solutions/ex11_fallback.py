"""[ROZWIĄZANIE ćw. 11 — kopiuj do app/llm/fallback.py] Zapasowy dostawca z wyłącznikiem (circuit breaker).

Ćw. 11 (W12) ✅ — stany wyłącznika dostawcy `a`:
- ZAMKNIĘTY: ruch idzie do `a`; liczymy kolejne awarie;
- OTWARTY: po PROG_AWARII kolejnych awariach przez CZAS_OTWARCIA_S nie pytamy `a` wcale — od razu `b`
  (żądanie nie płaci timeoutu `a`, a `a` dostaje czas na podniesienie się);
- PÓŁOTWARTY: po czasie otwarcia JEDNO żądanie-próbka idzie do `a`; sukces zamyka wyłącznik,
  porażka otwiera go ponownie, a próbka ANULOWANA (deadline, klient odszedł) nic nie mówi o `a` — tylko
  zwalnia miejsce następnej próbce. Bez tego jedno anulowanie blokuje wyłącznik w stanie półotwartym na zawsze.
Wyniki wywołań rozpoczętych przed otwarciem wyłącznika nie zmieniają już jego stanu (decyduje tylko próbka).
Stan wyłącznika: atrybut `llm.cb.stan` na spanie `llm.call` i w /diag (licznik zmian stanu).
"""
from __future__ import annotations

import os
import time

import anthropic
import httpx2
from opentelemetry import trace

from .. import config, stan
from . import Wynik, Zadanie, klient

# Strumień (długie wywołania, ćw. 10) rzuca surowe wyjątki httpx2, a nie te z SDK: bez TransportError zawieszone
# wielominutowe wywołanie nie liczyłoby się jako awaria ani nie trafiłoby do `b`.
BLEDY_AWARII = (anthropic.APIConnectionError, anthropic.InternalServerError, httpx2.TransportError)
PROG_AWARII = int(os.environ.get("CB_PROG", "5"))
CZAS_OTWARCIA_S = float(os.environ.get("CB_OTWARCIE_S", "30"))


def _awaria(e: Exception) -> bool:
    if isinstance(e, anthropic.OverloadedError):
        return False   # 529 overloaded = przeciążenie, nie awaria — fallback przeniósłby burzę na `b`
    if isinstance(e, httpx2.PoolTimeout):
        return False   # za mała jest nasza własna pula połączeń (ćw. 06) — `a` nie ma z tym nic wspólnego
    return isinstance(e, BLEDY_AWARII)


class Wylacznik:
    def __init__(self) -> None:
        self.stan = "zamkniety"
        self.awarie = 0
        self.otwarty_do = 0.0
        self.probka_w_toku = False

    def _ustaw(self, nowy: str) -> None:
        if nowy != self.stan:
            stan.WYNIKI[("cb", "a", f"{self.stan}->{nowy}")] += 1
            self.stan = nowy

    def czy_pytac_a(self) -> bool:
        if self.stan == "zamkniety":
            return True
        if self.stan == "otwarty" and time.monotonic() >= self.otwarty_do:
            self._ustaw("polotwarty")
        if self.stan == "polotwarty" and not self.probka_w_toku:
            self.probka_w_toku = True
            return True
        return False

    def oddaj_probke(self) -> None:
        self.probka_w_toku = False

    def sukces(self, probka: bool) -> None:
        if not probka and self.stan != "zamkniety":
            return                      # spóźniony wynik wywołania sprzed otwarcia wyłącznika
        self.awarie = 0
        self._ustaw("zamkniety")

    def awaria(self, probka: bool) -> None:
        if not probka and self.stan != "zamkniety":
            return
        self.awarie += 1
        if probka or self.awarie >= PROG_AWARII:
            self.otwarty_do = time.monotonic() + CZAS_OTWARCIA_S
            self._ustaw("otwarty")


WYLACZNIK = Wylacznik()


async def wywolaj(z: Zadanie) -> Wynik:
    trace.get_current_span().set_attribute("llm.cb.stan", WYLACZNIK.stan)
    if not config.LLM_FALLBACK:
        return await klient.zapytaj(z, "a")
    if WYLACZNIK.czy_pytac_a():
        probka = WYLACZNIK.stan == "polotwarty"
        try:
            w = await klient.zapytaj(z, "a")
            WYLACZNIK.sukces(probka)
            return w
        except Exception as e:
            if not _awaria(e):
                raise
            WYLACZNIK.awaria(probka)
        finally:
            if probka:                   # także przy CancelledError, którego `except Exception` nie łapie
                WYLACZNIK.oddaj_probke()
    return await klient.zapytaj(z, "b")
