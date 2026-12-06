#!/usr/bin/env node
/** Independent normal-benchmark recount, outside the measured Python kernel. */
import fs from "node:fs";
import readline from "node:readline";

const SCOPE = "Independent streaming source/ACK/result recount; exact safe-integer monotonic timing only. " +
  "Nanosecond epoch precision/deadline equality, monitor health, authenticity and capacity certification are NOT validated.";
const FLOAT_TOLERANCE = 1e-9;

function safeNs(value, field, { nullable = false, positive = false } = {}) {
  if (nullable && value === null) return null;
  if (!Number.isSafeInteger(value) || value < (positive ? 1 : 0)) {
    throw new Error(`${field} must be a ${positive ? "positive" : "nonnegative"} safe integer`);
  }
  return value;
}

function text(value, field) {
  if (typeof value !== "string" || value.trim() === "") throw new Error(`${field} must be nonblank text`);
  return value;
}

function resultPayload(value) {
  if (typeof value !== "string" || !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value)) {
    throw new Error("result payload is not canonical base64");
  }
  const bytes = Buffer.from(value, "base64");
  if (bytes.toString("base64") !== value) throw new Error("result payload is not canonical base64");
  const decoded = JSON.parse(bytes.toString("utf8"));
  if (!decoded || decoded.schema_version !== 1) throw new Error("unsupported result schema version");
  return decoded;
}

