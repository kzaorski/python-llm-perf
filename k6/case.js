// Ex. 16 — complete case replies (POST /claims/{n}/case), the open model; every SLOW_EVERY-th request has a slow
// classification step (20 s of silence), as with a real tail. The contract: a correct reply within 8 s.
//
//   python scripts/measure.py ex16-before --inflow-s 60 -- run -q /scripts/case.js
//   (variables: -e RATE=3 -e DURATION=60s -e SLOW_EVERY=10 -e SLOW_STEP=classification)
import http from 'k6/http';
import exec from 'k6/execution';
import { Rate } from 'k6/metrics';
import { APP, isGeneratorError, summarize } from './lib.js';

const RATE = parseInt(__ENV.RATE || '3');
const SLOW_EVERY = parseInt(__ENV.SLOW_EVERY || '10');
const SLOW_STEP = __ENV.SLOW_STEP || 'classification';
const contract = new Rate('contract_case');
const partial = new Rate('partial_replies');
const failed = new Rate('no_reply');

export const options = {
  scenarios: {
    cases: { executor: 'constant-arrival-rate', rate: RATE, timeUnit: '1s', duration: __ENV.DURATION || '60s',
             preAllocatedVUs: RATE * 20, maxVUs: RATE * 120, gracefulStop: '120s' },
  },
  tags: { model: 'open', exercise: '16' },
  summaryTrendStats: ['avg', 'p(50)', 'p(90)', 'p(99)', 'max', 'count'],
};

export default function () {
  const i = exec.scenario.iterationInTest;
  const slow = SLOW_EVERY > 0 && i % SLOW_EVERY === SLOW_EVERY - 1 ? `?slow=${SLOW_STEP}&slow_s=20` : '';
  const r = http.post(`${APP}/claims/${1 + (i % 20000)}/case${slow}`, null, { timeout: '110s', tags: { endpoint: 'case' } });
  if (isGeneratorError(r)) return;
  const body = r.status === 200 ? r.json() : null;
  contract.add(!!(body && body.reply) && r.timings.duration <= 8000);
  failed.add(!(body && body.reply));
  if (body) partial.add(body.partial);
}

export const handleSummary = summarize('ex16-case');
