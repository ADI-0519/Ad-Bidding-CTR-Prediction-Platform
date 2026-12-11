# Spec 074: clock precondition before a new Linux Kafka comparison

Status: prospective diagnostic only; no new Kafka load authorized by a clock pass alone.

The earlier Linux pipeline recorded backward epoch readings. A monotonic HTTP
latency pass does not establish coherence of epoch deadlines across Kafka
processes. Before proposing a new load campaign, run the existing model-free
`clock-doctor` in both four-CPU roles of a fresh isolated runner.

Use immutable image
`sha256:cf74ac6620c19d105be5db3fef4ff1db05750693f6f0527edebf04222091c725`,
an eight-CPU ceiling/allowance `{0,2,4,6,8,10,12,14}`, 16 GiB memory, read-only
workspace, no network and bounded temporary output. Start both diagnostics
concurrently, each already pinned before Python import: worker role `{0,2,4,6}`
and source role `{8,10,12,14}`. Keep native thread environment one.

Each probe lasts 120 seconds at 500 samples/s, with maximum 60,001 samples,
64 retained anomaly events and the existing 100,000 ns bracket-separated
offset-drop threshold. Record actual runtime/affinity, configuration, source
hashes and all anomaly categories. No epoch/monotonic reader substitution,
clock correction, host-time setting, event-loop or governor changes.

Advance only if both commands exit successfully, complete the declared window,
report `no_anomalies_observed`, preserve source hashes and prove the intended
affinity. Any negative epoch/monotonic observation, offset-drop evidence,
incomplete report, missing proof or actor cleanup failure blocks Kafka load.
Do not rerun a failed probe to obtain a preferred result.

The holder is a fresh uniquely owned, labelled container, with an independent
180-second sleep lifetime and bounded operator supervision. Stop only its
verified immutable container identity; retain it stopped and export both
reports before temporary output disappears. No old project/container/volume
is restarted, renamed, removed or pruned.

A clean finite probe is not a future clock-stability certificate. A subsequent
Kafka experiment needs its own prospective profile, actual broker/runner
cgroups, original-deadline/source/worker controls and independent trace audit.
Use the already frozen 400-tree model identity if a later campaign is released;
no fitting, held-out reevaluation or model selection is part of this diagnostic.
