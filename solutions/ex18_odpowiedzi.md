# Ćw. 18 — klucz: incydent „w poniedziałek rano wszystko zwolniło”

> Czytaj dopiero po napisaniu własnego raportu.

`./incydent.sh start final` buduje w `.run/incydent-final/` stan po ćw. 17 i przywraca cztery wady: jedną w konfiguracji
(`LLM_SLOTY=4` w `incydent.env`) i trzy w kodzie. Dodatkowo `FAQ_TTL_S=30` — to nie usterka, tylko skrócony czas życia cache,
żeby wygasanie było widoczne w 4-minutowym teście.

Liczby poniżej to moje przebiegi: ten sam ruch (240 s, model otwarty) na incydencie i na stanie `wzorzec` oraz — przez 60 s — na
kopii po jednej naprawie i po wszystkich. Twoje będą inne; rząd wielkości i kierunek powinny się zgadzać.

## Tabela z kroku 8

| | Kontrakt | `final` | naprawione tylko sloty | naprawione wszystko | `wzorzec` |
|---|---|---|---|---|---|
| streszczenia ≤ 3 s | ≥ 95% | **1.2%** (22/1849) | 100% | 100% (474/474) | 100% (1895) |
| FAQ ≤ 3 s | ≥ 95% | **70.3%** (809/1151) | 100% | 100% (294/294) | 100% (1184) |
| strumień w całości ≤ 8 s | ≥ 95% | **6.5%** (15/230) | 100% | 100% (59/59) | 100% (234) |
| strumień: tekst widoczny u klienta, p50 | ≤ 2 s | — | **2.24 s** (100% całości) | 0.47 s (19%) | ≈ 0.46 s |
| koszt 1000 wyników w kontrakcie | — | $0.144 | $0.085 | $0.074 | $0.073 |
| opróżnianie po końcu dopływu | krótkie | **126 s** | **127 s** | 32 s | 31 s |

Spójrz na kolumnę „naprawione tylko sloty”: po **jednej** naprawie wszystkie trzy kontrakty k6 mają 100%, a dwie usterki
nadal tam są. Jedną widać tylko u klienta (tekst pojawia się cały naraz), drugą dopiero po końcu ruchu.

Rachunek: incydent kosztował łącznie *mniej* ($0.12 wobec $0.24), bo mniej zrobił. W przeliczeniu na użyteczny wynik był dwa razy
droższy — dlatego mianownik ma znaczenie.

## Usterki — objaw → ślad → przyczyna → naprawa

### 1. Za mało slotów LLM (`LLM_SLOTY=4`) — ćw. 6
- **Objaw:** cierpi każdy krótki endpoint: 1333 × 503 obok 1667 × 200, a odpowiedzi 200 przychodzą po ~5 s.
- **Ślad:** `max by (klasa) (llm_inflight)` → krótkie **4**, płaska linia przez cały przebieg (wzorzec: do 14, zmienia się z
  ruchem); czekanie na slot p50 **3.97 s** (wzorzec ≈ 0); `odrzucone` we wszystkich trzech krótkich endpointach. W trace długi
  `llm.queue_wait` obok zwykłego `llm.call`.
- **Co jeszcze mogło to dać:** wolny dostawca (wtedy długi byłby `llm.call` — nie jest), 429/529 (dostawca zwraca same 200), za
  mały limit kolejki (wtedy czekanie byłoby krótkie, a tu zużywa cały budżet 5 s).
- **Przyczyna:** L = λ·W: same streszczenia 8/s po ~1 s potrzebują ~8 slotów, a jest jeszcze strumień i FAQ. Odpowiedzi 503 to
  **poprawna** reakcja ograniczonej kolejki na brak pojemności (ćw. 12). Podniesienie limitu kolejki zamieniłoby je tylko w
  wolniejsze porażki.
- **Naprawa:** usuń `LLM_SLOTY=4` z `incydent.env` (domyślnie 32).

### 2. Strumień jest buforowany (W9) — ćw. 13
- **Objaw:** odpowiedź pojawia się cała naraz. `http_req_waiting` w k6 jest niskie, bo nagłówki wychodzą od razu.
- **Ślad:** pierwszy fragment wysłany przez aplikację (`app_stream_first_chunk_seconds`) p50 **7.8 s**, a pierwszy token od
  dostawcy (`llm_ttft_seconds{klasa="krotkie"}`) po **0.47 s** (wzorzec: 0.46 i 0.46 s). Część z 7.8 s to czekanie na slot
  (usterka 1), więc je odejmij: ~4 s czekania + 0.5 s ≪ 7.8 s. Po naprawie slotów różnica jest czysta: pierwszy fragment u
  klienta = 100% całego czasu.
