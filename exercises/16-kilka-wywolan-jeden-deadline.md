# Ćwiczenie 16: Kilka wywołań, jeden deadline — odpowiedź z trzech kroków LLM

> Czas: ~60 min (dwa przebiegi po 60 s + opróżnianie, jedna zmiana w kodzie)

> Blok V. Czytanka `12a-backpressure-i-streaming.md` „Deadline i jego propagacja”; `08a` — timeouty.

## Cel
Dotąd jedno żądanie klienta oznaczało jedno wywołanie LLM. Endpoint `POST /claims/{n}/case` robi trzy: klasyfikuje
zgłoszenie, streszcza je i z obu wyników pisze odpowiedź. Kontrakt z klientem: **poprawna odpowiedź w 8 s**. Każdy krok
ma rozsądny własny timeout — a całość nie ma żadnego. Mierzysz, co jeden wolny krok robi z całym żądaniem i z rachunkiem,
a potem wprowadzasz wspólny budżet, kroki równoległe i częściowy wynik.

## Teoria w pigułce
- **Ścieżka krytyczna** — czas żądania z kilkoma krokami to najdłuższy łańcuch kroków, które na siebie czekają, a nie
  suma wszystkich. Niezależne kroki mogą iść jednocześnie. Pułapka: kroki równoległe zajmują 2 sloty naraz, więc L na
  klienta rośnie — przelicz pulę (ćw. 6).
- **Rozgałęzienie (fan-out) wzmacnia ogon** — gdy żądanie potrzebuje trzech wywołań, a każde jest wolne w 1%
  przypadków, żądanie jest wolne w 1 − 0.99³ ≈ 3% przypadków. Przy dziesięciu wywołaniach: ~10%.
- **Propagacja deadline'u** — jeden punkt w czasie dla całego żądania; każdy krok dostaje to, co zostało, a nie własny
  pełny timeout. Trzy kroki × 30 s deadline'u = do 90 s, choć każdy krok „mieści się w limicie”.
- **Krok wymagany a opcjonalny** — bez streszczenia nie ma odpowiedzi; bez kategorii odpowiedź jest tylko gorzej
  dopasowana. Krok opcjonalny dostaje krótką karencję, a potem jest anulowany: **częściowy wynik** na czas jest lepszy niż
  pełny po deadlinie. Pułapka: częściowy wynik musi być widoczny (`czesciowa: true`, metryka), inaczej nikt nie zauważy,
  że jakość spadła.
- **Nie zaczynaj tego, czego nie skończysz** — gdy zostało mniej czasu, niż trwa odpowiedź, zaczynanie jej to sam koszt.
- **Koszt wyniku w kontrakcie** — cały rachunek (razem z generacjami nieudanymi, spóźnionymi i porzuconymi) podzielony
  przez wyniki, z których klient mógł skorzystać. Koszt jednego wywołania nic tu nie mówi: spóźniona odpowiedź kosztuje
  tyle samo co dobra.

## Kroki
1. Stan po ćw. 15, aplikacja na 8060. Zajrzyj do `app/sprawa.py` → `obsluz()`. Narysuj kroki jako graf: który
   naprawdę potrzebuje wyniku którego?
2. **Hipoteza:** kroki trwają ~0.5 s, ~1.3 s i ~1.7 s. Ile potrwa pełna odpowiedź? A ile, gdy klasyfikacja milczy przez
   20 s — i co wtedy dostanie klient?
   ```bash
   curl -s -w '  [%{http_code} %{time_total} s]\n' -X POST 127.0.0.1:8060/claims/7/case | tail -c 120
   curl -s -w '  [%{http_code} %{time_total} s]\n' -X POST '127.0.0.1:8060/claims/7/case?wolny=klasyfikacja&wolny_s=20' | tail -c 120
   ```
   `?wolny=<krok>` to sterowanie testem: spowalnia u atrapy jeden wybrany krok.
3. **Hipoteza:** ruch otwarty 3/s przez 60 s, co dziesiąte żądanie ma wolną klasyfikację. Jaki odsetek klientów dostanie
   odpowiedź w 8 s? Ile kosztuje jedna taka odpowiedź w porównaniu z przebiegiem bez wolnych kroków?
   ```bash
   python scripts/pomiar.py ex16-przed --krotko --dopływ-s 60 -- run -q -o experimental-prometheus-rw /scripts/sprawa.js
   ```
   `kontrakt_sprawa` = odsetek żądań z poprawną odpowiedzią w 8 s. `koszt_usd` liczy każdy wygenerowany token, także
   z porzuconych generacji, po cenach z ćw. 17.
