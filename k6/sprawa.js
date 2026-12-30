// Ćw. 16 — gotowe odpowiedzi w sprawach (POST /claims/{n}/case), model otwarty; co WOLNY_CO-te żądanie ma wolny krok
// klasyfikacji (20 s ciszy), jak w prawdziwym ogonie. Kontrakt: poprawna odpowiedź w 8 s.
//
//   python scripts/pomiar.py ex16-przed --dopływ-s 60 -- run -q /scripts/sprawa.js
//   (zmienne: -e RATE=3 -e CZAS=60s -e WOLNY_CO=10 -e WOLNY_KROK=klasyfikacja)
import http from 'k6/http';
import exec from 'k6/execution';
import { Rate } from 'k6/metrics';
import { APP, czyBladGeneratora, podsumowanie } from './lib.js';

const RATE = parseInt(__ENV.RATE || '3');
const WOLNY_CO = parseInt(__ENV.WOLNY_CO || '10');
const WOLNY_KROK = __ENV.WOLNY_KROK || 'klasyfikacja';
const kontrakt = new Rate('kontrakt_sprawa');
const czesciowe = new Rate('odpowiedzi_czesciowe');
const bez_odpowiedzi = new Rate('bez_odpowiedzi');

export const options = {
  scenarios: {
    sprawy: { executor: 'constant-arrival-rate', rate: RATE, timeUnit: '1s', duration: __ENV.CZAS || '60s',
              preAllocatedVUs: RATE * 20, maxVUs: RATE * 120, gracefulStop: '120s' },
  },
  tags: { model: 'otwarty', cwiczenie: '16' },
  summaryTrendStats: ['avg', 'p(50)', 'p(90)', 'p(99)', 'max', 'count'],
};

export default function () {
  const i = exec.scenario.iterationInTest;
  const wolny = WOLNY_CO > 0 && i % WOLNY_CO === WOLNY_CO - 1 ? `?wolny=${WOLNY_KROK}&wolny_s=20` : '';
  const r = http.post(`${APP}/claims/${1 + (i % 20000)}/case${wolny}`, null, { timeout: '110s', tags: { endpoint: 'case' } });
  if (czyBladGeneratora(r)) return;
  const body = r.status === 200 ? r.json() : null;
  kontrakt.add(!!(body && body.odpowiedz) && r.timings.duration <= 8000);
  bez_odpowiedzi.add(!(body && body.odpowiedz));
  if (body) czesciowe.add(body.czesciowa);
}

export const handleSummary = podsumowanie('ex16-sprawa');