- **Co jeszcze mogło to dać:** wolny start modelu (nie: TTFT 0.47 s), buforujące proxy (wtedy aplikacja raportowałaby wczesny
  pierwszy fragment).
- **Pułapka:** bez filtra `klasa="krotkie"` TTFT miesza się z analizami, których pierwszy token przychodzi po ~2 s.
- **Przyczyna:** generator zbiera fragmenty i wysyła je na końcu. **Naprawa:** `yield` każdego fragmentu od razu + sprawdzanie
  rozłączenia.

### 3. Cache FAQ bez single-flight (W10) — ćw. 15
- **Objaw:** FAQ zwalnia falami co ~30 s.
- **Ślad:** `sum by (wynik) (increase(app_cache_total[5m]))` → `miss` **≈ 283** przy 5 pytaniach i TTL 30 s (oczekiwane ≈ 5 ×
  240/30 = 40), ani jednego `wspolne`. Wzorzec: 36 chybień, 35 wspólnych, 1107 trafień.
- **Co jeszcze mogło to dać:** za krótki TTL (wtedy byłoby ~40 chybień, nie 283), różne pytania (jest ich pięć).
- **Przyczyna:** każdy, kto zobaczy chybienie, sam woła LLM. **Naprawa:** single-flight — wspólne zadanie w procesie, blokada w
  Redisie między procesami.

### 4. Brak anulowania po odejściu klienta (W16) — ćw. 10
- **Objaw:** ruch się skończył, a system pracuje jeszcze dwie minuty.
- **Ślad bez strony dostawcy:** `llm_inflight{klasa="dlugie"}` rośnie do **12** (wzorzec 3) i na końcu dopływu nadal wynosi 12, choć
  każdy klient analizy odchodzi po 30 s: 6/min × 0.5 min = najwyżej ~3 powinny być w toku. W `/diag` żadna analiza nie kończy się
  jako `anulowane` — wszystkie są `ok`, dostarczone nikomu. Opróżnianie: **126 s**.
- **Klucz (wiersz 5):** `mock_llm_cancelled_total` = 0 (wzorzec 24), a `mock_llm_generating` spada do zera dopiero na końcu
  opróżniania.
- **Co jeszcze mogło to dać:** analizy po prostu długie i potrzebne (wtedy klienci byliby nadal połączeni, a według k6 25 × odeszli).
- **Przyczyna:** wywołanie nie dowiaduje się, że klient odszedł. **Naprawa:** pilnuj rozłączenia i anuluj wywołanie; deadline per klasa.

## Interakcje
- **1 wzmacnia 3:** przy 4 slotach chybienie trwa ~5 s zamiast ~0.6 s, więc okno, w którym inni też widzą chybienie, jest ~8× szersze;
  a każde zbędne wywołanie FAQ zajmuje jeden z 4 slotów. Pętla się zamyka: stampede wydłuża czekanie na slot.
- **1 zasłania 2:** gdy wszystko jest wolne, strumień ruszający po 8 s wygląda jak „ten sam problem”.
- **4 nie wzmacnia 1**, bo pule są osobne (ćw. 12). Przy jednej wspólnej puli 12 martwych analiz zajęłoby wszystkie 4 sloty. Gródź
  nie naprawia usterki, tylko nie pozwala jej się rozlać.

## Dwie naprawy przed 10:00
Najpierw sloty, bez dyskusji: jedna linia konfiguracji, wszystkie trzy kontrakty, wszyscy klienci. Druga to kwestia osądu i obie
odpowiedzi da się obronić:
- **strumień** — klienci odczuwają go teraz, przy każdej odpowiedzi (~7% ruchu);
- **anulowanie** — nikt go teraz nie czuje, ale za nie płacisz, a pula długich (16) po 4 minutach przy 6/min miała już 12/16
  zajętych; przy nieco większym ruchu analizy zaczną dostawać 503.

FAQ na końcu. Przy 32 slotach chybienie znów trwa ~0.6 s i przy 5 pytaniach/s stampede prawie znika samo: w 60 s 550 krótkich
wywołań bez single-flight i 543 z nim. Wada nadal jest w kodzie — wróci przy większym ruchu na jedno pytanie albo przy wolniejszym
dostawcy (ćw. 15: 50 naraz → 50 wywołań) — ale nie ją naprawiasz o 9:50.

