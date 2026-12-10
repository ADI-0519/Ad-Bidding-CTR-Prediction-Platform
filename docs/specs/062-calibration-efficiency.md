# Spec 062: matched encoded-inference calibration cost component

Status: implemented and validated; the original study's CPU-eight setup was
rejected before measurement. A [separately declared CPU-zero component](063-available-cpu-calibration-component.md)
completed on the fitted study bundles; [results and limitations](../results/CALIBRATION_STUDY.md)
remain distinct from the original failed combined execution.
A component measurement is not
HTTP/Kafka throughput, maximum serving capacity or a complete quality frontier.

## Shared implementation and matched inputs

`benchmark_calibration_bundles` accepts named bundle paths and optional predictor
names. It uses only the checksum-verified `ModelBundle.predict_encoded` scoring
path. All cases must share exact encoder, native-tree and LR-coefficient bytes;
these are frozen-base comparisons, not different trained base models. Transform
provided feature dictionaries once, outside timing; reuse identical CSR slices
for each declared batch. Never read Criteo files, labels or confirmation inputs.

Before warm-up/timing, exclusively create a generation and retain configuration,
bundle/artifact/input/source identities, environment and the complete schedule.
The plan's trust anchor is its intended canonical bytes before publication;
carry that original hash into the result. Recheck it after affinity restoration,
aggregation and pending-result publication rather than accepting a fresh hash
of a plan modified by those hooks.
Keep all bundles loaded; artifact/calibrator bytes are case-specific, but RSS is
sampled for the whole process and is not independently attributable model memory.

Use existing complete-block randomization: every case occurs once per block,
seed plus batch size gives a deterministic separate schedule. Equal replication
does not imply exact position/pairwise counterbalancing for five blocks/nine cases.
Publish actual order; do not sort models by observed timing or choose a subset.
Seal each intended canonical observation block before publication in an independent
immutable descriptor. Read each block once for aggregation, checking that exact
byte sequence against its intended hash/length, then its case/batch/repeat identity,
predictor, declared call counts and finite nonnegative integer wall/CPU arrays.
Never silently reseal edited/truncated observations into a completed result.

## Fixed measured component

Declared defaults: seed 20261209, five blocks, 200 measured calls/case/block,
20 excluded warm-up calls, batches one and 64, CPU eight. Original feature rows
are provided by the controller from calibration data; no feature transform,
cold load, transport, persistence or deadline accounting is inside call timings.
Record wall and process-CPU nanoseconds per call, block aggregates and sampled
whole-process RSS. Per-request values divide encoded-call time by batch size;
they are amortized component costs, not individual network latency. Preserve
block variability; call quantiles do not create independent statistical trials.
Process-CPU accounting may be quantized despite advertised clock resolution.
Keep raw call CPU observations, including zeros, but report block CPU per row;
zero measured call CPU is not zero work. Block CPU includes common loop/clock
bookkeeping and excludes warm-up, RSS sampling and artifact publication.

The real calibration-study protocol overrides the library default with **2,000
calls/case/block**, fixed before data acquisition or any real component result,
to reduce CPU-accounting quantization. That is 181,800 total calls including
warm-up and 5,908,500 encoded row evaluations across the nine cases and two
batch sizes. It remains within the declared component resource limits; it is
not a post-result attempt to obtain a favourable timing difference.

Require `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, and `OPENBLAS_NUM_THREADS` equal one
before setup. They are recorded requested native settings, not audited OS quotas.
Set/verify this process's single-CPU allowance only if it is a subset of inherited
placement. Verify before/after each case; fail on drift without automatic repin.
Restore the original own mask in final cleanup. Placement is sampled, nonexclusive
and not continuous enforcement, idle-host proof or a CPU quota guarantee.

Bounds: one to sixteen named cases, at most 4,096 provided rows, one to eight
unique batch sizes in 1..512, at most twenty blocks, 10,000 measured calls and
1,000 warm-ups per case/block. Independently cap total API calls at 500,000 and
scored rows at 20,000,000, both including warm-up work. Reject booleans/non-integer controls.

## Failure and publication

Do not overwrite, retry, replace failed cases or mutate bundles. Source and all
declared bundle bytes must still match after timing. Keep completed block data
and failure metadata, never success, when setup/inference/drift/restore/seal checks
fail. Diagnostic or restoration errors must not replace an existing primary
exception. Publishing a final result requires successful actor restoration,
source/bundle integrity and complete scheduled observations. No timing result
changes the calibration controller's log-loss-only selection rule.

Required tests use tiny calls: deterministic complete-block order, shared encoder
once, correct predictor routing, input/control bounds, incompatible bundles,
exclusive outputs, inference failure, drift and restoration/failure precedence.
At least one actual tiny trained bundle exercises the public encoded scoring API.
Test timings are correctness fixtures, never research performance evidence.

## Local implementation checks

The initial acceptance import failed before the module existed. Later targeted
RED cases reproduced missing publication-failure receipts and silently resealed
plan edits before their repairs. Independent review additionally reproduced
successful publication from truncated observation arrays; six new RED cases
covered altered raw blocks and malformed intended call arrays/identity before
the intended-byte seal and schema repairs. Three further RED cases covered plan
edits at initial publication, restoration and pending-result publication before
the original-plan seal repair. The focused suite passes 32 tests,
including actual tiny trained-bundle inference. Ruff checks
and formatting pass. No real-data component timing or source acquisition was
performed by this increment; broader validation/review remains separate.
