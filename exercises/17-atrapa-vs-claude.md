# Ćwiczenie 17: Atrapa vs prawdziwy Claude — kalibracja modelu pojemności

> Czas: ~30 min. Klucz nie jest potrzebny: kurs zawiera prawdziwą próbkę 24 wywołań. **Własny pomiar na prawdziwym Claude
> jest opcjonalny** i wymaga `ANTHROPIC_API_KEY`; 8 × 3 zadania na `claude-haiku-5-5` kosztują ≈ **$0.005**.

> Blok V. Czytanka `14a-kolejki-zadan-cache-batching.md`; `00-teoria.md` — część o specyfice LLM (TTFT, tokeny,
> minuty, limity, koszt).

## Cel
Cały kurs stoi na atrapie: powtarzalnej, z kontrolowanymi limitami i opóźnieniami. Wnioski o pojemności
(ile slotów, jaki budżet czekania, jakie timeouty) są tyle warte, ile zgodność atrapy z rzeczywistością.
Mierzysz ten sam zestaw zadań na atrapie i na prawdziwym API, porównujesz rozkład TTFT, czasu całkowitego,
tempa tokenów i nagłówki limitów — i sprawdzasz, czy liczby z ćw. 3 i 6 trzeba przeliczyć.

## Teoria w pigułce
- **Model pojemności** — L = λ·W obowiązuje dla **średnich**: do liczenia slotów wstawiasz średni czas obsługi.
  Rozrzut (percentyle) służy do czego innego: zapasu slotów, timeoutów i SLO. Pułapka: „λ × p99” to nie liczba
  slotów, tylko nieuzasadniony zapas.
- **Osiem próbek** — p90 z ośmiu pomiarów to prawie największy z nich, a „p99” nie istnieje. Przy małej próbie patrz na
  każdy punkt, podawaj n i wyciągaj ostrożne wnioski: średnia i rząd wielkości tak, ogon nie.
- **Atrapa** daje rozkład log-normalny TTFT i stałe tempo tokenów; prawdziwe API ma własny ogon, zmienność w ciągu dnia
  i limity konta. **Mechanizmy** przenoszą się 1:1 (kolejki, sloty, timeouty, anulowanie), **liczby** trzeba skalibrować.
- **Nagłówki `anthropic-ratelimit-*`** — atrapa wystawia te same nazwy (ćw. 8), więc limiter działa tak samo; wartości
  zależą od konta.
- Pułapka: porównanie sekwencyjne mierzy W, a nie zachowanie pod obciążeniem — tego na prawdziwym API nie testujesz
  (koszt, limity konta, wpływ na innych użytkowników).

## Kroki
1. Atrapa (za darmo, zawsze możliwe):
   ```bash
   python scripts/porownaj_z_claude.py --tylko-atrapa
   ```
   8 sekwencyjnych wywołań strumieniem na każde z trzech zadań (klasyfikacja max 16 tokenów, streszczenie 200,
   odpowiedź 700) → `wyniki/ex17-porownanie.json`; każde zadanie ma surowe `probki`, średnią, p50 i p90.
2. **Hipoteza (zapisz):** TTFT na prawdziwym Claude — wyższe czy niższe? A tempo tokenów? W którym zadaniu średni czas
   całkowity będzie najbardziej odbiegał od atrapy?
3. Prawdziwy pomiar — jest w kursie, więc nie potrzebujesz klucza:
   `exercises/data/ex17_probka_claude.json` (`claude-haiku-5-5`, 2026-10-31, 24 wywołania, te same zadania). Najpierw
   spójrz na punkty:
   ```bash
   python - <<'E'
   import json, statistics as st
   src = {"claude": json.load(open("exercises/data/ex17_probka_claude.json"))["zadania"],
          "atrapa": json.load(open("wyniki/ex17-porownanie.json"))["atrapa"]["zadania"]}
   for nazwa, zadania in src.items():
       for zadanie, z in zadania.items():
           calosc = sorted(p["calosc_s"] for p in z["probki"])
           print(f"{nazwa:7s}{zadanie:15s} n={len(calosc)} średnia={st.fmean(calosc):.2f}  ", *[f"{x:.2f}" for x in calosc])
   E
   ```
   Próbka Claude:

   | Zadanie | TTFT mediana / max | całość: średnia | całość: mediana / max | tok/s mediana |
   |---|---|---|---|---|
   | klasyfikacja (4 tokeny) | 0.72 / 0.87 s | 0.72 s | 0.72 / 0.87 s | — (za krótko) |
   | streszczenie (200) | 0.52 / 1.16 s | **1.34 s** | 1.23 / 1.80 s | 301 |
   | odpowiedź (700) | 0.48 / 0.77 s | **3.62 s** | 3.62 / 4.03 s | 225 |

   Dla streszczenia średnia jest o 9% wyższa od mediany: dwa wolne wywołania na osiem. Tak wygląda rozkład skośny
   w prawo — i dlatego L = λ·W z medianą daje za mało slotów.