## Co należało wykluczyć (i czym)
- **Burza ponowień:** próby ≈ wywołania (`llm_http_attempts_total`), a dostawca odpowiada samymi 200.
- **Limity dostawcy:** brak 429/529 w `llm_http_responses_total`.
- **Zablokowana pętla zdarzeń:** `app_event_loop_lag_seconds` p99 = 5 ms.
- **Kolejka bez limitu:** najwyżej 63 czekające (limit 64), najstarsze 5.0 s (budżet 5 s).
- **Sieć generatora:** `bledy_generatora` 131 z ~3 360 tutaj, 50 na wzorcu — aplikacja tych żądań nie widziała; są wyłączone z
  odsetków kontraktu. 25 analiz ze `status 0` to klienci, którzy zrezygnowali.

## Decyzja (przykład)
> Wdrażamy wersję naprawioną. Decydująca liczba: `kontrakt_streszczenia` 1.2% → 100% na tym samym ruchu przy połowie kosztu
> użytecznego wyniku. Wycofujemy, jeśli w pierwszych 15 minutach `llm_queue_wait_seconds` p95 krótkich przekroczy 1 s albo
> `llm_inflight{klasa="krotkie"}` zatrzyma się płasko na dowolnej wartości.

„Wracamy do wersji z piątku” to równie dobra odpowiedź, jeśli ją masz i trwa to krócej niż naprawa — poprawka wyjdzie wtedy później, na
spokojnie. Słaba odpowiedź to taka bez liczby.

## Transfer: `final-b`
**Dostawca jest zdrowy, zmiana na zapasowego nic nie da.** Timeouty pochodzą z naszego procesu.

- **Objaw:** kontrakty: FAQ 73%, streszczenia 1%, strumień 28%; statusy 549 × 200, 170 × 503, 60 × 504; wyłącznik otworzył się dwa
  razy. To naprawdę wygląda jak awaria: `wynik="timeout_dostawcy"`, ruch przechodzi na `b`.
- **Co nie pasuje:** `b` jest „wolny” tak samo jak `a`; pojedyncze żądanie na pustym systemie trwa ~1 s; `llm_inflight` krótkich =
  **32**, a kończy się tylko ~5–6 wywołań/s. Z Little'a zgadza się to z 32 w toku przy p50 ≈ 6 s — ale prawdziwe wywołanie trwa ~1 s,
  więc 32 zajęte sloty dałyby ~30/s. Większość tego, co „w toku”, na coś czeka.
- **Ślad:** otwórz trace `{span.app.wynik="timeout_dostawcy"}`. Span HTTP `POST` trwa dokładnie **5.00 s** i niesie wyjątek
  `httpx2.PoolTimeout` — to nie read timeout. Żądanie nie wyszło z naszego procesu. Klucz: dostawca zwrócił same 200 i nigdy nie
  zobaczył ~110 z ~460 prób.
- **Przyczyna:** `LLM_POLACZENIA=4`: pula połączeń jest mniejsza niż liczba slotów. Czekanie przeniosło się z kolejki widocznej
  (semafor) do niewidocznej (pula), gdzie liczy się jako „czas wywołania”. Wyłącznik uznaje to za awarię `a` i przerzuca ruch na `b`,
  którego pula jest tak samo mała. Przejście na zapasowego dostawcę niczego by nie zmieniło.
- **Naprawa:** usuń `LLM_POLACZENIA=4` z `.run/incydent-final-b/incydent.env`; reguła z ćw. 6: połączenia ≥ sloty.
- **Czym różni się od usterki 1 finału:** tam długi był `llm.queue_wait`, a `llm.call` zwykły; tu długi jest `llm.call`, a czas w nim
  nie należy do dostawcy. Ten sam objaw, inne miejsce w trace.

## Rubryka samooceny
| Poziom | Kryterium |
|---|---|
| ⭐ | ≥ 2 usterki z właściwą przyczyną, ale bez liczb albo z ogólnym sygnałem („p99 wysoko”). |
| ⭐⭐ | Wszystkie 4 usterki, każda ze specyficznym sygnałem i liczbą, **przed** uruchomieniem sond. |
| ⭐⭐⭐ | Jak wyżej + dwa wykluczenia z liczbą + wyjaśniona interakcja 1 → 3 + naprawiona kopia spełnia kontrakt na tym samym ruchu. |
| ⭐⭐⭐⭐ | Jak wyżej + decyzja z liczbą i sygnałem wycofania + `final-b` udowodniony z trace'a, bez przełączania dostawcy. |

Masz 3 z 4, a czwartą pokazały dopiero sondy? To ⭐⭐ bez jednej i cenna lekcja: zapisz, na który sygnał nie spojrzałeś/aś. Najczęściej
to usterka 4 — nikt się na nią nie skarży.
