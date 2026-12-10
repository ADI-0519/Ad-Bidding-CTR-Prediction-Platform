# Spec 072: independently selected models on a bounded Linux HTTP service

Status: prospective; no new timed Linux HTTP requests have run.

## Question and fixed inputs

Measure the deployed budget100/budget400 sigmoid models selected by spec 069,
not a test-selected winner. Both model identities are bound after development
using only historical tuning data. Fresh confirmation outcomes cannot change
the model pair, profile, schedule, offered rate or soak condition.

The logical profile is [the Linux budget protocol](../../configs/http-linux-budget-study.json).
It uses the existing [HTTP preparer](../../scripts/prepare-http-load.py) and
[k6 harness](../../scripts/http-load.js), plus the reusable one-cell supervisor
from [spec 070](070-linux-http-reference.md). First-64 historical calibration-19
feature rows are repeated; labels/new confirmation inputs are never sent.

This is a separate deployment profile from the failed Windows generation:
Linux server, one cgroup CPU quota, cpuset 2, 2 GiB memory, eight bounded inference
slots, numerical threads one, five-second HTTP drain, ten-second Docker stop,
read-only source/model mount and pinned image ID. Native inference cannot be
forcibly cancelled by an HTTP drain timeout. Actual container/process/cgroup
proof precedes load; no standard-library monkeypatch or global host change.

The Windows k6 generator uses CPU zero and Go concurrency one; its supervisor
uses its own inherited subset {0,2}. Linux VM CPU indices and Windows processor
indices are not proven physically disjoint. Quotas are ceilings, not dedicated
cores; Docker Desktop/host ancestor limits remain possible.

## Predeclared generation

1. One functional pilot: 400-tree model, 20/s, two-second warm-up, five-second
   measurement. Require full source/interface/resource/SLO and clean closure.
2. Eight fresh paired cells: 500/s, 20-second warm-up, 60-second measurement,
   AB / BA / BA / AB. This counterbalanced schedule was fixed using metadata,
   before new fitting or confirmation; four blocks are the replication units.
3. One 600-second 400-model soak at 500/s, only if the pilot and all eight paired
   cells pass both integrity and SLO. Otherwise retain its unstarted status.

The original 100 ms full-client/request deadline and 99% useful-timely fraction
over all intended arrivals remain. Source starts/completions/drops reconcile;
zero drops, unknown work, unfinished work, clock errors and non-503/504 semantic
errors are required for a faithful offered point. A dropped arrival has no
invented latency. A SLO miss remains an outcome; resource/source/identity/
accounting/closure failure stops advancement without replacement cells.

Each cell has a new server, generator and output directory. Containers remain
stopped for inspection. Resource series include source identity/mask, received
Docker-stat samples and timestamps; three-second freshness and two-second
observation-gap bounds are gates. CLI receive times are not kernel sample times.

## Execution discipline

All implementation, report-helper tests and profiling must finish before a
timed-work barrier. Every delegated agent must acknowledge no tool execution
until the controller releases that barrier. No other project training, tests,
rendering or helper validation overlaps timed cost/HTTP work. Any deviation is
recorded and disqualifies isolation claims; it is not erased by a later pass.

Retain failures, missing receipts and unstarted cells. No automatic retry or
replacement generation is part of this plan. Process creation, OS scheduling,
Docker operations and interruption survival are not hard-real-time guarantees.

## Interpretation

Publish every planned cell, intended/started/dropped/completed counts, all error
classes, full-client quantiles, four paired effects, sampled resources and exact
closure receipts. Report the soak separately; do not pool its percentile with
paired-cell percentiles. Four blocks are descriptive, not IID requests, broad
population confidence, noninferiority or equivalence.

The unchanged model artifacts connect held-out quality, encoded inference and
this deployment's HTTP outcomes. Changing OS and concurrency together cannot
identify an OS-only, queue-only or Windows-runtime-repair effect. This does not
certify maximum capacity, a real exchange, SQLite throughput or the separate
long-duration Kafka optimization campaign.
