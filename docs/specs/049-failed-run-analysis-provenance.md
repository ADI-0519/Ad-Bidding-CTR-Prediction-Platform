# Spec 049: retain failed-run observations with explicit provenance

Status: analysis-only repair specified during the frozen formal study on 2026-12-08. The campaign was subsequently found interrupted after sixteen closed cases, with one partial and three unstarted cases. The recorded native actors are no longer running; an independent pre-repair check preserved and matched all 115 frozen files. The following interrupted-campaign execution boundary releases only reporting code, not experimental inputs or results.

## Problem and scope

[Spec 048](048-selected-model-paired-study.md) requires every available finite invalid observation to remain descriptive evidence. However, [the analyzer](../../ctr_platform/analysis.py) currently returns immediately when a scheduled run has no normal experiment summary. [The experiment controller](../../ctr_platform/experiment.py) can save a measurement summary and subsequently fail cleanup, leaving a failure record with actual experiment metadata but no normal experiment summary. Such observations are lost by that early return.

The inspected small failure records have the actual shape `{"error": string, "experiment": object}`; fatal paths may additionally record `phase`. Their experiment object contains requested controls, runtime, code identity, broker evidence, verified worker identities and resource-monitor metadata. It does not supply a measurement window. A queue-exhaustion failure may have no measurement summary at all.

This repair changes postprocessing only. It does not change the experimental endpoints, source/SLO gates, treatment selection, pairing, statistics, drain duration, runtime code or missing-outcome classification. It must never create a replacement experiment artifact, rewrite raw inputs or turn a controller failure into a qualified run.

## Artifact selection and state

1. A present normal experiment summary remains the primary measurement artifact, using the existing parser. Do not silently replace a malformed normal artifact with a cleaner fallback. If an actual failure record or matching controller record says the run failed, retain that failure independently of the measurement's audit flag.
2. Only when the normal experiment summary is absent, inspect the scheduled directory's actual failure record and actual measurement summary. A failure with a saved measurement enables the failed-run fallback. The summary provides measurements and its own measurement clock; `failure.experiment` provides only metadata actually recorded there.
3. Failure plus no saved measurement is an explicitly failed run without measurement evidence. Scalar metrics and score support remain null/unknown, not zero. Do not recover metrics from trace fragments, error strings, planned durations or neighboring runs in this increment.
4. Neither a failure record nor a normal summary means incomplete scheduled evidence. An orphan measurement file does not establish successful controller completion. Missing scheduled runs remain in the planned denominator and are never imputed.
5. Missing, malformed or conflicting metadata cannot become a valid comparison. Preserve independently parseable finite measurements with explicit artifact/control errors; never fill absent actual identities, runtime, broker fingerprints, requested controls or process IDs from the plan/current host.

Every fallback row is explicitly controller-failed and `valid=false`, regardless of a true measurement-local `claim_valid`. Preserve that recorded flag separately as measurement-audit evidence, with its origin stated; it is not a controller success flag. Keep failure reasons visible even if metric/resource parsing also fails. Actual controller failures must not be overwritten by generic resource-invalid status text.

## Reuse, provenance and integrity

- Use one existing metric/support/control/resource extraction path for normal and fallback inputs. A small artifact-selection step may supply an analysis-only view of measurement fields and recorded experiment metadata, without serializing a synthetic experiment summary. Do not duplicate goodput, quantile, loss, CPU or eligibility mathematics.
- For each scheduled row, record a clear measurement origin (`experiment_summary`, `failed_measurement_summary` or absent), metadata origin and controller-failure origin. Seal every consumed measurement/failure/controller artifact with its relative path, byte length and exact-file SHA-256. Preserve the existing normal-summary checksum field for historical consumers. Resource evidence retains its existing seal. These seals establish which bytes were analyzed, not authenticity or independent timing correctness.
- A fallback must not receive an `experiment_sha256` for an experiment file that does not exist. Distinguish the original runtime code identity recorded in metadata from the later analyzer revision. Do not update the recorded source-tree identity to the repair's code hash.
- Conflicting fields in independently recorded artifacts must be reported, never silently merged by overwrite. Where a normal summary already has experiment metadata, retain it as the primary metadata source rather than replacing it with a failure object. Required equality/control checks remain in force.
- Keep existing path containment checks. A malformed input yields a bounded artifact error, not an exception that discards every other scheduled case. Do not copy large per-ID arrays into the derived report; retain their support counts using the existing validation rules.