4. W Tempo otwórz ślad wolnego żądania (`{name="POST /claims/{n}/case" && duration > 8s}`). Które spany `llm.call` leżą
   jeden za drugim, choć nie muszą?
5. **Zmiana (W19).** W `obsluz()` (`TODO ćw. 16`):
   - jeden koniec czasu dla całości: `loop.time() + BUDZET_S`, pilnowany przez `asyncio.timeout_at(...)`;
   - klasyfikacja i streszczenie jako dwa zadania jednocześnie;
   - streszczenie jest wymagane: gdy nie przyjdzie przed `koniec − rezerwa na odpowiedź`, rzuć `Przeterminowane` (504)
     i **nie** zaczynaj odpowiedzi;
   - kategoria jest opcjonalna: gdy streszczenie jest gotowe, poczekaj na nią najwyżej 0.5 s dłużej, potem ją anuluj i idź
     dalej z `None`;
   - w `finally` anuluj oba zadania i poczekaj na nie — żaden krok nie może przeżyć żądania.
   Skąd wziąć rezerwę? Z p99 odpowiedzi, a nie z jej średniej.
6. Restart, powtórka kroków 2 i 3 pod nazwą `ex16-po`. U mnie (180 żądań, w tym 18 z wolnym krokiem):

   | | przed | po |
   |---|---|---|
   | poprawna odpowiedź w 8 s (`kontrakt_sprawa`) | **90%** | **100%** |
   | brak odpowiedzi | 10% (504 po 30 s) | 0% |
   | odpowiedzi częściowe (bez kategorii) | 0% | 10% |
   | czas p50 / p99 | 3.04 / 30.0 s | **2.43 / 3.33 s** |
   | drain po końcu dopływu | 32 s | 4 s |
   | rachunek (tokeny) | $0.0430 | $0.0463 |
   | koszt 1000 wyników w kontrakcie | $0.265 | $0.260 |

   Dwa ostatnie wiersze czytaj razem: cały rachunek **wzrósł** (18 klientów więcej dostało pełną odpowiedź), a koszt
   użytecznego wyniku nieco spadł. Różnica jest mała, bo wolny krok tutaj milczy — porzucona generacja, która nie
   wytworzyła tokenów, kosztuje slot, a nie pieniądze. (2 żądania po zmianie = `bledy_generatora`, sieć Dockera; nie
   wchodzą do wskaźnika kontraktu.)

7. **Decyzja.** Ktoś z zespołu proponuje: „wyrzućmy kategorię w ogóle, będzie prościej i taniej”. Która liczba z Twojej tabeli za
   tym przemawia, która przeciw i co trzeba zmierzyć, czego w tej tabeli nie ma? Zapisz dwa zdania: co wdrażasz i co
   skłoni Cię do wycofania zmiany.
8. `python check.py ex16`

## Kryteria „done”
- [ ] Przy wolnym kroku opcjonalnym klient dostaje częściową odpowiedź w 8 s, przy wolnym wymaganym — 504 w 8 s.
- [ ] Po 504 u dostawcy nic już się nie generuje, a odpowiedź nie została zaczęta.
- [ ] Masz tabelę przed/po: odsetek w kontrakcie, odpowiedzi częściowe, koszt 1000 wyników w kontrakcie.
- [ ] `python check.py ex16` przechodzi.

## Pytania kontrolne
1. Kroki idą teraz równolegle. Jak zmienia się liczba slotów potrzebna przy tych samych 3 żądaniach/s i dlaczego mniej,
   niż można się obawiać?
2. Każdy krok ma deadline 30 s (ćw. 10), a limiter budżet czekania 5 s (ćw. 12). Dlaczego to nie wystarcza do kontraktu
   8 s?
3. Odsetek odpowiedzi częściowych rośnie z 10% do 60%, a `kontrakt_sprawa` nadal pokazuje 99%. Czy system jest zdrowy?
   Na co ustawisz alert?

Odpowiedzi: `solutions/pytania_odpowiedzi.md`.

## ★ Bonus (opcjonalnie)
Ćwiczenie `16b-batching.md` (okno i rozmiar wsadu, ~35 min). Albo hedging: gdy streszczenie nie przyszło po swoim p95,
wyślij drugą kopię i weź pierwszy wynik. Zmierz, co to robi z `kontrakt_sprawa` przy `-e WOLNY_KROK=streszczenie`
i z kosztem 1000 wyników w kontrakcie.

---
Utknąłeś? `solutions/hints/ex16_hint1.md` → `hint2` → `hint3`. Gotowe rozwiązanie:
`solutions/ex16_sprawa.py` → `app/sprawa.py`.
