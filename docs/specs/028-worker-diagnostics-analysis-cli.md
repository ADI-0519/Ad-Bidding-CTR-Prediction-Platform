# Spec 028: reusable independent worker-diagnostics analysis

Status: specified. This public Node.js analysis is outside the production inference kernel.

- **CLI-1:** `node scripts/analyze-worker-diagnostics.mjs --experiment DIR --output FILE` reads the specified closed experiment and writes a new JSON report. Both paths are required; do not infer a particular experiment. Refuse an existing output and never modify experiment files. Failures return nonzero with a concise JSON error.
- **PATH-1:** Resolve recorded worker telemetry against the supplied experiment directory. Archived experiments may contain stale absolute paths; prefer the matching local telemetry basename rather than accidentally reading the old experiment. Never follow a recorded path outside the supplied experiment.
- **TIME-1:** Preserve the half-open measured window, full-batch containment and callback-filtered native populations. Validate every used application monotonic value as a safe nonnegative JavaScript integer and reject backwards/incoherent consume or stage boundaries. Do not substitute zero for malformed/missing required timing.
- **EMPTY-1:** An empty temporal cohort produces counts of zero and null stage statistics, not plausible zero-duration observations. Native counter deltas without two selected frames per worker/role are null with explicit unavailable coverage, not fabricated zero errors. Empty analysis is not a capacity or diagnostic-coverage pass.
- **PROV-1:** Bind the public analysis script's bytes, experiment summary and each resolved telemetry file by SHA256. Preserve the recorded production/model/data identities and population/clock/overlap caveats. This is independent descriptive analysis, not new inference logic or authenticity proof.

Acceptance runs the actual JavaScript CLI on tiny temporary experiments: portable archived paths, exact stage population, malformed/unsafe timing, an empty cohort, missing arguments and refusal to overwrite. Tests explicitly skip if Node.js is unavailable. The old v2 local analysis/script remain immutable; a new artifact and curated public copy use the public CLI and its new script fingerprint.