## Metrics, resources and comparison eligibility

Available finite goodput, deadline fulfilment, scored-result p99 and valid support counts from a saved failed measurement remain descriptive observations. They enter the same all-available summaries and paired numeric differences as other invalid finite observations, never a newly selected valid-only subset. A missing p99 remains missing; unresolved work is not relabeled expired.

Resource analysis requires the actual measurement-clock window from the saved summary and the actual verified identities from recorded metadata. Existing half-open window, exact PID-set, per-PID monotonic-counter and endpoint-support checks remain unchanged. Source and observer costs remain separately scoped; thread observers are not additive processes. If the window or identities are absent/malformed, the affected resource metric is unknown/ineligible. Do not infer a window from run start/end or the planned duration. In particular, a no-summary failure cannot acquire measured CPU merely because a resource trace exists.

Controller failure is sufficient to keep every affected pair's `valid=false`, even if both numerical operands are available and their controls match. Record available, valid and missing pair counts distinctly. Preserve planned repetitions and all executed failures; no reruns or retrospective exclusions are introduced. Root/controller evidence completeness remains false when any scheduled controller failure/incomplete run exists. A descriptive finite delta and its interval are not a qualified optimization effect.

## Acceptance cases before implementation

Use tiny synthetic saved artifacts; no broker, model import, load test or actual formal trace is needed.

1. **Normal compatibility:** an unchanged normal experiment retains its metrics, aliases, provenance and eligibility. An absent fallback does not alter it.
2. **Cleanup failure with observations:** no normal experiment; saved measurement has finite goodput/p99/support and even `claim_valid=true`; failure contains matching actual metadata. Retain measurements and eligible resource values descriptively, seal both real inputs, record controller failure and keep run/all paired metrics invalid.
3. **Partial metric support:** a failed saved measurement has null/missing p99 but intact goodput and CPU. Preserve those independently; p99 alone is missing. Missing/invalid required metrics cannot make the run complete.
4. **No measurement:** failure plus resource trace but no saved measurement remains failed with null measurement metrics and no invented measured CPU interval. It must not be treated as all-expired or zero-throughput evidence.
5. **Incomplete/orphan:** a scheduled directory with neither normal summary nor failure remains incomplete, including when an unaccompanied measurement file exists. Planned counts do not shrink.
6. **Untrusted or conflicting metadata:** malformed failure metadata, absent identities/window, conflicting recorded controls and a changed broker fingerprint retain independent finite observations but cannot qualify comparisons or invent actual controls. The original failure reason survives secondary errors.
7. **No fallback masking:** a present malformed normal experiment is not silently substituted; coexisting explicit controller-failure evidence also cannot be ignored merely because a normal summary says true.
8. **Pairing and provenance:** one normal run and one failed run with finite metrics yield an available descriptive pair but zero valid pairs; missing metrics remain in metric-local missing lists. Input checksums and origin labels identify real files, no nonexistent experiment checksum is emitted, and all input bytes/mtimes remain unchanged.

## Execution boundary

After normal campaign completion **or independently verified runtime interruption**, preserve the original runtime manifest and all available raw inputs before any repair. Verify that no recorded experimental actor remains active. Do not fabricate final controller/cleanup receipts for an interrupted campaign or label its unstarted cases complete.

Then add the synthetic regressions first, record red/green validation, and regenerate analysis into a new output directory. Independent Node recounts may proceed in parallel only against closed immutable traces using the original frozen JavaScript auditor; Python reporting edits cannot alter their input files or auditor bytes. Partial runs without a closed summary remain explicitly unauditable. The pre-repair freeze proof must remain available separately from the changed analyzer revision.

Retain the original analyzer output if any. Publish the reporting-repair revision and both evidence provenance and failure counts; do not portray the repair as new runtime performance, a completed twenty-case campaign or improved experimental validity. This interruption-specific workflow amendment changes neither experiment gates nor statistical endpoints.
