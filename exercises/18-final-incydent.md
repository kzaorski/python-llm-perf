# Ćwiczenie 18: Finał — incydent „w poniedziałek rano wszystko zwolniło”

> Czas: ~2 h 15 min: ruch 4 min + opróżnianie do ~2.5 min (2–3 przebiegi), diagnoza i raport ~60 min, naprawa i dowód
> ~30 min, zadanie na transfer ~20 min. Możesz podzielić pracę po kroku 5.

> Blok V — zamknięcie kursu. Przed startem przejrzyj `00-teoria.md` „RED i USE dla tej aplikacji” oraz notatki z mini-incydentów.

## Cel
Po wdrożeniu „drobnych poprawek konfiguracji i porządków w kodzie” asystent biura szkód działa źle na wielu frontach
naraz. Masz dyżur. Diagnozujesz incydent **bez czytania kodu**, z telemetrii samej aplikacji, naprawiasz go, dowodzisz
tego tym samym ruchem i decydujesz: wdrażamy naprawę czy wracamy do poprzedniej wersji. W incydencie jest kilka niezależnych
usterek; ile — nie wiesz, tak jak w prawdziwym życiu.

Kontrakt z klientami (wszystkie odsetki liczone od żądań **wysłanych**):

| Endpoint | Kontrakt | Metryka k6 |
|---|---|---|
| streszczenia, 8/s | ≥ 95% z 200 w ciągu 3 s | `kontrakt_streszczenia` |
| FAQ, 5/s | ≥ 95% z 200 w ciągu 3 s | `kontrakt_faq` |
| odpowiedzi strumieniem, 1/s | ≥ 95% w całości w ciągu 8 s, a klient **widzi tekst w ciągu 2 s** | `kontrakt_strumien` + pomiar u klienta |
| analizy, 6/min | klient odchodzi po 30 s; po jego odejściu nie może zostać żadna praca | — |

## Teoria w pigułce
- **Kilka wad naraz** — objawy się nakładają: jedna wada może rozszerzyć skutki innej, a wspólny objaw (wolne odpowiedzi,
  503) ma wiele możliwych przyczyn. Szukaj sygnału **specyficznego** dla mechanizmu, nie ogólnego „p99 wysoko”.
- **Metoda** — RED per endpoint (kto cierpi i jak) → USE zasobów (co jest pełne, co stoi bezczynnie, choć nie powinno) →
  trace'y konkretnych żądań (gdzie ucieka czas) → hipoteza → jeden celowany test, który mógłby ją **obalić**.
- **Raport przed sondami** — gotowa sonda nazywa przyczynę za Ciebie, a na produkcji takiej sondy nie ma. Dlatego najpierw
  napisz raport z telemetrii; sondy i statystyki atrapy przychodzą potem, jako klucz odpowiedzi.
- **Po ruchu** — to, co dzieje się po końcu dopływu, jest osobnym źródłem dowodów (ćw. 10, 12).
- Pułapka pomiaru: `bledy_generatora` w k6 = sieć Docker Desktop (`dial: i/o timeout`), nie aplikacja; są wyłączone z
  odsetków kontraktu. Analizy w tym ruchu celowo rezygnują po 30 s.

## Kroki
1. Zatrzymaj własną aplikację (Ctrl+C) i worker kolejki, jeśli działa. Start incydentu:
   ```bash
   ./incydent.sh start final
   curl -s 127.0.0.1:8060/health
   ```
2. **Hipoteza wstępna:** z opisu („drobne poprawki konfiguracji i porządki w kodzie”) zapisz trzy rzeczy, które sprawdzisz
   najpierw, i metrykę dla każdej.
3. Ruch incydentu (model otwarty, 4 min + do 2.5 min opróżniania):
   ```bash
   ./incydent.sh ruch incydent-przed
   ```
   W trakcie otwórz dashboard „LLM perf — przegląd” (wiersze 1–4; wiersz 5, stronę dostawcy, zostaw na razie zwinięty) i
   notuj obserwacje z godziną. Patrz też na minuty po końcu dopływu.
4. **Diagnoza.** Masz: Grafanę (dashboard, Explore: Prometheus i Tempo), `/diag`, nagłówek `Server-Timing` i własne żądania
   `curl` w roli klienta. Nie masz: kodu incydentu, `check.py`, `/admin/stats` atrapy. Dla każdego objawu zejdź po łańcuchu:
   który endpoint → gdzie w jego czasie → który zasób → jaki mechanizm.
