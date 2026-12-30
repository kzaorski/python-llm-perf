#!/usr/bin/env python3
"""check.py — maszynowe sprawdzenie kryteriów „done" ćwiczeń kursu python-llm-perf.

    python check.py 06          # jedno ćwiczenie
    python check.py --all       # wszystkie (regresja kursu)
    python check.py 04 06 09    # kilka
    python check.py ex06        # to samo co 06 (forma z treści ćwiczeń)

Sprawdzamy ZACHOWANIE działającej aplikacji (port 8060), a nie kod: krótkie sondy obciążeniowe (sekundy),
API atrapy LLM (/admin/stats), Tempo (trace po znanym trace-id), metryki kolejki (8063) i pliki
podsumowań k6 w wyniki/. Testów wielominutowych check nie uruchamia — ćw. 10 i 12 mają sondy
skrócone (nagłówki x-mock-*), a wyniki Twoich przebiegów minutowych czyta z wyniki/, jeśli są.
Sondy zmieniające konfigurację atrapy przywracają ją na koniec (POST /admin/reset).

Zmienne: APP_URL (http://127.0.0.1:8060), MOCK_URL (http://127.0.0.1:8061), GUNICORN_URL (…:8062),
GRAFANA_URL (http://127.0.0.1:3060), WORKER_METRICS_URL (http://127.0.0.1:8063/metrics),
CHECK_LOOKBACK_H (24) — jak stare pliki wyniki/*.json uznajemy.
Kod wyjścia: 0 = wszystko PASS/SKIP, 1 = co najmniej jeden FAIL.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import threading
import time
import uuid

import httpx2

REPO = os.path.dirname(os.path.abspath(__file__))
APP = os.environ.get("APP_URL", "http://127.0.0.1:8060")
MOCK = os.environ.get("MOCK_URL", "http://127.0.0.1:8061")
GUNICORN = os.environ.get("GUNICORN_URL", "http://127.0.0.1:8062")
GRAFANA = os.environ.get("GRAFANA_URL", "http://127.0.0.1:3060")
WORKER_METRICS = os.environ.get("WORKER_METRICS_URL", "http://127.0.0.1:8063/metrics")
LOOKBACK_H = float(os.environ.get("CHECK_LOOKBACK_H", "24"))
AUTH = (os.environ.get("GRAFANA_USER", "admin"), os.environ.get("GRAFANA_PASSWORD", "admin"))


class Fail(Exception):
    pass


class Skip(Exception):
    pass


def oczekuj(warunek: bool, opis: str) -> None:
    if not warunek:
        raise Fail(opis)


# ---------------------------------------------------------------- narzędzia
def pct(xs, p):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * p / 100
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def server_timing(h: str | None) -> dict:
    out = {}
    for part in (h or "").split(","):
        if ";dur=" in part:
            k, v = part.strip().split(";dur=")
            out[k] = float(v) / 1000
    return out


def mock(path: str, metoda="GET", body=None, provider=None) -> dict:
    r = httpx2.request(metoda, MOCK + path, json=body, params={"provider": provider} if provider else None, timeout=5)
    r.raise_for_status()
    return r.json()


def mock_odp(p="a") -> dict:
    return mock("/admin/stats")[p]["responses"]


def roznica(a: dict, b: dict) -> dict:
    return {k: b.get(k, 0) - a.get(k, 0) for k in set(a) | set(b) if b.get(k, 0) != a.get(k, 0)}


def mock_reset() -> None:
    try:
        mock("/admin/reset", "POST")
    except Exception:  # noqa: BLE001
        pass


async def _jedno(c, metoda, url, headers, timeout):
    t0 = time.perf_counter()
    try:
        r = await c.request(metoda, url, headers=headers, timeout=timeout)
        try:
            body = r.json()
        except Exception:  # noqa: BLE001
            body = None
        return {"status": r.status_code, "t": time.perf_counter() - t0,
                "st": server_timing(r.headers.get("server-timing")), "json": body}
    except Exception as e:  # noqa: BLE001
        return {"status": 0, "t": time.perf_counter() - t0, "st": {}, "json": None, "err": type(e).__name__}


async def _ruch(urle, metoda="POST", headers=None, timeout=60.0, rps=None):
    """Wysyła żądania naraz (rps=None) albo w modelu otwartym (rps żądań/s, niezależnie od odpowiedzi)."""
    limity = httpx2.Limits(max_connections=5000, max_keepalive_connections=5000)
    async with httpx2.AsyncClient(limits=limity) as c:
        zad = []
        t0 = time.perf_counter()
        for i, u in enumerate(urle):
            zad.append(asyncio.create_task(_jedno(c, metoda, u, headers or {}, timeout)))
            if rps:
                await asyncio.sleep(max(0.0, t0 + (i + 1) / rps - time.perf_counter()))
        return await asyncio.gather(*zad)


def ruch(urle, **kw):
    return asyncio.run(_ruch(urle, **kw))


def claims(sciezka: str, n: int, start: int | None = None) -> list[str]:
    s = start if start is not None else random.randint(1, 15000)
    return [f"{APP}/claims/{s + i}/{sciezka}" for i in range(n)]


def statusy(w) -> dict:
    out: dict = {}
    for x in w:
        out[x["status"]] = out.get(x["status"], 0) + 1
    return out


def plik_wyniku(nazwa: str) -> dict | None:
    p = os.path.join(REPO, "wyniki", f"{nazwa}.json")
    if not os.path.exists(p) or time.time() - os.path.getmtime(p) > LOOKBACK_H * 3600:
        return None
    with open(p) as f:
        return json.load(f)


def metryka_k6(dane: dict, nazwa: str, stat: str):
    return ((dane.get("metrics") or {}).get(nazwa) or {}).get("values", {}).get(stat)


def wymagaj_aplikacji(drain_s: float = 45.0) -> None:
    """Aplikacja odpowiada i nie ma zaległości z poprzednich sond (inaczej pomiar byłby niewiarygodny)."""
    try:
        httpx2.get(APP + "/diag/ping", timeout=5).raise_for_status()
    except Exception as e:  # noqa: BLE001
        raise Fail(f"aplikacja nie odpowiada na {APP} ({type(e).__name__}) — uruchom: uvicorn app.main:app --port 8060")
    t_end = time.time() + drain_s
    while True:
        try:
            k = httpx2.get(APP + "/diag", timeout=5).json()["kolejka"]
        except Exception:  # noqa: BLE001 — starsza wersja /diag: nie sprawdzamy zaległości
            return
        zajete = sum(v["czekajace"] + v["w_toku"] for v in k.values())
        if zajete == 0:
            return
        if time.time() > t_end:
            raise Fail(f"aplikacja ma zaległość z wcześniejszego ruchu ({k}) — praca trwa mimo rozłączonych klientów "
                       "(brak anulowania, ćw. 10?); zrestartuj aplikację i powtórz")
        time.sleep(2)


# ---------------------------------------------------------------- ćwiczenia
def ex01():
    """Trace żądania pokazuje czas czekania na slot: span llm.queue_wait + atrybut llm.queue.wait_ms."""
    wymagaj_aplikacji()
    trace_id = uuid.uuid4().hex
    tp = f"00-{trace_id}-{uuid.uuid4().hex[:16]}-01"
    r = httpx2.post(f"{APP}/claims/{random.randint(1, 20000)}/summary", headers={"traceparent": tp}, timeout=60)
    oczekuj(r.status_code == 200, f"POST /summary → {r.status_code}")
    spany: list = []
    for _ in range(12):                      # eksport co ~5 s + ingest Tempo
        time.sleep(2.5)
        t = httpx2.get(f"{GRAFANA}/api/datasources/proxy/uid/tempo/api/traces/{trace_id}", auth=AUTH, timeout=10)
        if t.status_code == 200:
            spany = [s for b in t.json().get("batches", t.json().get("resourceSpans", []))
                     for ss in b.get("scopeSpans", b.get("instrumentationLibrarySpans", [])) for s in ss.get("spans", [])]
            if any(s["name"] == "llm.call" for s in spany):
                break
    nazwy = sorted({s["name"] for s in spany})
    oczekuj(spany, f"trace {trace_id} nie dotarł do Tempo w 30 s (czy app wysyła OTLP na :4368?)")
    oczekuj("llm.queue_wait" in nazwy, f"brak spanu llm.queue_wait w trace (są: {nazwy})")
    attrs = {a["key"] for s in spany for a in s.get("attributes", [])}
    oczekuj("llm.queue.wait_ms" in attrs, "brak atrybutu llm.queue.wait_ms na spanie żądania")
    czek = next(s for s in spany if s["name"] == "llm.queue_wait")
    rodzic_call = next((s.get("parentSpanId") for s in spany if s["name"] == "llm.call"), None)
    oczekuj(rodzic_call != czek.get("spanId"), "llm.call jest dzieckiem llm.queue_wait — czekanie ma być RODZEŃSTWEM")
    return f"trace {trace_id[:8]}…: spany {nazwy}"


def ex02():
    """Oba przebiegi k6 (model zamknięty i otwarty) w wyniki/, p99 otwartego > zamkniętego, 0 zgubionych iteracji."""
    z, o = plik_wyniku("ex02-zamkniety"), plik_wyniku("ex02-otwarty")
    oczekuj(z is not None, "brak wyniki/ex02-zamkniety.json — uruchom k6/zamkniety.js")
    oczekuj(o is not None, "brak wyniki/ex02-otwarty.json — uruchom k6/otwarty.js (najpierw uzupełnij scenariusz)")
    pz, po = metryka_k6(z, "http_req_duration", "p(99)"), metryka_k6(o, "http_req_duration", "p(99)")
    drop = metryka_k6(o, "dropped_iterations", "count") or 0
    oczekuj(pz and po, "brak http_req_duration p(99) w podsumowaniach")
    oczekuj(drop == 0, f"model otwarty zgubił {drop} iteracji (dropped_iterations) — za mało VU")
    oczekuj(po > 1.3 * pz, f"p99 otwarty {po / 1000:.2f} s nie jest wyraźnie > zamknięty {pz / 1000:.2f} s — "
                           "czy oba przebiegi miały tę samą nominalną intensywność blisko pojemności?")
    return f"p99 zamknięty {pz / 1000:.2f} s, otwarty {po / 1000:.2f} s, dropped=0"


def ex03():
    """Przebieg rampy (k6/rampa.js) zapisany: osiągnięte tempo i czasy po schodkach."""
    r = plik_wyniku("ex03-rampa")
    oczekuj(r is not None, "brak wyniki/ex03-rampa.json — uruchom k6/rampa.js")
    n = metryka_k6(r, "http_reqs", "count") or 0
    oczekuj(n >= 200, f"rampa ma tylko {n} żądań — puść pełną rampę")
    return f"rampa: {n} żądań, p99 {metryka_k6(r, 'http_req_duration', 'p(99)') / 1000:.2f} s"


def ex04():
    """Ruch otwarty 6/s na /classify przez 10 s: proces nadąża, a /diag/ping odpowiada od razu (pętla wolna)."""
    wymagaj_aplikacji()

    async def run():
        pingi: list = []
        stop = asyncio.Event()

        async def pinguj():
            async with httpx2.AsyncClient() as c:
                while not stop.is_set():
                    t0 = time.perf_counter()
                    try:
                        await c.get(APP + "/diag/ping", timeout=30)
                    except Exception:  # noqa: BLE001
                        pass
                    pingi.append(time.perf_counter() - t0)
                    await asyncio.sleep(0.1)
        tp = asyncio.create_task(pinguj())
        t0 = time.perf_counter()
        w = await _ruch(claims("classify", 60), rps=6, timeout=60)
        total = time.perf_counter() - t0
        stop.set()
        await tp
        return w, total, pingi
    w, total, pingi = asyncio.run(run())
    ok = sum(1 for x in w if x["status"] == 200)
    p99 = pct([x["t"] for x in w], 99)
    oczekuj(pct(pingi, 99) < 0.25, f"/diag/ping p99 {pct(pingi, 99):.2f} s (max {max(pingi):.1f} s) — pętla zdarzeń "
                                   f"zablokowana; /classify p99 {p99:.1f} s, ostatnia odpowiedź po {total:.0f} s")
    oczekuj(ok == len(w) and total < 15, f"/classify: {ok}/{len(w)} OK, ostatnia po {total:.0f} s (dopływ 10 s)")
    return f"/classify 6/s: p99 {p99:.2f} s, ostatnia po {total:.1f} s; /diag/ping p99 {pct(pingi, 99) * 1000:.0f} ms"


def ex05():
    """60 równoległych /letter (każde ~2.1 s u atrapy) kończy się jedną falą — bez czekania na wątek z puli (40)."""
    wymagaj_aplikacji()
    h = {"x-mock-ttft-ms": "2000", "x-mock-total-s": "0.1"}
    w = ruch(claims("letter", 60), headers=h, timeout=60)
    # po ćw. 12 pisma idą przez pulę slotów: to czekanie jest raportowane (Server-Timing), więc je odejmujemy.
    # Czekania na wątek anyio nic nie raportuje — zostaje w czasie i zdradza wadę.
    ts = [x["t"] - x["st"].get("czekanie", 0) for x in w if x["status"] == 200]
    oczekuj(len(ts) == 60, f"tylko {len(ts)}/60 odpowiedzi 200: {statusy(w)}")
    druga = sum(1 for t in ts if t > 1.5 * min(ts))
    oczekuj(max(ts) < 1.5 * min(ts), f"{druga} z 60 żądań czekało na drugą „falę\" (min {min(ts):.2f} s, max {max(ts):.2f} s)"
                                     " — handler zajmuje wątek puli anyio")
    return f"60× /letter: min {min(ts):.2f} s, max {max(ts):.2f} s (jedna fala)"


def ex06():
    """Ruch otwarty 20/s na /summary przez 10 s: czekanie na slot p99 < 0.5 s (pula dobrana do λ·W)."""
    wymagaj_aplikacji()
    w = ruch(claims("summary", 200), rps=20, timeout=120)
    cz = [x["st"].get("czekanie") for x in w if x["status"] == 200]
    llm = [x["st"].get("llm") for x in w if x["status"] == 200]
    oczekuj(len(cz) >= 190, f"tylko {len(cz)}/200 odpowiedzi 200: {statusy(w)}")
    oczekuj(pct(cz, 99) < 0.5, f"czekanie na slot p50 {pct(cz, 50):.1f} s / p99 {pct(cz, 99):.1f} s przy obsłudze "
                               f"LLM p50 {pct(llm, 50):.2f} s — za mało slotów (L = λ·W)")
    return f"20/s: czekanie p99 {pct(cz, 99) * 1000:.0f} ms, LLM p50 {pct(llm, 50):.2f} s"


def ex07():
    """Na :8062 działa gunicorn z UvicornWorker (aplikacja ASGI), 32 równoległe żądania w jednej fali."""
    try:
        h = httpx2.get(GUNICORN + "/health", timeout=5).json()
    except Exception as e:  # noqa: BLE001
        raise Fail(f"nic nie odpowiada na {GUNICORN} ({type(e).__name__}) — uruchom: gunicorn -c gunicorn.conf.py")
    oczekuj(h.get("serwer") == "gunicorn-uvicorn", f"/health na 8062 zgłasza serwer={h.get('serwer')!r} "
                                                   "(oczekiwany gunicorn-uvicorn: UvicornWorker + app.main)")
    hdr = {"x-mock-ttft-ms": "2000", "x-mock-total-s": "0.1"}
    s = random.randint(1, 15000)
    # 32 = sloty JEDNEGO procesu: gniazdo nie dzieli połączeń po równo (pytanie 3), więc przy 40 żądaniach
    # jeden proces dostawał czasem > 32 i część czekała na slot (smoke: 3 z 7 przebiegów) — sonda ma badać
    # model procesów, nie szczęście w podziale połączeń
    w = ruch([f"{GUNICORN}/claims/{s + i}/summary" for i in range(32)], headers=hdr, timeout=60)
    ts = [x["t"] for x in w if x["status"] == 200]
    oczekuj(len(ts) == 32, f"{len(ts)}/32 odpowiedzi 200: {statusy(w)}")
    oczekuj(max(ts) < 3.5, f"32 żądania po ~2.1 s: max {max(ts):.1f} s — żądania czekają na wolny worker")
    return f"gunicorn-uvicorn: 32× max {max(ts):.2f} s"


def ex08():
    """Profil `limity`: 90 żądań naraz → atrapa nie zwraca 429 (limiter po naszej stronie), wszystkie 200."""
    wymagaj_aplikacji()
    mock_reset()
    try:
        mock("/admin/profile/limity", "POST")
        a0 = mock_odp()
        w_toku_max = [0]

        async def probkuj_i_wyslij():
            async def probkuj():
                async with httpx2.AsyncClient() as c:
                    while True:
                        try:
                            k = (await c.get(APP + "/diag", timeout=5)).json()["kolejka"]["krotkie"]
                            w_toku_max[0] = max(w_toku_max[0], k["w_toku"])
                        except Exception:  # noqa: BLE001
                            pass
                        await asyncio.sleep(0.3)
            tp = asyncio.create_task(probkuj())
            r = await _ruch(claims("summary", 90), timeout=180)
            tp.cancel()
            return r
        w = asyncio.run(probkuj_i_wyslij())
        d = roznica(a0, mock_odp())
    finally:
        mock_reset()
    n429, n200 = d.get("429", 0), d.get("200", 0)
    oczekuj(w_toku_max[0] >= 16, f"sonda nie wysłała ruchu ponad limit dostawcy (max {w_toku_max[0]} wywołań naraz) — "
                                 "za mało slotów (ćw. 06)? Limiter tempa sprawdzamy dopiero przy pełnej puli. Jeśli przed chwilą był "
                                 "poprzedni przebieg, limiter aplikacji pamięta wyczerpany limit (120/min) — odczekaj minutę")
    ok = sum(1 for x in w if x["status"] == 200)
    # po ćw. 12 część fali 90 żądań dostaje NASZE 503 (kolejka pełna / budżet czekania) — to backpressure,
    # nie skutek limitów dostawcy; zależy od wyścigu przy starcie fali (smoke: 0–26 z 90)
    bp = sum(1 for x in w if x["status"] == 503 and (x["json"] or {}).get("blad") in ("kolejka_pelna", "czekanie_na_slot", "czekanie_na_limit"))
    oczekuj(n429 <= max(1, 0.01 * n200), f"atrapa zwróciła {n429}× 429 przy {n200}× 200 — brak limitera tempa; "
                                         f"aplikacja: {statusy(w)}")
    oczekuj(ok + bp == 90 and ok >= 45, f"aplikacja: {statusy(w)} (w tym odrzuconych przez backpressure: {bp})")
    return (f"90 żądań: 429 u dostawcy = {n429}, czekanie p99 {pct([x['st'].get('czekanie') for x in w], 99):.1f} s"
            + (f", {bp} × 503 z backpressure (ćw. 12)" if bp else ""))


def ex09():
    """Profil `przeciazenie` (moc 8 + kolejka 8), ruch 10/s przez 10 s: ≤ 1.5 próby HTTP na żądanie, ≥ 60% OK."""
    wymagaj_aplikacji()
    mock_reset()
    try:
        mock("/admin/profile/przeciazenie", "POST")
        a0 = mock_odp()
        w = ruch(claims("summary", 100), rps=10, timeout=120)
        time.sleep(1)
        d = roznica(a0, mock_odp())
    finally:
        mock_reset()
    proby = sum(v for k, v in d.items() if k.isdigit())
    r = proby / len(w)
    oczekuj(d.get("529", 0) > 0, f"sonda nie przeciążyła dostawcy (0 × 529, {statusy(w)}) — aplikacja wysyła za mało "
                                 "naraz; czy pula slotów jest już dobrana (ćw. 06)?")
    oczekuj(r <= 1.5, f"{proby} prób HTTP na {len(w)} żądań = ×{r:.2f} (529: {d.get('529', 0)}) — ponowienia "
                     "nakładają się (SDK × aplikacja) i wracają falą")
    ok = sum(1 for x in w if x["status"] == 200)
    oczekuj(ok >= 0.6 * len(w), f"mało prób (×{r:.2f}), ale udało się tylko {ok}/{len(w)} żądań: {statusy(w)} — "
                               "rezygnacja ze wszystkiego to nie naprawa")
    return f"×{r:.2f} prób na żądanie (529: {d.get('529', 0)}); klienci: {ok}/{len(w)} OK"


def ex10():
    """Zawieszony dostawca → szybkie 504 (timeout wg SLO), rozłączony klient → generacja przerwana, długie wywołanie, które przez
    70 s wysyła tylko pingi → 200, długie bez ponowień SDK."""
    wymagaj_aplikacji()
    mock_reset()
    kl = httpx2.get(APP + "/diag", timeout=5).json()["klienci"]["dlugie"]
    # c) (w tle) długie, żywe, ale ciche: `ping` co 15 s i ani jednego tokenu przez 70 s — dostawca działa, to nie awaria
    mock("/admin/config", "PATCH", {"early_start": True, "ping_interval_s": 15}, provider="a")
    wynik_ping: dict = {}

    def wywolaj_ping():
        try:
            wynik_ping["status"] = httpx2.post(f"{APP}/claims/2/analysis", timeout=100,
                                                headers={"x-mock-ttft-ms": "70000", "x-mock-total-s": "2"}).status_code
        except httpx2.TimeoutException:
            pass
    sonda_ping = threading.Thread(target=wywolaj_ping, daemon=True)
    if kl["max_retries"] == 0:       # inaczej d) i tak nie przejdzie, a ponowienia SDK zostawiłyby minuty pracy w tle
        sonda_ping.start()
    # a) krótkie: 60 s ciszy u dostawcy; aplikacja ma odpowiedzieć 504 w deadlinie krótkich (30 s, z fallbackiem
    #    na `b`, który też milczy) — zanim klient zrezygnuje (40 s)
    t0 = time.perf_counter()
    try:
        r = httpx2.post(f"{APP}/claims/{random.randint(1, 20000)}/summary", headers={"x-mock-ttft-ms": "60000"},
                        timeout=40)
        st, dt = r.status_code, time.perf_counter() - t0
    except httpx2.TimeoutException:
        st, dt = 0, time.perf_counter() - t0
    oczekuj(st == 504 and dt < 36, f"zawieszony dostawca: status {st or 'brak odpowiedzi'} po {dt:.0f} s — "
                                   "brak timeoutu odczytu / deadline'u dla krótkich")
    # b) długie: klient rozłącza się po 3 s — slot u dostawcy ma wrócić w ciągu kilku sekund
    time.sleep(1)
    g0 = mock("/admin/stats")["a"]["generating"]
    c0 = sum(v for k, v in mock_odp().items() if k.startswith("cancelled"))
    try:
        httpx2.post(f"{APP}/claims/1/analysis", headers={"x-mock-total-s": "60", "x-mock-ttft-ms": "500"}, timeout=3)
    except httpx2.TimeoutException:
        pass
    time.sleep(4)
    g1 = mock("/admin/stats")["a"]["generating"]
    c1 = sum(v for k, v in mock_odp().items() if k.startswith("cancelled"))
    oczekuj(g1 <= g0 and c1 > c0, f"4 s po rozłączeniu klienta atrapa wciąż generuje ({g1} w toku, porzuconych +{c1 - c0})"
                                 " — aplikacja nie anuluje wywołania")
    if sonda_ping.ident:
        sonda_ping.join()
    mock_reset()
    st_ping = wynik_ping.get("status", 0)
    oczekuj(st_ping == 200 or not sonda_ping.ident, f"długie wywołanie z pingami i 70 s bez tokenu: status {st_ping or 'brak odpowiedzi'} — timeout odczytu "
                           "liczy się do całej odpowiedzi, zamiast mierzyć ciszę (długie wywołania strumieniem)")
    # d) długie nie są ponawiane przez SDK (konfiguracja z /diag) — przy 60–300 s ponowienie = koszt ×2–3
    oczekuj(kl["max_retries"] == 0, f"klient długich: max_retries={kl['max_retries']} (timeout {kl['timeout']}) — "
                                    "każdy timeout = kolejna wielominutowa generacja")
    info = ""
    p = os.path.join(REPO, "wyniki", "ex10-dlugie-przebieg.json")
    if os.path.exists(p):
        info = f"; ostatni przebieg minutowy: {json.load(open(p)).get('atrapa_przyrost', {}).get('a')}"
    return f"504 po {dt:.1f} s; rozłączenie → generacja przerwana; długie max_retries=0{info}"


def ex11():
    """Dostawca `a` zawieszony (30 s TTFT), 2/s × 40 s: wyłącznik otwiera się (mediana < 12 s, do `a` < 60% żądań, wszystkie
    obsłużone), a po powrocie `a` ruch do niego wraca — także gdy próbkę w stanie półotwartym anulował jej klient."""
    wymagaj_aplikacji()
    mock_reset()
    try:
        mock("/admin/config", "PATCH", {"ttft_median_ms": 30000, "ttft_sigma": 0}, provider="a")
        a0 = mock_odp("a")
        w = ruch(claims("summary", 80), rps=2, timeout=90)
        time.sleep(1)
        da = roznica(a0, mock_odp("a"))
        # `a` wciąż wisi: szukamy próbki półotwartej (jedynego żądania, które czeka) i porzucamy ją po 4 s
        url, t_end, probka_anulowana = f"{APP}/claims/7/summary", time.time() + 45, False
        while time.time() < t_end and not probka_anulowana:
            try:
                httpx2.post(url, timeout=4)
                time.sleep(1)
            except httpx2.TimeoutException:
                probka_anulowana = True
    finally:
        mock_reset()
    wrocil, t_end = False, time.time() + 40
    while time.time() < t_end and not wrocil:             # `a` znów działa: następna próbka ma zamknąć wyłącznik
        try:
            r = httpx2.post(url, timeout=30)
            wrocil = r.status_code == 200 and r.json().get("dostawca") == "a"
        except httpx2.TimeoutException:
            pass
        if not wrocil:
            time.sleep(1)
    do_a = sum(da.values())
    ok = sum(1 for x in w if x["status"] == 200)
    p50 = pct([x["t"] for x in w], 50)
    oczekuj(p50 < 12 and do_a < 0.6 * len(w), f"mediana {p50:.1f} s, do `a` poszło {do_a}/{len(w)} — każde żądanie "
                                                   "płaci timeout `a` przed `b` (brak wyłącznika)")
    oczekuj(ok >= 0.95 * len(w), f"tylko {ok}/{len(w)} OK, choć `b` był zdrowy: {statusy(w)}")
    oczekuj(wrocil, f"40 s po powrocie `a` wszystko nadal idzie do `b` (próbka {'' if probka_anulowana else 'nie '}"
                 "została anulowana przez klienta) — czy wyłącznik oddaje miejsce próbki także przy CancelledError?")
    return f"mediana {p50:.2f} s, do `a`: {do_a}/{len(w)}; po awarii ruch wrócił do `a`"


def ex12():
    """30 długich (15 s) zajmuje swoją pulę; nadmiar długich dostaje szybkie 503; krótkie czekają < 1 s —
    także gdy długie czeka w limiterze na tokeny; seria pism nie omija slotów."""
    wymagaj_aplikacji()

    async def run():
        limity = httpx2.Limits(max_connections=500, max_keepalive_connections=500)
        async with httpx2.AsyncClient(limits=limity) as c:
            h = {"x-mock-total-s": "15", "x-mock-ttft-ms": "500"}
            dlugie = [asyncio.create_task(_jedno(c, "POST", u, h, 20)) for u in claims("analysis", 30)]
            await asyncio.sleep(2.5)
            krotkie = await asyncio.gather(*(_jedno(c, "POST", u, {}, 20) for u in claims("summary", 20)))
            gotowe = [d.result() for d in dlugie if d.done()]
            for d in dlugie:
                d.cancel()
            await asyncio.gather(*dlugie, return_exceptions=True)
            return krotkie, gotowe
    krotkie, odrzucone_szybko = asyncio.run(run())
    cz = [x["st"].get("czekanie") for x in krotkie if x["status"] == 200]
    n503 = sum(1 for x in odrzucone_szybko if x["status"] == 503 and x["t"] < 0.5)
    czek = f"czekanie p99 {pct(cz, 99):.1f} s" if cz else "żadne nie dostało odpowiedzi w 20 s (status 0 = timeout klienta)"
    oczekuj(len(cz) == 20 and pct(cz, 99) < 1.0,
           f"krótkie przy 30 długich: {statusy(krotkie)}, {czek} — długie blokują wspólną pulę")
    # boczne drzwi: seria pism ma stanąć w tej samej kolejce co streszczenia
    wymagaj_aplikacji()

    async def pisma():
        async with httpx2.AsyncClient(limits=httpx2.Limits(max_connections=200)) as c:
            t = [asyncio.create_task(_jedno(c, "POST", u, {"x-mock-ttft-ms": "2000", "x-mock-total-s": "0.1"}, 30))
                 for u in claims("letter", 100)]
            await asyncio.sleep(1.2)
            st = (await c.get(MOCK + "/admin/stats")).json()
            await asyncio.gather(*t)
            return sum(st[p]["generating"] + st[p]["waiting"] for p in "ab")
    n_pism = asyncio.run(pisma())
    oczekuj(n_pism <= 40, f"100 pism naraz → {n_pism} wywołań u dostawcy: /letter omija sloty, limit kolejki "
                            "i anulowanie (woła klienta bezpośrednio, a nie przez obsluga.wykonaj)")
    oczekuj(n503 > 0, "nadmiar długich nie dostał szybkiego 503 — kolejka bez limitu / bez budżetu czekania")
    # druga kolejka: limiter. 6000 tokenów/min: pierwsze długie bierze 4000, drugie czeka ~20 s na swoje,
    # a dla krótkiego (200) tokenów jest dość
    wymagaj_aplikacji()

    async def kolejka_limitera():
        async with httpx2.AsyncClient() as c:
            await _jedno(c, "POST", claims("summary", 1)[0], {}, 20)          # aplikacja poznaje limit z nagłówków
            h = {"x-mock-total-s": "3", "x-mock-ttft-ms": "200"}
            dlugie = [asyncio.create_task(_jedno(c, "POST", u, h, 6)) for u in claims("analysis", 2)]
            await asyncio.sleep(1)
            krotkie = await _jedno(c, "POST", claims("summary", 1)[0], {}, 20)
            await asyncio.gather(*dlugie)
            return krotkie
    try:
        mock("/admin/config", "PATCH", {"otpm": 6000}, provider="a")
        s = asyncio.run(kolejka_limitera())
    finally:
        mock_reset()
        ruch(claims("summary", 1), timeout=20)                           # aplikacja dowiaduje się, że limitu już nie ma
    oczekuj(s["status"] == 200 and s["st"].get("czekanie", 99) < 1.0,
           f"krótkie przy dostępnych tokenach: status {s['status']}, {s['t']:.1f} s — stoi w kolejce limitera za "
           "długim (jedno FIFO dla obu klas)")
    info = ""
    p = os.path.join(REPO, "wyniki", "ex12-mieszany.json")
    if os.path.exists(p):
        k = json.load(open(p))
        info = f"; ostatni przebieg mieszany: czekanie krótkich p99 {metryka_k6(k, 'app_czekanie_krotkie', 'p(99)')} ms"
    return f"krótkie czekanie p99 {pct(cz, 99) * 1000:.0f} ms; długich odrzuconych szybko: {n503}{info}"


def ex13():
    """Strumień SSE: pierwszy fragment u klienta po < 30% czasu całej odpowiedzi, a każdy strumień jest kompletny."""
    wymagaj_aplikacji()

    async def run():
        async with httpx2.AsyncClient() as c:
            async def jedno(n):
                t0 = time.perf_counter()
                pierwszy, body = None, b""
                async with c.stream("POST", f"{APP}/claims/{n}/reply/stream", timeout=60) as r:
                    async for ch in r.aiter_bytes():
                        body += ch
                        if pierwszy is None and b"event: delta" in body:
                            pierwszy = time.perf_counter() - t0
                komplet = b"event: koniec" in body and b"event: blad" not in body
                return pierwszy, time.perf_counter() - t0, komplet
            return await asyncio.gather(*(jedno(random.randint(1, 20000)) for _ in range(5)))
    try:
        w = asyncio.run(run())
    except httpx2.TimeoutException:
        raise Fail("strumień nie wysłał nic przez 60 s (brak slotu albo zawieszony dostawca)") from None
    oczekuj(all(a is not None for a, _, _ in w), "część strumieni nie zawierała zdarzenia delta")
    n_kompletnych = sum(1 for *_, c in w if c)
    oczekuj(n_kompletnych == len(w), f"tylko {n_kompletnych}/{len(w)} strumieni doszło do `event: koniec` bez `event: blad` — "
                                 "szybki pierwszy fragment zepsutej odpowiedzi to nie sukces")
    w = [(a, b) for a, b, _ in w]
    r = pct([a / b for a, b in w if a], 50)
    oczekuj(r < 0.3, f"pierwszy fragment po {pct([a for a, _ in w], 50):.2f} s przy całości {pct([b for _, b in w], 50):.2f} s"
                    f" ({r:.0%}) — odpowiedź buforowana przed wysłaniem")
    return f"TTFT klienta {pct([a for a, _ in w], 50):.2f} s / całość {pct([b for _, b in w], 50):.2f} s, kompletnych {n_kompletnych}/{len(w)}"


def ex14():
    """Metryki kolejki (lag, wiek najstarszego) w :8063; 60 zadań przy `przeciazenie` — zaległość WIDOCZNA, 0 błędów."""
    wymagaj_aplikacji()
    try:
        tekst = httpx2.get(WORKER_METRICS, timeout=5).text
    except Exception as e:  # noqa: BLE001
        raise Fail(f"brak {WORKER_METRICS} ({type(e).__name__}) — uruchom: python -m app.kolejka_metryki")
    for nazwa in ("kolejka_lag", "kolejka_wiek_najstarszego_s"):
        oczekuj(f"\n{nazwa} " in "\n" + tekst, f"brak metryki {nazwa} w {WORKER_METRICS}")
    mock_reset()
    try:
        mock("/admin/profile/przeciazenie", "POST")
        ids = [httpx2.post(f"{APP}/claims/{i}/summary/async", timeout=10).json()["zadanie"] for i in range(1, 61)]
        stany: dict = {}
        lag_max = 0.0
        t_end = time.time() + 120
        while time.time() < t_end:
            for linia in httpx2.get(WORKER_METRICS, timeout=5).text.splitlines():
                if linia.startswith("kolejka_lag "):
                    lag_max = max(lag_max, float(linia.split()[1]))
            stany = {}
            for t in ids:
                s = httpx2.get(f"{APP}/jobs/{t}", timeout=10).json()["stan"]
                stany[s] = stany.get(s, 0) + 1
            if stany.get("czeka_lub_w_toku", 0) == 0:
                break
            time.sleep(1.5)
    finally:
        mock_reset()
    oczekuj(stany.get("czeka_lub_w_toku", 0) == 0, f"po 120 s: {stany} — czy worker działa? (taskiq worker app.zadania:broker)")
    oczekuj(stany.get("blad", 0) == 0, f"zadania: {stany} — współbieżność workera > moc dostawcy (529)")
    oczekuj(lag_max > 0, "60 zadań naraz, a kolejka_lag cały czas = 0 — prefetch chowa zaległość w workerze")
    return f"60 zadań: {stany}, kolejka_lag max {lag_max:.0f}"


def ex15():
    """50 równoczesnych identycznych pytań FAQ (nowy klucz) → dokładnie 1 wywołanie LLM; odejście pierwszego klienta nikomu nie szkodzi."""
    wymagaj_aplikacji()
    q = f"czy polisa obejmuje szkody od zalania {uuid.uuid4().hex[:8]}"
    a0, b0 = mock_odp("a"), mock_odp("b")      # oba: po ćw. 11 ruch może iść do `b` (wyłącznik otwarty)
    w = ruch([f"{APP}/faq?q={q}"] * 50, metoda="GET", timeout=60)
    n = roznica(a0, mock_odp("a")).get("200", 0) + roznica(b0, mock_odp("b")).get("200", 0)
    # najpierw liczba wywołań LLM (objaw W10), statusy obok — przy innych wadach (np. mało slotów → 503)
    # sam rozkład statusów wskazywałby na nie, a nie na stampede
    oczekuj(n == 1, f"{n} wywołań LLM dla 50 identycznych pytań — cache stampede (brak single-flight); "
                    f"odpowiedzi: {statusy(w)}")
    oczekuj(all(x["status"] == 200 for x in w), f"1 wywołanie LLM, ale nie wszyscy dostali odpowiedź: {statusy(w)}")
    # pierwszy klient rezygnuje po 1.5 s z 4-sekundowego obliczenia; 20 innych dalej czeka na ten sam klucz
    u = f"{APP}/faq?q=czy grad jest objety ochrona {uuid.uuid4().hex[:8]}"

    async def pierwszy_odchodzi():
        async with httpx2.AsyncClient() as c:
            h = {"x-mock-ttft-ms": "3500", "x-mock-total-s": "0.5"}
            pierwszy = asyncio.create_task(_jedno(c, "GET", u, h, 1.5))
            await asyncio.sleep(0.5)
            reszta = await asyncio.gather(*(_jedno(c, "GET", u, h, 30) for _ in range(20)))
            await pierwszy
            return reszta
    a0, b0 = mock_odp("a"), mock_odp("b")
    reszta = asyncio.run(pierwszy_odchodzi())
    n = roznica(a0, mock_odp("a")).get("200", 0) + roznica(b0, mock_odp("b")).get("200", 0)
    oczekuj(all(x["status"] == 200 for x in reszta) and n == 1,
           f"pierwszy klient odszedł, a 20 pozostałych dostało {statusy(reszta)} przy {n} zakończonych wywołaniach LLM — wspólne obliczenie "
           "należy do pierwszego żądania (jego rozłączenie anuluje pracę wszystkich)")
    return "50 pytań → 1 wywołanie LLM; pierwszy klient odszedł → pozostali i tak dostali odpowiedź"


def ex16():
    """Kilka wywołań LLM, jeden budżet: niezależne kroki równolegle, wolny krok opcjonalny → częściowa odpowiedź na czas,
    wolny krok wymagany → szybkie 504 bez zmarnowanej generacji odpowiedzi."""
    wymagaj_aplikacji()
    mock_reset()
    h = {"x-mock-ttft-ms": "1500", "x-mock-total-s": "0.1"}                   # każdy krok 1.6 s: 3 po kolei = 4.8, 2 poziomy = 3.2
    w = ruch(claims("case", 5), headers=h, timeout=40)
    ok = [x for x in w if x["status"] == 200 and x["json"].get("odpowiedz") and x["json"].get("streszczenie") and x["json"].get("kategoria")]
    oczekuj(len(ok) == len(w), f"zdrowy dostawca: tylko {len(ok)}/{len(w)} pełnych odpowiedzi: {statusy(w)}")
    t = pct([x["t"] for x in w], 50)
    oczekuj(t < 4.2, f"trzy kroki po 1.6 s trwają {t:.1f} s — klasyfikacja i streszczenie nie zależą od siebie, "
                    "a idą jedno po drugim")
    x = ruch([u + "?wolny=klasyfikacja&wolny_s=20" for u in claims("case", 1)], timeout=70)[0]
    oczekuj(x["status"] == 200 and x["t"] < 8 and x["json"].get("odpowiedz") and x["json"].get("kategoria") is None and x["json"].get("czesciowa"),
           f"wolny krok OPCJONALNY: status {x['status']} po {x['t']:.1f} s — oczekiwana częściowa odpowiedź w budżecie 8 s")
    g0 = mock("/admin/stats")["a"]["responses"].get("200", 0)
    x = ruch([u + "?wolny=streszczenie&wolny_s=20" for u in claims("case", 1)], timeout=70)[0]
    oczekuj(x["status"] == 504 and x["t"] < 9, f"wolny krok WYMAGANY: status {x['status']} po {x['t']:.1f} s — "
                                              "oczekiwane 504 w budżecie (jeden deadline na całe żądanie)")
    time.sleep(2)
    st = mock("/admin/stats")
    oczekuj(st["a"]["generating"] + st["b"]["generating"] == 0, "2 s po 504 dostawca wciąż generuje — kroki przeżywają żądanie")
    oczekuj(st["a"]["responses"].get("200", 0) - g0 <= 1, "po porażce streszczenia i tak wygenerowano odpowiedź")
    return f"3 kroki w {t:.1f} s; wolny krok opcjonalny → częściowa odpowiedź; wolny krok wymagany → 504 po {x['t']:.1f} s, nic nie zostało w toku"


def ex16b():
    """Opcjonalne: wsad — pojedyncza prośba < 1.2 s (okno nie dominuje), przy 30 równoległych wsad > 1 i
    ≤ 32, każdy dostaje odpowiedź o SWOIM zgłoszeniu."""
    wymagaj_aplikacji()
    pojedyncze = [ruch(claims("priority", 1), timeout=30)[0] for _ in range(3)]
    poj = [x["t"] for x in pojedyncze]
    w = ruch(claims("priority", 30, start=101), timeout=60)
    oczekuj(all(x["status"] == 200 for x in pojedyncze + w), f"nie wszyscy dostali odpowiedź: {statusy(pojedyncze + w)}")
    ids = [int(x["json"]["zgloszenie"].rsplit("/", 1)[1]) for x in w]
    oczekuj(ids == list(range(101, 131)), "odpowiedzi przypisane do złych zgłoszeń")
    rozm = [x["json"]["rozmiar_wsadu"] for x in w if x["status"] == 200 and x["json"]]
    oczekuj(pct(poj, 50) < 1.2, f"pojedyncza prośba czeka {pct(poj, 50):.2f} s — okno wsadu dominuje latencję")
    oczekuj(rozm and 1 < max(rozm) <= 32, f"rozmiary wsadów przy 30 równoległych: max {max(rozm) if rozm else None}")
    return f"pojedyncza {pct(poj, 50):.2f} s; wsad max {max(rozm)}"


def ex17():
    """Pomiar kalibracyjny zapisany z surowymi próbkami (scripts/porownaj_z_claude.py); sekcja claude opcjonalna."""
    r = plik_wyniku("ex17-porownanie")
    oczekuj(r is not None, "brak wyniki/ex17-porownanie.json — uruchom: python scripts/porownaj_z_claude.py --tylko-atrapa (za darmo)")
    zad = (r.get("atrapa") or {}).get("zadania") or {}
    oczekuj(zad and all(t.get("probki") for t in zad.values()), "brak surowych próbek zadań w sekcji atrapa — uruchom skrypt ponownie")
    if "claude" not in r:
        n = {k: len(t["probki"]) for k, t in zad.items()}
        return f"część lokalna gotowa (próbki: {n}); płatna sekcja claude jest opcjonalna"
    return f"TTFT p50: claude {r['claude'].get('ttft_p50_s')} s, atrapa {r['atrapa'].get('ttft_p50_s')} s"


# Finał: incydent przywraca te wady; „done" = wszystkie usunięte (te same sondy co w ćwiczeniach).
FINAL = {"W3": ex06, "W9": ex13, "W10": ex15, "W16": ex10}   # = incydent.sh final (W3 jako LLM_SLOTY=4)


def ex18():
    """Finał: wszystkie wady incydentu usunięte (sondy ćw. 06, 13, 15, 10)."""
    wyn, zle = [], []
    for w, f in FINAL.items():
        try:
            f()
            wyn.append(f"{w} ✓")
        except Fail as e:
            zle.append(f"{w}: {e}")
        except Exception as e:  # noqa: BLE001
            zle.append(f"{w}: błąd sondy {type(e).__name__}")
    oczekuj(not zle, " | ".join(zle))
    return ", ".join(wyn)


CWICZENIA = {f"{i:02d}": globals()[f"ex{i:02d}"] for i in range(1, 19)}
OPCJONALNE = {"16b": ex16b}          # poza --all: python check.py ex16b


def main() -> int:
    args = sys.argv[1:]
    if not args or args == ["-h"] or args == ["--help"]:
        print(__doc__)
        return 0
    wybrane = list(CWICZENIA) if "--all" in args else []
    wybrane += [a.lower().removeprefix("ex").zfill(2) for a in args if a != "--all"]
    zle = 0
    for nr in wybrane:
        f = CWICZENIA.get(nr) or OPCJONALNE.get(nr)
        if f is None:
            print(f"?? nieznane ćwiczenie {nr}")
            zle += 1
            continue
        t0 = time.perf_counter()
        try:
            msg = f()
            print(f"PASS ex{nr}  {msg}  [{time.perf_counter() - t0:.0f} s]", flush=True)
        except Skip as e:
            print(f"SKIP ex{nr}  {e}", flush=True)
        except Fail as e:
            zle += 1
            print(f"FAIL ex{nr}  {e}  [{time.perf_counter() - t0:.0f} s]", flush=True)
        except Exception as e:  # noqa: BLE001 — błąd sondy = FAIL jednego ćwiczenia, nie koniec --all
            zle += 1
            print(f"FAIL ex{nr}  błąd sondy: {type(e).__name__}: {str(e)[:200]}", flush=True)
    return 1 if zle else 0


if __name__ == "__main__":
    sys.exit(main())