export async function auditTrace(tracePath, summary, maxEvents = 2_000_000) {
  if (!Number.isSafeInteger(maxEvents) || maxEvents < 1 || maxEvents > 2_000_000) {
    throw new Error("identity bound must be within [1,2000000]");
  }
  const runId = text(summary.run_id, "summary.run_id");
  const bundleId = text(summary.bundle_id, "summary.bundle_id");
  const clock = summary.measurement_clock ?? {};
  const start = safeNs(clock.measure_start_monotonic_ns, "measurement start");
  const end = safeNs(clock.measure_end_monotonic_ns, "measurement end");
  if (end <= start) throw new Error("measurement window must be positive");
  const durationSeconds = (end - start) / 1e9;
  const ttlNs = safeNs(summary.config?.ttl_ms * 1e6, "configured TTL", { positive: true });
  const configuredDurationNs = Math.trunc(summary.config.measure_seconds * 1e9);
  safeNs(configuredDurationNs, "configured measurement duration", { positive: true });
  if (configuredDurationNs !== end - start) throw new Error("configured duration differs from monotonic window");

  // Strings are indexed once. Dense numeric state avoids retaining decoded JSON
  // objects for the multi-gigabyte trace; maximum identity count is explicit.
  const identities = new Map();
  const names = [];
  const phase = new Uint8Array(maxEvents); // 0=no source, 1=warmup, 2=measure
  const sent = new Uint8Array(maxEvents);
  const attempted = new Uint8Array(maxEvents);
  const acknowledged = new Uint8Array(maxEvents);
  const enqueueError = new Uint8Array(maxEvents);
  const producerError = new Uint8Array(maxEvents);
  const statuses = new Uint8Array(maxEvents); // scored=1, expired=2, invalid=4
  const sentAt = new Float64Array(maxEvents);
  const firstScoreAt = new Float64Array(maxEvents);
  const firstProbability = new Float64Array(maxEvents);
  const scoreRecords = new Uint32Array(maxEvents);
  const expiryRecords = new Uint32Array(maxEvents);
  const errors = [];
  let errorCount = 0;
  const error = message => { errorCount++; if (errors.length < 100) errors.push(message); };
  const indexFor = id => {
    text(id, "event_id");
    let index = identities.get(id);
    if (index === undefined) {
      if (identities.size >= maxEvents) throw new Error(`unique identity bound exceeded (${maxEvents})`);
      index = identities.size;
      identities.set(id, index);
      names.push(id);
    }
    return index;
  };
  let lines = 0, foreignResults = 0, duplicateSources = 0, duplicateAcks = 0;
  const stream = fs.createReadStream(tracePath);
  const input = readline.createInterface({ input: stream, crlfDelay: Infinity });
  try {
    for await (const line of input) {
      lines++;
      if (lines > 10 * maxEvents + 10_000) throw new Error("raw-record safety bound exceeded");
      try {
        if (!line.trim()) throw new Error("blank trace line");
        const row = JSON.parse(line);
        if (row.kind === "gc_pause") continue;
        if (row.kind === "source") {
          const index = indexFor(row.event_id);
          if (!['warmup', 'measure'].includes(row.phase)) throw new Error("unknown source phase");
          const scheduled = safeNs(row.scheduled_monotonic_ns, "source scheduled timestamp");
          const sentNs = safeNs(row.sent_monotonic_ns, "source send timestamp", { nullable: true });
          const attemptedNs = row.attempted_monotonic_ns === undefined ? null :
            safeNs(row.attempted_monotonic_ns, "source attempt timestamp", { nullable: true });
          if (row.phase === "measure" && !(start <= scheduled && scheduled < end)) {
            error(`measured source scheduled outside window: ${row.event_id}`);
          }
          if (sentNs !== null && sentNs < scheduled) error(`source sent before schedule: ${row.event_id}`);
          if (phase[index]) {
            duplicateSources++;
            error(`duplicate source identity: ${row.event_id}`);
            continue;
          }
          phase[index] = row.phase === "measure" ? 2 : 1;
          sent[index] = Number(sentNs !== null);
          sentAt[index] = sentNs ?? 0;
          attempted[index] = Number(attemptedNs !== null || sentNs !== null);
          enqueueError[index] = Number(row.enqueue_error !== undefined && row.enqueue_error !== null);
        } else if (row.kind === "input_ack") {
          const index = indexFor(row.event_id);
          const stamp = safeNs(row.acked_monotonic_ns, "input ACK timestamp", { nullable: true });
          if (row.error === null) {
            if (stamp === null) throw new Error("successful ACK lacks monotonic timestamp");
            if (acknowledged[index]) {
              duplicateAcks++;
              error(`duplicate ACK identity: ${row.event_id}`);
            }
            acknowledged[index] = 1;
          } else {
            text(row.error, "input ACK error");
            producerError[index] = 1;
          }
        } else if (row.kind === "result") {
          const observed = safeNs(row.observed_monotonic_ns, "result observation timestamp");
          const result = resultPayload(row.payload_b64);
          if (text(result.run_id, "result run_id") !== runId) {
            foreignResults++;
            continue;
          }
          const index = indexFor(result.event_id);
          if (result.bundle_id !== bundleId) {
            error(`result bundle mismatch: ${result.event_id}`);
            continue;
          }
          if (safeNs(result.ttl_ns, "result TTL", { positive: true }) !== ttlNs) {
            error(`result TTL mismatch: ${result.event_id}`);
            continue;
          }
          if (result.timings?.scoring_ns !== undefined) safeNs(result.timings.scoring_ns, "scoring duration");
          if (result.status === "scored") {
            const probability = result.probability;
            if (typeof probability !== "number" || !Number.isFinite(probability) || probability < 0 || probability > 1) {
              throw new Error("scored probability must be finite within [0,1]");
            }
            if (scoreRecords[index] && firstProbability[index] !== probability) {
              error(`conflicting probabilities: ${result.event_id}`);
            }
            if (!scoreRecords[index] || observed < firstScoreAt[index]) firstScoreAt[index] = observed;
            firstProbability[index] = probability;
            scoreRecords[index]++;
            statuses[index] |= 1;
          } else if (result.status === "expired" || result.status === "invalid") {
            if (result.probability !== null) throw new Error("terminal result carries a probability");
            statuses[index] |= result.status === "expired" ? 2 : 4;
            if (result.status === "expired") expiryRecords[index]++;
          } else throw new Error("unsupported result status");
        } else throw new Error(`unsupported trace kind: ${row.kind}`);
      } catch (failure) {
        throw new Error(`line ${lines}: ${failure.message}`);
      }
    }
  } finally {
    input.close();
    stream.destroy();
  }

  const counts = { scheduled: 0, attempted: 0, sent: 0, input_acknowledged: 0, unsent: 0,
    enqueue_failed: 0, producer_errors: 0, completed: 0, timely: 0, goodput_completions: 0,
    window_completions: 0, expired: 0, invalid: 0, duplicate_scores: 0, mixed_outcomes: 0,
    foreign_results: foreignResults };
  const missing = [], unknownAck = [], unknownSource = [];
  const latencies = new Float64Array(identities.size);
  let scoredCount = 0, duplicateExpiry = 0;
  for (let index = 0; index < identities.size; index++) {
    if (!phase[index]) {
      unknownSource.push(names[index]);
      error(`output or ACK without a source record: ${names[index]}`);
      continue;
    }
    if (phase[index] !== 2) continue;
    counts.scheduled++;
    counts.attempted += attempted[index];
    counts.sent += sent[index];
    counts.unsent += Number(!sent[index]);
    counts.input_acknowledged += acknowledged[index];
    counts.enqueue_failed += enqueueError[index];
    counts.producer_errors += producerError[index];
    if (acknowledged[index] && !statuses[index]) missing.push(names[index]);
    if (sent[index] && !acknowledged[index]) unknownAck.push(names[index]);
    if (!sent[index] && (acknowledged[index] || statuses[index])) error(`unsent identity has ACK/output: ${names[index]}`);
    counts.invalid += Number(Boolean(statuses[index] & 4));
    counts.mixed_outcomes += Number((statuses[index] & 3) === 3);
    counts.expired += Number(Boolean(statuses[index] & 2) && !(statuses[index] & 1));
    counts.duplicate_scores += Math.max(0, scoreRecords[index] - 1);
    duplicateExpiry += Math.max(0, expiryRecords[index] - 1);
    if (!(statuses[index] & 1)) continue;
    const latency = firstScoreAt[index] - sentAt[index];
    if (latency < 0) error(`negative source-to-result latency: ${names[index]}`);
    latencies[scoredCount++] = latency;
    counts.completed++;
    const timely = latency <= ttlNs;
    counts.timely += Number(timely);
    if (start <= firstScoreAt[index] && firstScoreAt[index] < end) {
      counts.window_completions++;
      counts.goodput_completions += Number(timely);
    }
  }
  const ordered = latencies.subarray(0, scoredCount).sort();
  const quantile = p => scoredCount ? ordered[Math.ceil(p * scoredCount) - 1] / 1e6 : null;
  missing.sort(); unknownAck.sort(); unknownSource.sort();
  const actual = { counts,
    latency_ms: { p50: quantile(0.5), p95: quantile(0.95), p99: quantile(0.99) },
    rates_per_second: { scheduled: counts.scheduled / durationSeconds,
      attempted: counts.attempted / durationSeconds, sent: counts.sent / durationSeconds,
      input_acknowledged_cohort: counts.input_acknowledged / durationSeconds,
      completed_in_window: counts.window_completions / durationSeconds,
      deadline_valid_goodput: counts.goodput_completions / durationSeconds },
    service_deadline_success: counts.sent ? counts.timely / counts.sent : null,
    workload_fulfillment: counts.scheduled ? counts.timely / counts.scheduled : null,
    missing_acknowledged_ids: missing, unknown_ack_ids: unknownAck };
  const mismatches = [];
  const compare = (field, observed, expected) => {
    const matches = observed === expected || (typeof observed === "number" && typeof expected === "number" &&
      Number.isFinite(expected) && Math.abs(observed - expected) <= FLOAT_TOLERANCE);
    if (!matches) mismatches.push({ field, actual: observed, expected: expected ?? null });
  };
  for (const [field, observed] of Object.entries(counts)) compare(`counts.${field}`, observed, summary.counts?.[field]);
  for (const [field, observed] of Object.entries(actual.latency_ms)) compare(`latency_ms.${field}`, observed, summary.latency_ms?.[field]);
  for (const [field, observed] of Object.entries(actual.rates_per_second)) compare(`rates_per_second.${field}`, observed, summary.rates_per_second?.[field]);
  for (const field of ["service_deadline_success", "workload_fulfillment"]) compare(field, actual[field], summary[field]);
  for (const field of ["missing_acknowledged_ids", "unknown_ack_ids"]) {
    const expected = summary[field];
    if (!Array.isArray(expected) || JSON.stringify(actual[field]) !== JSON.stringify([...expected].sort())) {
      mismatches.push({ field, actual_count: actual[field].length, expected_count: expected?.length ?? null });
    }
  }
  return { ok: errorCount === 0 && mismatches.length === 0, actual, errors, error_count: errorCount, mismatches,
    diagnostics: { trace_lines: lines, unique_ids_including_warmup: identities.size,
      duplicate_source_records: duplicateSources, duplicate_ack_records: duplicateAcks,
      duplicate_expiry_records: duplicateExpiry, unknown_source_ids: unknownSource,
      max_events: maxEvents, float_absolute_tolerance: FLOAT_TOLERANCE },
    summary_claim_valid: summary.claim_valid ?? null, scope: SCOPE,
    latency_population: "unique measured-phase scored outcomes observed at collector; expiry excluded",
    goodput_population: "timely measured-cohort outcomes observed inside the half-open measurement window" };
}

async function main() {
  const args = process.argv.slice(2);
  if (args.includes("--help")) {
    console.log("Usage: node scripts/audit-trace.mjs --trace observations.jsonl --summary experiment.json [--max-events 2000000]");
    return;
  }
  try {
    const options = {};
    for (let index = 0; index < args.length; index += 2) {
      const name = args[index];
      if (!["--trace", "--summary", "--max-events"].includes(name) || options[name] !== undefined || !args[index + 1]) {
        throw new Error("provide --trace and --summary paths, with optional --max-events bound");
      }
      options[name] = args[index + 1];
    }
    if (!options["--trace"] || !options["--summary"]) throw new Error("--trace and --summary are required");
    const summary = JSON.parse(await fs.promises.readFile(options["--summary"], "utf8"));
    const report = await auditTrace(options["--trace"], summary, options["--max-events"] === undefined ? 2_000_000 : Number(options["--max-events"]));
    console.log(JSON.stringify(report));
    process.exitCode = report.ok ? 0 : 1;
  } catch (failure) {
    console.log(JSON.stringify({ ok: false, errors: [failure.message], mismatches: [], scope: SCOPE }));
    process.exitCode = 2;
  }
}

await main();