4. **Rachunek:** ile slotów potrzebuje ruch 20/s dla streszczeń, a ile dla odpowiedzi po 700 tokenów — ze średnią z atrapy
   i z Claude? Czy 32 sloty z ćw. 6 wystarczą? Jaki zapas dodajesz i na czym go opierasz, skoro próba jest za mała na p99?
5. **Kalibracja bez klucza.** Upodobnij atrapę do próbki i zmierz ją jeszcze raz:
   ```bash
   curl -s -X PATCH '127.0.0.1:8061/admin/config?provider=a' -H 'content-type: application/json' \
     -d '{"ttft_median_ms": 565, "ttft_sigma": 0.24, "tokens_per_s": 240}'
   python scripts/porownaj_z_claude.py --tylko-atrapa
   ```
   565 ms = mediana TTFT wszystkich 24 próbek, 0.24 = odchylenie standardowe ln(TTFT), 240 tok/s — kompromis między
   301 a 225. Porównaj średnie dla zadań jeszcze raz. U mnie:

   | średni czas całkowity | atrapa, domyślnie | atrapa po kalibracji | Claude |
   |---|---|---|---|
   | klasyfikacja | 0.55 s | 0.65 s | 0.72 s |
   | streszczenie | 1.08 s | 1.20 s | 1.34 s |
   | odpowiedź | 2.75 s | **2.92 s** | **3.62 s** |

   Zanim obwinisz tempo, spójrz na `tok_wy` w próbkach: Claude za każdym razem napisał pełne 700 tokenów, a atrapa
   losuje długość każdej odpowiedzi (`max_tokens` to tylko sufit).

   Które zadanie nadal nie pasuje i dlaczego jedna para (TTFT, tempo) nie dopasuje się do wszystkich trzech? Którą z Twoich
   decyzji z kursu zmieniłaby ta różnica, a której nie?
6. **(Opcjonalnie, koszt ≈ $0.005)** Własny pomiar, z kluczem tylko w bieżącej powłoce, nigdy w repo:
   ```bash
   read -s ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
   python scripts/porownaj_z_claude.py
   unset ANTHROPIC_API_KEY
   ```
   Wynik dostaje sekcję `claude` (+ `koszt_usd`; późniejszy przebieg `--tylko-atrapa` jej nie kasuje). Porównaj ją z próbką
   z kursu: inny dzień, inna sieć, inne konto. U mnie konto miało RPM 13 000, ITPM 10 M, OTPM 2 M — przy ruchu z kursu 429
   jest tam praktycznie nieosiągalne; dlatego limity ćwiczysz na atrapie.
7. `curl -s -X POST 127.0.0.1:8061/admin/reset` i `python check.py ex17` — sprawdza, że jest lokalny pomiar z surowymi
   próbkami; część płatna nie jest wymagana.

## Kryteria „done”
- [ ] Masz `wyniki/ex17-porownanie.json` z surowymi próbkami i tabelę średnich: atrapa vs Claude.
- [ ] Liczba slotów dla streszczeń i odpowiedzi policzona ze **średniej**, z uzasadnionym zapasem.
- [ ] Umiesz powiedzieć, które liczby z kursu wymagają przeliczenia dla prawdziwego API, a które mechanizmy nie.
- [ ] `python check.py ex17` przechodzi.

## Pytania kontrolne
1. Dlaczego porównanie robisz sekwencyjnie, a nie k6 z 20/s na prawdziwe API?
2. TTFT Claude ma max 1.16 s przy medianie 0.52 s. Na którą wartość ustawisz read timeout krótkich (ćw. 10) i dlaczego nie na 1.2 s?
3. Atrapa ma 250 tok/s, Claude 225–301. Jak ta różnica przekłada się na liczbę slotów dla odpowiedzi 700 tokenów?

Odpowiedzi: `solutions/pytania_odpowiedzi.md`.

## ★ Bonus (opcjonalnie)
Ustaw atrapę jak w kroku 5 i powtórz ćw. 3 (rampa). Czy kolano krzywej przesunęło się tak, jak przewiduje Little?

---
Utknąłeś? `solutions/hints/ex17_hint1.md` → `hint2` → `hint3`. W tym ćwiczeniu nie ma kodu do skopiowania.
