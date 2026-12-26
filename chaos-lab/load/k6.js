import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:8000';
const SCENARIO = __ENV.SCENARIO || 'deposits';
const WALLETS = 200;
const HEADERS = { 'X-API-Key': __ENV.API_KEY, 'Content-Type': 'application/json' };

export const options = {
  scenarios: {
    load: {
      executor: 'constant-vus',
      vus: Number(__ENV.VUS || 32),
      duration: __ENV.DURATION || '20s',
    },
  },
  summaryTrendStats: ['med', 'p(95)', 'p(99)'],
  // Always-true thresholds make k6 report the load phase on its own,
  // so the setup requests do not pollute the numbers.
  thresholds: {
    'http_reqs{scenario:load}': ['count>=0'],
    'http_req_duration{scenario:load}': ['max>=0'],
    'http_req_failed{scenario:load}': ['rate>=0'],
  },
};

function post(path, body, key) {
  const headers = Object.assign({}, HEADERS, { 'Idempotency-Key': key });
  return http.post(BASE + path, JSON.stringify(body), { headers: headers });
}

export function setup() {
  const ids = [];
  for (let i = 0; i < WALLETS; i++) {
    const r = http.post(BASE + '/accounts', JSON.stringify({ currency: 'USD' }), { headers: HEADERS });
    ids.push(r.json('id'));
  }
  if (SCENARIO === 'transfers') {
    for (const id of ids) post('/deposits', { account_id: id, amount: 1000000 }, 'fund-' + id);
  }
  return { ids: ids };
}

export default function (data) {
  const pick = () => data.ids[Math.floor(Math.random() * data.ids.length)];
  const key = __VU + '-' + __ITER + '-' + Date.now();
  let res;
  if (SCENARIO === 'transfers') {
    const source = pick();
    let dest = pick();
    while (dest === source) dest = pick();
    res = post('/transfers', { source_account_id: source, dest_account_id: dest, amount: 1 }, key);
  } else {
    res = post('/deposits', { account_id: pick(), amount: 1 }, key);
  }
  check(res, { 'status 201': (r) => r.status === 201 });
}
