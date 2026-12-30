#!/usr/bin/env python3
"""selftest.py — testy samego kursu (bez Dockera, bez sieci, ~3 s). Dla opiekuna kursu; uruchamia je smoke.sh.

    python scripts/selftest.py             # incydenty, sondy, rozwiązania
    python scripts/selftest.py --wydanie   # dodatkowo: solutions/base/ identyczne z app/ (przed wydaniem)

1. Incydent zależy tylko od plików kursu: każda wada naprawdę cofa jakiś moduł, a app/ nie jest czytane.
2. Sondy check.py nie przechodzą przy całkowitej porażce („mało prób" albo „szybko", bo nic nie działa).
3. Rozwiązania: anulowana próbka półotwarta nie blokuje wyłącznika; długie wywołanie czekające na tokeny nie
   wstrzymuje krótkiego; budżet czekania obejmuje limiter.
"""
from __future__ import annotations

import filecmp
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO, os.path.join(REPO, "scripts")]
import check  # noqa: E402
import nakladka  # noqa: E402


def test_wydania() -> None:
    for root, _, files in os.walk(os.path.join(REPO, "app")):
        for f in files:
            if f.endswith(".py"):
                p = os.path.relpath(os.path.join(root, f), REPO)
                assert filecmp.cmp(os.path.join(REPO, p), os.path.join(nakladka.BAZA, p), shallow=False), f"{p} ≠ solutions/base/{p}"
    assert filecmp.cmp(os.path.join(REPO, "gunicorn.conf.py"), os.path.join(nakladka.BAZA, "gunicorn.conf.py"), shallow=False)


def test_wad() -> None:
    zdrowy = nakladka.plan(18, [])
    assert all(zdrowy.values()), f"moduły bez rozwiązania: {[m for m, f in zdrowy.items() if not f]}"
    for wada, (modul, _) in nakladka.WADY.items():
        assert nakladka.plan(18, [wada])[modul] != zdrowy[modul], f"{wada} nie cofa {modul}"


def test_sondy_odrzucaja_calkowita_porazke() -> None:
    """Aplikacja na wszystko natychmiast odpowiada błędem: żadna sonda zachowania nie może przejść."""
    def porazka(urle, **_):
        return [{"status": 503, "t": 0.01, "st": {}, "json": {"blad": "x"}} for _ in urle]
    staty = {p: {"responses": {"200": 0, "529": 0}, "generating": 0} for p in "ab"}
    podmiany = {"ruch": porazka, "wymagaj_aplikacji": lambda *a, **k: None, "mock_reset": lambda: None,
                "mock": lambda path, *a, **k: staty, "mock_odp": lambda p="a": {}}
    licznik = iter(range(10 ** 6))
    old = {k: getattr(check, k) for k in podmiany}
    try:
        for k, v in podmiany.items():
            setattr(check, k, v)
        # ćw. 09: były 529, mało prób — i żaden klient nie dostał odpowiedzi
        check.mock_odp = lambda p="a": {"529": 50 * next(licznik)}
        for nazwa in ("ex05", "ex06", "ex09", "ex16", "ex16b"):
            try:
                getattr(check, nazwa)()
            except check.Fail:
                continue
            raise AssertionError(f"{nazwa} przechodzi, choć żadne żądanie się nie udało")
    finally:
        for k, v in old.items():
            setattr(check, k, v)


TESTY_ROZWIAZAN = r'''
import asyncio, os
os.environ.update(CB_OTWARCIE_S="0", OTEL_SDK_DISABLED="true")
from app import config
from app.bledy import Odrzucone
from app.llm import Zadanie, fallback, limiter

async def wylacznik():
    config.LLM_FALLBACK = True
    wisi_koniec = asyncio.Event()
    async def zapytaj(z, dostawca):
        if dostawca == "a" and not wisi_koniec.is_set():
            await asyncio.sleep(60)
        return dostawca
    fallback.klient.zapytaj = zapytaj
    b = fallback.WYLACZNIK
    for _ in range(fallback.PROG_AWARII):
        b.awaria(False)
    assert b.stan == "otwarty"
    z = Zadanie(klasa="krotkie", endpoint="x", prompt="x", max_tokens=10)
    probka = asyncio.create_task(fallback.wywolaj(z))
    await asyncio.sleep(0.05)
    assert await fallback.wywolaj(z) == "b", "drugie żądanie w trakcie próbki powinno iść do b"
    probka.cancel()
    await asyncio.gather(probka, return_exceptions=True)
    wisi_koniec.set()
    assert await fallback.wywolaj(z) == "a" and b.stan == "zamkniety", "anulowana próbka zablokowała wyłącznik"

async def tokeny():
    limiter._TOKENY_WYJ.synchronizuj(6000, 1000)
    async def zajmij(klasa, n, budzet):
        async with limiter.slot(klasa, n, budzet) as czekanie:
            return czekanie
    dlugie = asyncio.create_task(zajmij("dlugie", 4000, 1.0))
    await asyncio.sleep(0.1)
    assert await zajmij("krotkie", 200, 5.0) < 0.5, "krótkie czeka w limiterze za długim"
    try:
        await dlugie
    except Odrzucone as e:
        assert e.powod == "czekanie_na_limit", e.powod
    else:
        raise AssertionError("budżet czekania nie obejmuje limitera")

asyncio.run(wylacznik())
asyncio.run(tokeny())
'''


def test_rozwiazan() -> None:
    with tempfile.TemporaryDirectory() as d:
        target = os.path.join(d, "app18")
        nakladka.zbuduj(18, [], target)
        r = subprocess.run([sys.executable, "-c", TESTY_ROZWIAZAN], cwd=target, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-1500:]


def main() -> None:
    tests = [test_wad, test_sondy_odrzucaja_calkowita_porazke, test_rozwiazan]
    if "--wydanie" in sys.argv:
        tests.insert(0, test_wydania)
    for t in tests:
        t()
        print(f"  ok  {t.__name__}")


if __name__ == "__main__":
    main()
