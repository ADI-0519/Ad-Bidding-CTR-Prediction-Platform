import http from 'k6/http';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';
import { SharedArray } from 'k6/data';
import crypto from 'k6/crypto';

if (!__ENV.HTTP_PLAN) throw new Error('HTTP_PLAN must name an immutable prepared run-plan.json');
const planRaw = open(__ENV.HTTP_PLAN);
const plan = JSON.parse(planRaw);
if (plan.format_version !== 1 || plan.deadline_ms !== 100 || plan.request_timeout_ms !== 100)
  throw new Error('Unsupported plan or changed primary HTTP deadline');
for (const name of ['rate', 'measure_seconds', 'preallocated_vus', 'max_vus'])
  if (!Number.isSafeInteger(plan[name]) || plan[name] < 1) throw new Error(`Invalid ${name}`);
if (!Number.isSafeInteger(plan.warmup_seconds) || plan.warmup_seconds < 0 ||
    plan.grace_seconds !== 1 || plan.preallocated_vus > plan.max_vus || plan.max_vus > 2048 ||
    !['/predict', '/bid'].includes(plan.endpoint)) throw new Error('Invalid bounded workload');
if (crypto.sha256(open(plan.script_path), 'hex') !== plan.script_sha256)
  throw new Error('HTTP harness checksum differs from prepared plan');
const fixture = new SharedArray('http-features', function () {
  const raw = open(plan.fixture_path);
  if (crypto.sha256(raw, 'hex') !== plan.fixture_sha256) throw new Error('Fixture checksum mismatch');
  const rows = JSON.parse(raw);
  if (!Array.isArray(rows) || rows.length !== plan.fixture_rows || !rows.length)
    throw new Error('Invalid fixture population');
  return rows;
});
const summaryPath = __ENV.HTTP_SUMMARY || __ENV.HTTP_PLAN.replace(/run-plan\.json$/, 'http-summary.json');
if (summaryPath === __ENV.HTTP_PLAN) throw new Error('Summary would replace the plan');
let summaryExists = false;
try { open(summaryPath); summaryExists = true; } catch (_) { /* Absent output is required. */ }
if (summaryExists) throw new Error('HTTP summary already exists; prepare a new run directory');

const started = new Counter('http_started');
const completed = new Counter('http_completed');
const semantic = new Counter('http_semantic_valid');
const useful = new Counter('http_useful_timely');
const transportFailures = new Counter('http_transport_failures');
const semanticFailures = new Counter('http_semantic_failures');
const busyResponses = new Counter('http_503');
const timeoutResponses = new Counter('http_504');
const lateResponses = new Counter('http_late');
const clockErrors = new Counter('http_clock_errors');
const schedulerExtras = new Counter('http_extra_scheduler_invocations');
const suppressedLate = new Counter('http_suppressed_late');
const suppressedOvercap = new Counter('http_suppressed_overcap');
const warmupSuppressed = new Counter('http_warmup_suppressed');
const clientLatency = new Trend('http_client_ms', true);

const scenario = (fn, duration, startTime) => ({ executor: 'constant-arrival-rate', exec: fn,
  rate: plan.rate, timeUnit: '1s', duration: `${duration}s`, startTime,
  preAllocatedVUs: plan.preallocated_vus, maxVUs: plan.max_vus, gracefulStop: '1s' });
const scenarios = { measure: scenario('measure', plan.measure_seconds,
  `${plan.warmup_seconds ? plan.warmup_seconds + 1 : 0}s`) };
if (plan.warmup_seconds) scenarios.warmup = scenario('warmup', plan.warmup_seconds, '0s');
export const options = {
  scenarios, discardResponseBodies: false, summaryTrendStats: ['count', 'avg', 'min', 'med', 'p(95)', 'p(99)', 'max'],
  thresholds: {
    'http_started': [`count==${plan.rate * plan.measure_seconds}`],
    'http_completed': [`count==${plan.rate * plan.measure_seconds}`],
    'http_client_ms': [`p(99)<=${plan.deadline_ms}`],
    'http_useful_timely': [`count>=${Math.ceil(0.99 * plan.rate * plan.measure_seconds)}`],
    'http_clock_errors': ['count==0'],
    'dropped_iterations{scenario:measure}': ['count==0'],
  },
};

export function validateResponse(body, requestId, row, endpoint, bundleId) {
  if (!row || typeof row.expected_probability !== 'number' ||
      !Number.isFinite(row.expected_probability)) return false;
  if (!body || body.request_id !== requestId || body.bundle_id !== bundleId || body.prediction_count !== 1)
    return false;
  const probability = endpoint === '/predict' ?
    (Array.isArray(body.probabilities) && body.probabilities.length === 1 ? body.probabilities[0] : null) : body.ctr;
  if (typeof probability !== 'number' || !Number.isFinite(probability) || probability < 0 || probability > 1 ||
      Math.abs(probability - row.expected_probability) > 1e-7) return false;
  if (endpoint === '/bid') return Number.isSafeInteger(body.bid_cpm_micros) &&
    body.bid_cpm_micros === row.expected_bid.bid_cpm_micros && body.reason === row.expected_bid.reason &&
    body.currency === row.expected_bid.currency;
  return endpoint === '/predict';
}

function sourceAdmitted(measured) {
  const index = exec.scenario.iterationInTest;
  const progress = exec.scenario.progress;
  const limit = plan.rate * (measured ? plan.measure_seconds : plan.warmup_seconds);
  const badClock = !Number.isFinite(progress) || progress < 0 || progress > 1;
  const badIndex = !Number.isSafeInteger(index) || index < 0;
  if (!badClock && !badIndex && progress < 1 && index < limit) return true;
  if (measured) {
    schedulerExtras.add(1);
    if (badClock || badIndex) clockErrors.add(1);
    if (badClock || progress >= 1) suppressedLate.add(1);
    else suppressedOvercap.add(1);
  } else warmupSuppressed.add(1);
  return false;
}

