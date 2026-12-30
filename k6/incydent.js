// Ruch incydentu (./incydent.sh ruch) — model otwarty, ~4 min, kilka endpointów naraz:
//   streszczenia 8/s, odpowiedzi strumieniem 1/s, FAQ 5/s (5 popularnych pytań), analizy 1 na 10 s
//   (klient analiz rezygnuje po 30 s — jak przeglądarka/proxy z krótkim limitem).
// Kontrakt (ćw. 18): streszczenia i FAQ — 200 w 3 s; strumień — kompletny (`event: koniec`) w 8 s; każde ≥ 95%.
//   → kontrakt_streszczenia, kontrakt_faq, kontrakt_strumien w raporcie.
import http from 'k6/http';
import exec from 'k6/execution';
import { Rate, Trend } from 'k6/metrics';
import { APP, czyBladGeneratora, zapisz, podsumowanie } from './lib.js';

const CZAS = __ENV.CZAS || '240s';
const caloscStrumienia = new Trend('klient_calosc_strumien', true);
const kontrakt = { streszczenia: new Rate('kontrakt_streszczenia'), faq: new Rate('kontrakt_faq'), strumien: new Rate('kontrakt_strumien') };
const PYTANIA = ['jak zgłosić szkodę z OC sprawcy', 'ile trwa likwidacja szkody', 'czy należy mi się auto zastępcze',
                 'jak odwołać się od decyzji', 'jakie dokumenty do szkody mieszkaniowej'];

export const options = {
  scenarios: {
    streszczenia: { executor: 'constant-arrival-rate', rate: 8, timeUnit: '1s', duration: CZAS,
                    preAllocatedVUs: 300, maxVUs: 3000, exec: 'streszczenie', gracefulStop: '150s' },
    strumien: { executor: 'constant-arrival-rate', rate: 1, timeUnit: '1s', duration: CZAS,
                preAllocatedVUs: 50, maxVUs: 300, exec: 'strumien', gracefulStop: '150s' },
    faq: { executor: 'constant-arrival-rate', rate: 5, timeUnit: '1s', duration: CZAS,
           preAllocatedVUs: 100, maxVUs: 1000, exec: 'faq', gracefulStop: '150s' },
    analizy: { executor: 'constant-arrival-rate', rate: 6, timeUnit: '1m', duration: CZAS,
               preAllocatedVUs: 20, maxVUs: 100, exec: 'analiza', gracefulStop: '150s' },
  },
  tags: { scenariusz: 'incydent' },
  summaryTrendStats: ['avg', 'p(50)', 'p(90)', 'p(99)', 'max', 'count'],
};

function rozlicz(nazwa, res, ok, limitMs) {
  if (res.status === 0 && res.error_code >= 1200 && res.error_code < 1300) return;   // sieć generatora, nie aplikacja
  kontrakt[nazwa].add(ok && res.timings.duration <= limitMs);
}

export function streszczenie() {
  const i = exec.scenario.iterationInTest;
  const r = http.post(`${APP}/claims/${1 + (i % 20000)}/summary`, null, { timeout: '120s', tags: { endpoint: 'summary' } });
  zapisz(r, 'krotkie', 3000);
  rozlicz('streszczenia', r, r.status === 200, 3000);
}

export function strumien() {
  const i = exec.scenario.iterationInTest;
  const r = http.post(`${APP}/claims/${1 + (i % 20000)}/reply/stream`, null, { timeout: '120s', tags: { endpoint: 'reply-stream' } });
  czyBladGeneratora(r);
  caloscStrumienia.add(r.timings.duration);
  // HTTP 200 wychodzi przed pierwszym tokenem — zerwany strumień też jest „200", więc szukamy zdarzenia końca
  rozlicz('strumien', r, r.status === 200 && String(r.body).includes('event: koniec') && !String(r.body).includes('event: blad'), 8000);
}

export function faq() {
  const i = exec.scenario.iterationInTest;
  const r = http.get(`${APP}/faq?q=${encodeURIComponent(PYTANIA[i % PYTANIA.length])}`,
    { timeout: '120s', tags: { endpoint: 'faq' } });
  zapisz(r, 'krotkie', 3000);
  rozlicz('faq', r, r.status === 200, 3000);
}

export function analiza() {
  const i = exec.scenario.iterationInTest;
  zapisz(http.post(`${APP}/claims/${1 + (i % 20000)}/analysis`, null, {
    headers: { 'x-mock-total-s': '120', 'x-mock-ttft-ms': '2000', 'x-mock-output-tokens': '3000' },
    timeout: '30s', tags: { endpoint: 'analysis' } }), 'dlugie');
}

export const handleSummary = podsumowanie('incydent');
