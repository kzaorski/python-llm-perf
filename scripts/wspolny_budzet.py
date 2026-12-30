#!/usr/bin/env python3
"""Ćw. 14 — jedno konto u dostawcy, dwóch konsumentów: API i worker kolejki zadań jednocześnie.

    python scripts/wspolny_budzet.py samo-api --zadania 0    # sam ruch interaktywny
    python scripts/wspolny_budzet.py worker-2x4              # + 150 zadań w tle zleconych po 5 s
    (zmienne: --rps 5 --czas 45 --slo 3 --profil przeciazenie)

Budżet dostawcy jest stały (profil `przeciazenie`: 8 generacji naraz + kolejka 8). Raport:
- API: odsetek WSZYSTKICH wysłanych żądań, które dostały 200 w SLO (a nie „p99 udanych"), statusy;
- zadania: skończone / nieudane, czas od pierwszego zlecenia do ostatniego końca, maks. wiek najstarszego czekającego;
- dostawca: odpowiedzi wg statusu (529 = obaj konsumenci razem przekroczyli budżet).
Wymaga: aplikacji na 8060, workera i `python -m app.kolejka_metryki` (8063). Wynik: wyniki/ex14-wspolny-<nazwa>.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from collections import Counter

import httpx2

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.environ.get("APP_URL", "http://127.0.0.1:8060")
MOCK = os.environ.get("MOCK_URL", "http://127.0.0.1:8061")
METRICS = os.environ.get("WORKER_METRICS_URL", "http://127.0.0.1:8063/metrics")


def pct(xs: list[float], p: float) -> float | None:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p / 100))], 2) if xs else None


async def run(a) -> dict:
    limity = httpx2.Limits(max_connections=1000, max_keepalive_connections=1000)
    async with httpx2.AsyncClient(limits=limity, timeout=60) as c:
        await c.post(f"{MOCK}/admin/reset")
        (await c.post(f"{MOCK}/admin/profile/{a.profil}")).raise_for_status()
        t0 = time.perf_counter()
        wieki, zadania = [0.0], {}

        async def zadanie_api(i: int):
            t = time.perf_counter()
            try:
                status = (await c.post(f"{APP}/claims/{1 + i}/summary")).status_code
            except httpx2.HTTPError as e:
                status = type(e).__name__
            return status, time.perf_counter() - t

        async def w_tle():
            if not a.zadania:
                return None
            await asyncio.sleep(5)
            start = time.perf_counter()
            for i in range(a.zadania):
                zadania[(await c.post(f"{APP}/claims/{5000 + i}/summary/async")).json()["zadanie"]] = "czeka_lub_w_toku"
            while (czekaja := [t for t, s in zadania.items() if s == "czeka_lub_w_toku"]) and time.perf_counter() - start < 300:
                for t in czekaja:
                    zadania[t] = (await c.get(f"{APP}/jobs/{t}")).json()["stan"]
                await asyncio.sleep(1)
            return round(time.perf_counter() - start, 1)

        async def wiek():
            while True:
                try:
                    for linia in (await c.get(METRICS)).text.splitlines():
                        if linia.startswith("kolejka_wiek_najstarszego_s "):
                            wieki.append(float(linia.split()[1]))
                except httpx2.HTTPError:
                    pass
                await asyncio.sleep(1)

        probkowanie = asyncio.create_task(wiek())
        bg = asyncio.create_task(w_tle())
        api = []
        for i in range(int(a.rps * a.czas)):
            api.append(asyncio.create_task(zadanie_api(i)))
            await asyncio.sleep(max(0.0, t0 + (i + 1) / a.rps - time.perf_counter()))
        res = await asyncio.gather(*api)
        skonczone_po = await bg
        probkowanie.cancel()
        dostawca = (await c.get(f"{MOCK}/admin/stats")).json()["a"]["responses"]
        await c.post(f"{MOCK}/admin/reset")
    czasy = [t for s, t in res if s == 200]
    return {"nazwa": a.nazwa, "rps": a.rps, "slo_s": a.slo,
            "api": {"wyslane": len(res), "w_slo_proc": round(100 * sum(1 for t in czasy if t <= a.slo) / len(res), 1),
                    "statusy": {str(k): v for k, v in Counter(s for s, _ in res).items()},
                    "p50_s": pct(czasy, 50), "p99_s": pct(czasy, 99)},
            "zadania": {**Counter(zadania.values()), "wszystkie_po_s": skonczone_po, "wiek_najstarszego_max_s": round(max(wieki), 1)},
            "odpowiedzi_dostawcy": dostawca}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nazwa")
    ap.add_argument("--rps", type=float, default=5)
    ap.add_argument("--czas", type=float, default=45)
    ap.add_argument("--zadania", type=int, default=150)
    ap.add_argument("--slo", type=float, default=3.0)
    ap.add_argument("--profil", default="przeciazenie")
    r = asyncio.run(run(ap.parse_args()))
    os.makedirs(os.path.join(REPO, "wyniki"), exist_ok=True)
    with open(os.path.join(REPO, "wyniki", f"ex14-wspolny-{r['nazwa']}.json"), "w") as f:
        json.dump(r, f, indent=1)
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