function request(measured) {
  // k6's timer/cancellation boundary can invoke JS at progress==1. Such an
  // invocation must not create an (N+1)th request in the half-open source window.
  if (!sourceAdmitted(measured)) return;
  const begin = exec.instance.currentTestRunDuration;
  const row = fixture[exec.scenario.iterationInTest % fixture.length];
  const requestId = `${plan.run_id}-${exec.scenario.name}-${exec.scenario.iterationInTest}`;
  const payload = plan.endpoint === '/predict' ? { request_id: requestId, features: [row.features] } :
    { request_id: requestId, features: row.features, ...plan.bid_policy };
  const serialized = JSON.stringify(payload);
  // Construction itself can cross the window end; do not POST after it.
  if (!sourceAdmitted(measured)) return;
  if (measured) started.add(1);
  let response, valid = false;
  try {
    response = http.post(`${plan.base_url}${plan.endpoint}`, serialized, {
      headers: { 'Content-Type': 'application/json' }, redirects: 0,
      timeout: `${plan.request_timeout_ms}ms`, tags: { name: plan.endpoint },
    });
    valid = response.status === 200 && validateResponse(response.json(), requestId, row, plan.endpoint, plan.bundle_id);
  } catch (_) { valid = false; }
  const elapsed = exec.instance.currentTestRunDuration - begin;
  if (!measured) return;
  const clockValid = Number.isFinite(elapsed) && elapsed >= 0;
  clockErrors.add(clockValid ? 0 : 1);
  if (clockValid) clientLatency.add(elapsed);
  semantic.add(valid ? 1 : 0);
  useful.add(valid && clockValid && elapsed <= plan.deadline_ms ? 1 : 0);
  transportFailures.add(!response || response.status === 0 ? 1 : 0);
  semanticFailures.add(response && response.status !== 0 && !valid ? 1 : 0);
  busyResponses.add(response && response.status === 503 ? 1 : 0);
  timeoutResponses.add(response && response.status === 504 ? 1 : 0);
  lateResponses.add(!clockValid || elapsed > plan.deadline_ms ? 1 : 0);
  // This is the final iteration marker: interruption during metric emission
  // must remain started-but-unfinished, not falsely complete evidence.
  completed.add(1);
}
export function warmup() { request(false); }
export function measure() { request(true); }

export function summarizeMetrics(data, config) {
  const errors = [];
  const count = name => {
    const value = data.metrics[name] ? data.metrics[name].values.count : 0;
    if (!Number.isSafeInteger(value) || value < 0) { errors.push(`invalid counter ${name}`); return 0; }
    return value;
  };
  const intended = config.rate * config.measure_seconds;
  const starts = count('http_started'), finishes = count('http_completed');
  const drops = count('dropped_iterations{scenario:measure}');
  const valid = count('http_semantic_valid'), timely = count('http_useful_timely');
  const failureCounts = { transport_failures: count('http_transport_failures'),
    semantic_failures: count('http_semantic_failures'), responses_503: count('http_503'),
    responses_504: count('http_504'), late_responses: count('http_late'),
    clock_errors: count('http_clock_errors'),
    extra_scheduler_invocations: count('http_extra_scheduler_invocations'),
    suppressed_late: count('http_suppressed_late'), suppressed_overcap: count('http_suppressed_overcap'),
    warmup_suppressed: count('http_warmup_suppressed') };
  if (failureCounts.clock_errors) errors.push('invalid full-client execution clock delta');
  const unfinished = Math.max(0, starts - finishes), unaccounted = intended - starts - drops;
  if (unaccounted !== 0) errors.push('scheduled arrivals are not fully accounted');
  if (finishes > starts || valid > finishes || timely > valid) errors.push('inconsistent completion counters');
  const p99 = data.metrics.http_client_ms ? data.metrics.http_client_ms.values['p(99)'] : null;
  const p99Valid = finishes > 0 && typeof p99 === 'number' && Number.isFinite(p99) && p99 >= 0;
  const auditComplete = errors.length === 0 && unfinished === 0;
  const success = timely / intended;
  const slo = auditComplete && success >= 0.99 && p99Valid && p99 <= config.deadline_ms;
  return { counts: { intended, started: starts, completed: finishes, dropped: drops,
    unfinished, unaccounted, semantic_valid: valid, useful_timely: timely, ...failureCounts },
    useful_timely_fraction_of_intended: success, full_client_p99_ms: p99Valid ? p99 : null,
    useful_timely_cohort_rate_per_second: timely / config.measure_seconds,
    latency_population: 'all finished measured HTTP attempts, including errors; absent/dropped work has no invented latency',
    audit_complete: auditComplete, audit_errors: errors, slo_pass: slo,
    capacity_claim_eligible: slo && drops === 0 };
}

export function handleSummary(data) {
  const summary = { format_version: 1, ...summarizeMetrics(data, plan),
    metadata: { ...plan, plan_sha256: crypto.sha256(planRaw, 'hex'),
      execution: 'one local k6 process; single candidate; warm-up excluded; bounded grace is not offered-load duration',
      source_window: 'scenario.progress in [0,1), rechecked before POST; actual local iteration ID capped below rate*duration; dropped schedule slots are not reconstructed from iteration IDs' },
    raw_k6_summary: data };
  return { [summaryPath]: JSON.stringify(summary, null, 2),
    stdout: JSON.stringify({ output: summaryPath, ...summarizeMetrics(data, plan) }) + '\n' };
}
