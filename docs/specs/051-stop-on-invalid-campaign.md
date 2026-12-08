# Spec 051: opt-in stop after invalid campaign evidence

Status: implemented after observed spec-first/red-green validation; independent
review and root's wider integration checks remain separate gates.

## Observed lifecycle gap and scope

The study runner journals ordinary experiment failures and proceeds to the next
scheduled case. Failed experiments do not enter its successful topic-cleanup
branch. A subsequent case can therefore reuse a broker after a known invalid
capture/observer outcome and a retained failed namespace. This behavior remains
useful for legacy exploratory studies, but a fresh controlled confirmation needs
an explicit prospective fail-stop policy.

This change does not identify or fix the historical capture/monitor failure,
remove old namespaces, alter queue capacity, change SLO/fidelity thresholds, or
make a partial campaign a completed paired experiment.

## Configuration and stop policy

- Accept the top-level `stop_on_invalid_evidence` field, default `false`.
  Require an actual JSON boolean before creating the output directory, freezing
  the plan, running an experiment or deleting a topic. Preserve it in the plan.
- With the field absent or `false`, preserve existing execution and cleanup
  behavior, including continuing after ordinary failures or invalid claims.
- With `true`, stop the entire remaining campaign after the first ordinary
  experiment exception, normal return whose `claim_valid` is not exactly `true`
  (including a missing flag), or topic-cleanup exception. Do not run another case,
  repeat, replacement or retry. The full original schedule remains in the plan.
- An invalid normal return retains the returned namespace for forensic work:
  do not call topic deletion, and journal cleanup status `preserved` with reason
  `invalid_evidence_forensics`. An ordinary experiment exception already retains
  its experiment artifacts and namespace. Do not infer a namespace when no
  verified returned metadata exists.
- This is an evidence-validity policy, **not an SLO stop**. A normal
  `claim_valid: true` result continues even if deadline success is zero or scored
  p99 is absent. Existing requested cleanup still runs for evidence-valid cases.
- Keep `BaseException` handling unchanged: fatal audit cleanup and interruption
  rethrow, mark the study interrupted and retain uncompleted work. Do not turn a
  fatal exception into an ordinary fail-stop result.

## Journal and status

First finalize and exclusively write the triggering case's existing progress
journal; only then stop scheduling. If writing that journal fails, the existing
interruption path remains authoritative rather than claiming a clean stop.

For an ordinary policy stop, retain the triggering record in `runs`, report
`status: "stopped_on_invalid_evidence"`, and include a `stop` object identifying
the zero-based schedule index, case ID, repeat, relative output and reason
(`experiment_exception`, `invalid_claim`, or `topic_cleanup_failure`). Existing
failed/claim-valid fields retain their meaning: a normal invalid return is not
invented as an exception. The study is not marked interrupted, `incomplete` is
the number of unexecuted scheduled slots, and `all_evidence_valid` is false.
There is no successful-completion or pooled partial-block claim.

## Acceptance

Deterministic mocked-harness tests must show:

1. Non-boolean controls fail before output or experiment/deletion side effects;
   absence freezes `false`, explicit values freeze unchanged.
2. Legacy default and explicit `false` execute all four planned fixture slots
   despite an ordinary exception and an invalid normal result.
3. Strict ordinary failure writes its first progress record, then returns a
   stopped status with three incomplete slots and no later experiment/cleanup.
4. Strict normal false/missing/non-boolean claims preserve namespace metadata,
   perform no deletion and stop with a normal completed-but-invalid record.
5. Evidence-valid SLO misses execute all four slots and normal exact-namespace
   cleanup; no deadline-success, latency or expiry condition is added.
6. Strict cleanup failure stops nonfatally with the failed cleanup journal and
   three remaining slots; no next experiment starts.
7. Fatal audit cleanup still rethrows with all four fixture slots incomplete and
   the existing interrupted status, under both legacy and strict policy.

Tests and the implementation use the existing experiment, namespace validation,
exclusive artifact writes and schedule builder; no alternate harness or timed
load is needed for this lifecycle contract.

## Local validation evidence

Before implementation, the focused study suite returned 17 failures and 15
passes (including expanded subtests): the new option was unknown and its default
was absent from the plan. After implementation and boundary coverage, the focused
suite passed 23 tests and 13 subtests. Ruff check/format and whitespace checks
passed for the changed Python files. The additional boundaries retain prior
valid runs, prevent a final truthy-but-not-boolean invalid claim from producing
`all_evidence_valid`, and preserve interruption semantics if the triggering
progress journal cannot be written. No broker or timed load was started.
