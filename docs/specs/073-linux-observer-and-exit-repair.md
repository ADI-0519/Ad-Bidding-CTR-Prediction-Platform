# Spec 073: repair preflight instrumentation without changing the experiment

Status: prospective repair generation after a zero-load preflight failure.

## What failed before any scored requests

The first Linux pilot reached a healthy server with the expected bundle,
source, Epoll descriptor and resource limits. Docker's streaming stats output
included terminal-control sequences around JSON frames. The observer treated
the decorated line as plain JSON and failed before k6 was launched. All paired
cells and the soak remained unstarted; this is not a measured model/SLO failure.

A separate fresh six-second sleep-only container reproduced the output format.
The raw output is retained. No model, dataset, HTTP service or load generator
was involved in that reproduction.

The pilot's stopped container returned 143 after planned SIGTERM. Read-only
post-stop logs showed completed application shutdown and finished server process.
The original operator's exit-zero-only rule misclassified that completed Unix
shutdown. The original pilot and all its original receipts remain unchanged.

## Narrow producer repairs

The stats reader may remove only the observed terminal decoration at frame
boundaries and skip recognized control-only refresh lines. Retain raw input,
timestamps and parsing errors under existing byte bounds. Malformed/unknown
content, wrong container identities, stale metrics and missing fields still
fail. Never manufacture resource observations or replace failures with zeros.

After stopping the exact verified owned container, capture its final logs and
inspect state. Exit zero or 143 can count as clean only with completed
application/server shutdown evidence, stopped state and no OOM/forced kill or
grace-period-exhaustion evidence. Exit 137, missing closure logs or unclosed
actors remain failures. Resource-profile failures still invalidate the cell;
they cannot prevent cleanup of an otherwise proven owned actor.

## One separately declared generation

Generation two inherits the exact model identities, fit, configuration and
schedule from original model-binding plan
`56035bc9d92505386e947a072996f86b95f2e5c0c8527dec20a665c9603ad502`,
which was bound before final-label access and published in commit `6f16f06`.
The public [model freeze](../results/budget-serving-protocol-freeze.json) is an
additional anchor. The original complete model/fit/protocol/source hashes must
still match; only the explicitly reviewed operator revision and new execution
wrapper may differ. The new prepare receipt must describe inherited original
pre-confirmation binding, not falsely claim that confirmation is still unopened.

No model fitting, parameter selection, recalibration, feature/corpus change,
held-out reevaluation, new offered point, CPU/memory increase or SLO relaxation
is authorized. The same [logical profile](../../configs/http-linux-budget-study.json)
and [pilot/paired/conditional-soak policy](072-tuned-budget-linux-study.md) apply.
All helper checks must finish and all agents must acknowledge a fresh timed-work
barrier before release. One new output generation, no automatic retry or
replacement cells, and every failed/unstarted state remains reportable.

Publish the original zero-load failure beside the new outcomes. A successful
new generation cannot retroactively certify the first one or the separate
failed Windows campaign. Changed instrumentation is not evidence of a model
improvement or an operating-system-only causal effect.
