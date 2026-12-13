/** Retrospective measured-window analysis; does not run or modify the benchmark. */
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

async function main() {
  const args = process.argv.slice(2);
  if (args.length === 1 && args[0] === '--help') {
    console.log('Usage: node scripts/analyze-worker-diagnostics.mjs --experiment DIR --output FILE');
    return;
  }
  const options = {};
  for (let index = 0; index < args.length; index += 2) {
    const key = args[index], value = args[index + 1];
    if (!['--experiment', '--output'].includes(key) || options[key] !== undefined || !value || value.startsWith('--')) {
      throw new Error('Provide --experiment DIR and --output FILE exactly once');
    }
    options[key] = value;
  }
  if (!options['--experiment'] || !options['--output']) throw new Error('--experiment and --output are required');
  const root = path.resolve(options['--experiment']);
  const output = path.resolve(options['--output']);
  if (fs.existsSync(output)) throw new Error('Refusing to overwrite an earlier analysis');
  const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
  const relative = name => path.relative(process.cwd(), name).split(path.sep).join('/');
  const summaryPath = path.join(root, 'experiment.json');
  const summaryBytes = fs.readFileSync(summaryPath);
  const summary = JSON.parse(summaryBytes);
  if (!Array.isArray(summary.experiment?.workers) || !summary.experiment.workers.length) {
    throw new Error('Experiment must identify at least one worker');
  }
  const lo = summary.measurement_clock.measure_start_monotonic_ns;
  const hi = summary.measurement_clock.measure_end_monotonic_ns;
  function integer(value, name) {
    if (!Number.isSafeInteger(value) || value < 0) throw new Error(`${name} is not a safe nonnegative integer`);
    return value;
  }
  integer(lo, 'window start'); integer(hi, 'window end');
  if (hi <= lo) throw new Error('Measurement window is not positive');

  function distribution(values) {
    const ordered = values.slice().sort((a, b) => a - b);
    const n = ordered.length;
    const quantile = p => n ? ordered[Math.ceil(p * n) - 1] : null;
    return { n, mean: n ? ordered.reduce((a, b) => a + b, 0) / n : null,
      p50: quantile(.5), p95: quantile(.95), p99: quantile(.99), max: n ? ordered.at(-1) : null };
  }

  const stageValues = Object.fromEntries([
    'consume', 'validation', 'transform', 'model_wrapper', 'postprocess', 'result_encoding',
    'enqueue', 'delivery_poll', 'flush', 'commit', 'whole_batch',
    'post_commit_to_next_nonempty_consume',
  ].map(name => [name, []]));
  const batchSizes = [], workers = {}, native = [], inputFiles = [];
  let fullBatches = 0, consumed = 0, scored = 0, boundaryBatches = 0, negativeGaps = 0;

  for (const worker of summary.experiment.workers) {
    let previousCommit = null;
    const pid = integer(worker.pid, 'worker PID');
    if (!pid || workers[pid]) throw new Error('Worker PIDs must be positive and distinct');
    workers[pid] = { full_batches: 0, consumed: 0, native: { producer: [], consumer: [] } };
    if (typeof worker.diagnostics_file !== 'string') throw new Error('Worker telemetry filename missing');
    const portableName = path.posix.basename(worker.diagnostics_file.replaceAll('\\', '/'));
    if (!portableName || portableName === '.' || portableName === '..') throw new Error('Invalid worker telemetry filename');
    // A copied experiment must not accidentally read the old absolute location.
    const telemetryPath = path.join(root, portableName);
    const digest = crypto.createHash('sha256');
    const stream = fs.createReadStream(telemetryPath);
    stream.on('data', chunk => digest.update(chunk));
    const lines = readline.createInterface({ input: stream, crlfDelay: Infinity });
    for await (const line of lines) {
      const record = JSON.parse(line);
      if (record.pid !== pid || record.bundle_id !== summary.bundle_id) throw new Error('Worker identity changed');
      if (record.kind === 'worker_batch') {
        const start = integer(record.consume_start_ns, 'consume start');
        const returned = integer(record.consume_return_ns, 'consume return');
        const commitEnd = integer(record.stages.commit.last_end_ns, 'commit end');
        const consumeDuration = integer(record.consume_duration_ns, 'consume duration');
        if (returned < start || commitEnd < returned || consumeDuration !== returned - start) {
          throw new Error('Incoherent consume/commit timing boundaries');
        }
        for (const name of ['validation', 'result_encoding', 'enqueue', 'delivery_poll', 'flush', 'commit']) {
          const span = record.stages[name];
          if (!span || typeof span !== 'object') throw new Error(`Required ${name} span missing`);
          const first = integer(span.first_start_ns, `${name} start`);
          const last = integer(span.last_end_ns, `${name} end`);
          const total = integer(span.total_ns, `${name} duration`);
          if (first < returned || last < first || last > commitEnd || total > last - first) {
            throw new Error(`Incoherent ${name} span boundaries`);
          }
        }
        const inside = start >= lo && commitEnd < hi;
        if (inside) {
          if (record.status !== 'committed') throw new Error('Uncommitted selected batch');
          integer(record.consumed_count, 'consumed count'); integer(record.outcomes.scored, 'scored count');
          if (!record.consumed_count || record.outcomes.scored > record.consumed_count) throw new Error('Incoherent batch row counts');
          fullBatches++; consumed += record.consumed_count; scored += record.outcomes.scored;
          workers[pid].full_batches++; workers[pid].consumed += record.consumed_count;
          batchSizes.push(record.consumed_count);
          stageValues.consume.push(consumeDuration / 1e6);
          for (const name of ['validation', 'result_encoding', 'enqueue', 'delivery_poll', 'flush', 'commit']) {
            stageValues[name].push(integer(record.stages[name].total_ns, `${name} duration`) / 1e6);
          }
          stageValues.transform.push(integer(record.prediction.transform_total_ns, 'transform duration') / 1e6);
          stageValues.model_wrapper.push(integer(record.prediction.model_call_total_ns, 'model duration') / 1e6);
          stageValues.postprocess.push(integer(record.prediction.postprocess_total_ns, 'postprocess duration') / 1e6);
          stageValues.whole_batch.push((commitEnd - start) / 1e6);
          if (previousCommit !== null && previousCommit >= lo && previousCommit <= start) {
            stageValues.post_commit_to_next_nonempty_consume.push((start - previousCommit) / 1e6);
          } else if (previousCommit !== null && previousCommit > start) negativeGaps++;
        } else if (returned >= lo && returned < hi) boundaryBatches++;
        previousCommit = commitEnd;
      } else if (record.kind === 'native_stats') {
        const observed = integer(record.callback_observed_ns, 'native callback observation');
        if (observed >= lo && observed < hi) {
          native.push(record);
          workers[pid].native[record.client_role].push(record);
        }
      } else throw new Error('Unexpected diagnostic record kind');
    }
    inputFiles.push({ pid, path: relative(telemetryPath), sha256: digest.digest('hex') });
  }

  const nativeReport = {};
  for (const role of ['producer', 'consumer']) {
    const rows = native.filter(row => row.client_role === role);
    const report = { callback_frames: rows.length };
    for (const field of ['replyq', 'msg_cnt', 'msg_size']) {
      report[field] = distribution(rows.map(row => row.client[field]).filter(value => typeof value === 'number'));
    }
    report.fetchq_cnt = distribution(rows.map(row => row.partition_totals.fetchq_cnt));
    const brokers = rows.flatMap(row => Object.values(row.brokers));
    for (const field of ['outbuf_cnt', 'waitresp_cnt', 'outbuf_msg_cnt', 'waitresp_msg_cnt']) {
      report[field] = distribution(brokers.map(row => row[field]).filter(value => typeof value === 'number'));
    }
    for (const metric of ['int_latency', 'outbuf_latency', 'rtt']) {
      const windows = brokers.map(row => row[metric]).filter(value => value && value.cnt > 0);
      const samples = windows.reduce((n, window) => n + window.cnt, 0);
      report[metric] = {
        native_windows: windows.length, native_samples: samples,
        sample_weighted_mean_us: samples ? windows.reduce((n, window) => n + window.avg * window.cnt, 0) / samples : null,
        distribution_of_window_p99_us: distribution(windows.map(window => window.p99).filter(value => typeof value === 'number')),
        observed_window_max_us: windows.length ? Math.max(...windows.map(window => window.max)) : null,
      };
    }
    report.cumulative_counter_deltas = {};
    report.counter_deltas_available = Object.values(workers).every(worker => worker.native[role].length >= 2);
    report.counter_coverage_note = report.counter_deltas_available ?
      'First/last selected frames available for every worker' :
      'Fewer than two selected frames for at least one worker; deltas are unavailable, not zero';
    for (const field of ['req_timeouts', 'txerrs', 'txretries', 'rxerrs', 'disconnects']) {
      if (!report.counter_deltas_available) {
        report.cumulative_counter_deltas[field] = null;
        continue;
      }
      let delta = 0;
      for (const worker of Object.values(workers)) {
        const sequence = worker.native[role];
        const firstKeys = Object.keys(sequence[0].brokers).sort();
        const lastKeys = Object.keys(sequence.at(-1).brokers).sort();
        if (JSON.stringify(firstKeys) !== JSON.stringify(lastKeys)) throw new Error('Broker handles changed within selected native frames');
        const first = Object.values(sequence[0].brokers).reduce((n, broker) => n + (broker[field] ?? 0), 0);
        const last = Object.values(sequence.at(-1).brokers).reduce((n, broker) => n + (broker[field] ?? 0), 0);
        if (last < first) throw new Error('Cumulative native counter reset');
        delta += last - first;
      }
      report.cumulative_counter_deltas[field] = delta;
    }
    nativeReport[role] = report;
  }

  const coverage = {};
  for (const [pid, worker] of Object.entries(workers)) {
    coverage[pid] = { full_batches: worker.full_batches, consumed: worker.consumed, native: {} };
    for (const role of ['producer', 'consumer']) {
      const sequence = worker.native[role];
      coverage[pid].native[role] = {
        frames: sequence.length,
        first_callback_offset_seconds: sequence.length ? (sequence[0].callback_observed_ns - lo) / 1e9 : null,
        last_callback_offset_seconds: sequence.length ? (sequence.at(-1).callback_observed_ns - lo) / 1e9 : null,
        inter_callback_seconds: distribution(sequence.slice(1).map((row, index) =>
          (row.callback_observed_ns - sequence[index].callback_observed_ns) / 1e9)),
      };
    }
  }

  const scriptPath = fileURLToPath(import.meta.url);
  const report = {
    format_version: 1,
    provenance: { created_at_utc: new Date().toISOString(), node_version: process.version,
      analysis_script_path: relative(scriptPath), analysis_script_sha256: hash(fs.readFileSync(scriptPath)),
      experiment_summary_path: relative(summaryPath), experiment_summary_sha256: hash(summaryBytes),
      worker_telemetry_files: inputFiles,
      recorded_production_source_tree_sha256: summary.experiment.source_tree.sha256,
      bundle_id: summary.bundle_id, data_sha256: summary.source_sha256 },
    population: {
      measurement_start_monotonic_ns: lo, measurement_end_monotonic_ns: hi,
      duration_seconds: (hi - lo) / 1e9,
      batch_rule: 'consume_start >= measurement_start and commit_end < measurement_end; complete batches only',
      weighting: 'one observation per selected consumed batch, not record weighted',
      source_cohort_note: 'Temporal worker population, not a join on measured-source IDs; boundary spillover can differ from source-cohort counts',
      native_rule: 'callback_observed_ns inside the half-open measurement window',
      native_window_note: 'Native histogram windows and callback lag can overlap measurement boundaries; not exact isolated request populations',
      native_broker_note: 'All native broker handles, including coordinator handles; not deduplicated by physical broker',
    },
    selected: { full_batches: fullBatches, consumed, scored, boundary_batches_excluded: boundaryBatches },
    realized_batch_size_unweighted: distribution(batchSizes),
    stage_ms_unweighted_batches: Object.fromEntries(Object.entries(stageValues).map(([key, values]) => [key, distribution(values)])),
    coverage, native: nativeReport, negative_post_commit_gaps: negativeGaps,
    interpretation: {
      post_commit_gap: 'Includes diagnostic record flush, loop bookkeeping, stop checks and possible empty consume calls; not pure diagnostic I/O',
      model_span: 'Feature transform, model wrapper and postprocess are separate; wrapper is not pure native C execution',
      native_statistics: 'Sampled queue gauges and native window latency summaries; window p99 values are not pooled RPC p99s',
      counters: 'Cumulative-counter deltas between first/last selected native callbacks; not a claim about all time outside those boundaries',
      quantiles: 'Do not add component quantiles; callback observations can overlap client-call spans',
      validity: 'Descriptive diagnostic analysis only; empty or valid telemetry populations do not establish capacity or source fidelity',
    },
    source_evidence: { experiment_claim_valid: summary.claim_valid ?? null,
      delivery_accounting_valid: summary.delivery_accounting_valid ?? null,
      arrival_fidelity_valid: summary.arrival_fidelity?.valid ?? null },
  };
  fs.mkdirSync(path.dirname(output), { recursive: true });
  fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' });
  console.log(JSON.stringify({ output, selected: report.selected,
    analysis_script_sha256: report.provenance.analysis_script_sha256,
    report_sha256: hash(fs.readFileSync(output)) }));
}

await main().catch(error => {
  console.log(JSON.stringify({ ok: false, error: error.message }));
  process.exitCode = 1;
});