5. **Raport — zanim pójdziesz dalej** (plik tekstowy). Dla każdej usterki: objaw → ślad (zapytanie + liczba, trace) →
   przyczyna (mechanizm, nie nazwa pliku) → co jeszcze mogło dać ten sam objaw i dlaczego to nie to → naprawa. Do tego:
   - co najmniej dwóch podejrzanych, których **wykluczasz** liczbą;
   - jedna para usterek, które się wzmacniają;
   - kolejność napraw: przed szczytem o 10:00 zdążysz zrobić **dwie** — które, licząc klientów, których dotyczą?
6. **Sprawdź raport.** Teraz `python check.py ex18` (sondy ćwiczeń, liczba przy każdej niezaliczonej) i wiersz 5 dashboardu.
   Czego nie zauważyłeś/aś i który sygnał powinien był Cię tam zaprowadzić? Dopisz to do raportu, nie poprawiaj starego tekstu.
7. **Napraw incydent.** `./incydent.sh stop`. Kopia z usterkami leży w `.run/incydent-final/`: konfiguracja w
   `incydent.env`, kod w `app/`. Teraz wolno Ci go czytać. Napraw swoje przyczyny w tej kopii — możesz użyć własnych modułów z
   ćwiczeń, ale tylko do tego, co wskazał raport — i uruchom tę samą kopię ponownie:
   ```bash
   ./incydent.sh restart final
   ./incydent.sh ruch incydent-po
   ```
8. **Dowód i decyzja.** W jednej tabeli: przed / po / kontrakt, koszt 1000 wyników w kontrakcie
   (`koszt_1000_w_kontrakcie_usd` w `wyniki/incydent-*-przebieg.json`), opróżnianie. Wzorzec do porównania:
   `./incydent.sh start wzorzec && ./incydent.sh ruch incydent-wzorzec`. Potem napisz trzy zdania: wdrażamy czy wycofujemy,
   która liczba decyduje i jaki sygnał każe Ci się wycofać w pierwszych 15 minutach po wdrożeniu.
9. **Transfer (~20 min).** Jeszcze jeden incydent, jedna wada — przyczyna, którą znasz, w postaci, której tu nie było:
   ```bash
   ./incydent.sh stop; ./incydent.sh start final-b
   CZAS=60s ./incydent.sh ruch incydent-b
   ```
   Od zespołu słyszysz: „dostawca ma awarię, przełączmy się na zapasowego”. Zgadzasz się? Udowodnij to z trace'ów i `/diag`,
   napraw w `.run/incydent-final-b/`, pokaż liczby po naprawie.
10. Porównaj raport z `solutions/ex18_odpowiedzi.md` i oceń się rubryką na końcu tego pliku.

## Kryteria „done”
- [ ] Raport powstał przed sondami i wskazuje każdą usterkę rozróżnialnym sygnałem (liczba i zapytanie) oraz przyczyną na
      poziomie mechanizmu; to, co dodały sondy, jest zaznaczone osobno.
- [ ] Dwóch podejrzanych wykluczonych liczbą; jedna wzmacniająca się para wyjaśniona.
- [ ] Naprawiona kopia spełnia kontrakt na tym samym ruchu; tabela ma przed / po / koszt / opróżnianie.
- [ ] Zapisana decyzja: wdrażamy albo wycofujemy, decydująca liczba, sygnał wycofania.
- [ ] `python check.py ex18`: FAIL na incydencie, PASS na naprawionej kopii.
- [ ] Transfer: przyczyna `final-b` udowodniona, nie zgadnięta.

## Pytania kontrolne
1. Część streszczeń dostała 503 po ~5 s, choć dostawca był niedociążony. Jak odróżnisz „kolejka ma limit i działa
   poprawnie” od „za mało slotów”? Którą metrykę pokażesz zespołowi?
2. Załóż, że naprawiasz tylko sloty: `kontrakt_strumien` wraca do 100%, a klienci nadal skarżą się na strumień. Czego brakuje w
   tym kontrakcie i dlaczego raport k6 tego nie pokazuje?
3. Po końcu dopływu dostawca generował jeszcze ~2 minuty. Kto płaci za tę pracę i jak to wykazać liczbą?

Odpowiedzi: `solutions/pytania_odpowiedzi.md` i `solutions/ex18_odpowiedzi.md` (pełny klucz + rubryka).

## ★ Bonus (opcjonalnie)
Napisz alerty (PromQL), które wykryłyby każdą z usterek w ciągu 5 minut od wdrożenia — bez fałszywych alarmów na stanie
wzorcowym. Sprawdź je na obu przebiegach z kroku 8.

---
Utknąłeś? `solutions/hints/ex18_hint1.md` → `hint2` → `hint3`. Pełny klucz: `solutions/ex18_odpowiedzi.md`
(dopiero po napisaniu własnego raportu).
