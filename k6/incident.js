// Incident traffic (./incident.sh traffic) — the open model, ~4 min, several endpoints at once:
//   summaries 8/s, stream replies 1/s, FAQ 5/s (5 popular questions), analyses 1 per 10 s
//   (the analysis client gives up after 30 s — like a browser/proxy with a short limit).
// The contract (ex. 18): summaries and FAQ — a 200 within 3 s; stream — complete (`event: end`) within 8 s; ≥ 95% each.
//   → contract_summary, contract_faq, contract_stream in the report.
import http from 'k6/http';
import exec from 'k6/execution';
import { Rate, Trend } from 'k6/metrics';
import { APP, isGeneratorError, record, summarize } from './lib.js';

const DURATION = __ENV.DURATION || '240s';
const streamTotal = new Trend('client_total_stream', true);
const contract = { summary: new Rate('contract_summary'), faq: new Rate('contract_faq'), stream: new Rate('contract_stream') };
const QUESTIONS = ["how to file a claim with the at-fault party's insurer", 'how long does claim settlement take',
                   'am I entitled to a rental car', 'how to appeal a decision', 'which documents are needed for a home claim'];

export const options = {
  scenarios: {
    summaries: { executor: 'constant-arrival-rate', rate: 8, timeUnit: '1s', duration: DURATION,
                 preAllocatedVUs: 300, maxVUs: 3000, exec: 'summary', gracefulStop: '150s' },
    stream: { executor: 'constant-arrival-rate', rate: 1, timeUnit: '1s', duration: DURATION,
              preAllocatedVUs: 50, maxVUs: 300, exec: 'stream', gracefulStop: '150s' },
    faq: { executor: 'constant-arrival-rate', rate: 5, timeUnit: '1s', duration: DURATION,
           preAllocatedVUs: 100, maxVUs: 1000, exec: 'faq', gracefulStop: '150s' },
    analyses: { executor: 'constant-arrival-rate', rate: 6, timeUnit: '1m', duration: DURATION,
                preAllocatedVUs: 20, maxVUs: 100, exec: 'analysis', gracefulStop: '150s' },
  },
  tags: { scenario: 'incident' },
  summaryTrendStats: ['avg', 'p(50)', 'p(90)', 'p(99)', 'max', 'count'],
};

function settle(name, res, ok, limitMs) {
  if (res.status === 0 && res.error_code >= 1200 && res.error_code < 1300) return;   // the generator's network, not the app
  contract[name].add(ok && res.timings.duration <= limitMs);
}

export function summary() {
  const i = exec.scenario.iterationInTest;
  const r = http.post(`${APP}/claims/${1 + (i % 20000)}/summary`, null, { timeout: '120s', tags: { endpoint: 'summary' } });
  record(r, 'short', 3000);
  settle('summary', r, r.status === 200, 3000);
}

export function stream() {
  const i = exec.scenario.iterationInTest;
  const r = http.post(`${APP}/claims/${1 + (i % 20000)}/reply/stream`, null, { timeout: '120s', tags: { endpoint: 'reply-stream' } });
  isGeneratorError(r);
  streamTotal.add(r.timings.duration);
  // HTTP 200 is sent before the first token — a broken stream is also a "200", so we look for the end event
  settle('stream', r, r.status === 200 && String(r.body).includes('event: end') && !String(r.body).includes('event: error'), 8000);
}

export function faq() {
  const i = exec.scenario.iterationInTest;
  const r = http.get(`${APP}/faq?q=${encodeURIComponent(QUESTIONS[i % QUESTIONS.length])}`,
    { timeout: '120s', tags: { endpoint: 'faq' } });
  record(r, 'short', 3000);
  settle('faq', r, r.status === 200, 3000);
}

export function analysis() {
  const i = exec.scenario.iterationInTest;
  record(http.post(`${APP}/claims/${1 + (i % 20000)}/analysis`, null, {
    headers: { 'x-mock-total-s': '120', 'x-mock-ttft-ms': '2000', 'x-mock-output-tokens': '3000' },
    timeout: '30s', tags: { endpoint: 'analysis' } }), 'long');
}

export const handleSummary = summarize('incident');
