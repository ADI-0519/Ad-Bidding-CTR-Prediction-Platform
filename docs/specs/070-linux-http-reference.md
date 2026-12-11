# Spec 070: one bounded Linux HTTP reference cell

Status: implemented and focused-tested; no load execution authorized by this file.

Use the existing HTTP fixture preparer and k6 script unchanged. The same saved
bundle serves from the pinned local Linux image, not the Windows Proactor loop.
This is a separately declared deployment, not a repair or repeat of the failed
Windows generation. A caller freezes multi-cell order before invoking this
one-cell operator; the operator neither selects models nor retries cells.

## Interface and inputs

`scripts/run-http-linux.py --run --data PATH --bundle PATH --output NEW_PATH`
executes one cell. Without `--run`, validate arguments only and start no process,
network or output generation. Optional offered profile defaults to 500/s,
20 seconds warm-up and 60 seconds measurement. First 64 canonical feature rows
must come from the byte-verified historical calibration-19 source. Do not use
new confirmation features or send labels. Bundle/data/output stay inside the
workspace; reject overlap and existing output. Read-only workspace binding
exposes exact native/numeric bundle files. Bind raw manifest bytes and all
declared file hashes before fixture preparation; recheck them after closure.

## Owned execution and placement

Resolve the local image tag to its immutable image ID, require Linux amd64 and
start that ID. One uniquely named/labelled retained container uses bridge
networking, Tini init, read-only root/workspace, 128 MiB tmpfs, one CPU quota, CPU set 2,
2 GiB memory and loopback port 18081 -> container 8000. Override the image's
reference entrypoint with `/opt/venv/bin/python -m ctr_platform serve`, native
threads one, bounded caller-declared inference slots (default two), 100 ms local
budget, five-second graceful
shutdown and no access log. No privileged mode, host network, new Docker network,
global setting, pruning, image build or dependency installation.

Verify inspect ownership, immutable image, bindings/resources and running PID,
then health readiness and the actual serving process's `/proc/PID/status`,
command, parent/init identity, Epoll descriptor and cgroup CPU/memory settings
before load. The probe does not claim introspection of the live Python loop
object. Parent pins its own inherited subset [0,2]; source is its exact
PID/create-time child on CPU 0. `GOMAXPROCS=1` is set before source creation.
Placement must be established within the 20-second warm-up; do not repin.
CPU-set numbers are logical, nonexclusive and not physical-core reservations.

## Measurements and closure

Use the unchanged 100 ms full-client deadline and 99% useful/intended SLO.
Require complete conserved counts, zero dropped/unfinished/unaccounted starts
and clocks, valid semantic responses except retained 503/504 outcomes. A SLO
miss remains an outcome; malformed/wrong-model responses are integrity failures.
Record resource observations at one-second cadence, actual PID identity/masks,
Docker stats and gaps, with startup bounded to 30 seconds, initial stats to ten
seconds, and source execution to warm-up + measurement + 30 seconds. Measurement
duration is bounded to 1,800 seconds; resource series and individual logs have
eight/64 MiB bounds respectively. Resource
series cover warm-up and measurement, not precisely isolated measured CPU.

Shutdown always targets only the inspected owned container and exact child.
Stop the retained container within Docker's ten-second stop budget; independently
inspect stopped state/ownership/image afterwards. Kill/reap an unfinished exact
source on failure. Retain bounded logs, receipts and failure status. Restore and
read back original parent affinity before claiming success. No automatic retry,
container removal or global cleanup. Missing receipts remain unknown.

## Acceptance checks

Tests exercise safe structured Docker arguments, wrong image/ownership/quota/
mount/cgroup rejection, argument/path/overwrite guards, source counter and SLO
separation, exact-identity cleanup, closure after partial startup/load failures,
and no workload without explicit `--run`. Mocks establish control semantics,
not Linux serving capacity. Root separately releases real cells only after all
tests/reviews and prospective study freezing complete.

Initial test collection failed because the new operator did not exist. The
focused suite now passes 14 tests plus 25 subtests, including full fake lifecycle
failures after partial creation, readiness/proof and load, source-inventory drift,
foreign ownership rejection and cleanup despite log-capture failure. Runtime
keys explicitly describe the serving child of Tini, not PID 1. Ruff passes.
These checks did not launch Docker, k6 or an actual serving workload.
