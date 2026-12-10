# HTTP shutdown diagnosis and separate Linux validation

## Observed failure

The [failed Windows study](PREFIX_HTTP_STUDY.md) recorded 54 Proactor cleanup
callbacks raising `ConnectionResetError` from socket shutdown. Its sixth cell
also dropped 64 arrivals, returned 704 busy responses and had 1,111 transport
failures. Those overload observations do not establish a model-scoring, GC,
helper-command, port-exhaustion or operating-system scheduling cause.

## Reproduced cleanup defect

A new deterministic diagnostic invoked the **unmodified installed Python
3.12.7 callback** with a fake socket whose shutdown raises the same reset.
The protocol callback ran, but socket closure, server detachment and the
completion flag were skipped. No network requests, model inference or load
generation were involved. This demonstrates the cleanup defect, not the
original timing of a real TCP reset.

The observed control flow matches [CPython issue 160429](https://github.com/python/cpython/issues/160429)
and its [upstream fix](https://github.com/python/cpython/pull/160909). Uvicorn
waits for listener closure during shutdown; skipped detachment is therefore a
specific explanation consistent with the historical hang. Without its
fault-time stack, the exact historical wait location remains an inference.

The application now exposes a positive whole-second HTTP drain budget,
default five, with real Uvicorn timeout/task-cancellation regression fixtures.
[Spec 068](../specs/068-bounded-http-shutdown.md) explains why this bounds the
HTTP drain but does **not** forcibly cancel native inference or repair the
Windows standard library. No installed-library monkeypatch or global event-loop
policy change was made.

## Linux deployment profile

The separate [Linux operator](../../scripts/run-http-linux.py) uses the existing
fixture preparer, scoring CLI and unchanged k6 harness. An untimed image probe
observed Python 3.12.7, a Unix selector loop, affinity `{2}`, cgroup CPU quota
`100000 100000`, and memory ceiling `2147483648` bytes. The retained immutable
image ID is `sha256:cf74ac6620c19d105be5db3fef4ff1db05750693f6f0527edebf04222091c725`.

A second untimed probe verified matching installed version strings on the
Windows training environment and Linux image: NumPy 2.5.5, SciPy 1.18.1,
scikit-learn 1.9.1, XGBoost 3.4.1, FastAPI 0.165.2, Uvicorn 0.55.0,
Pydantic 2.14.4, PyArrow 23.0.1, confluent-kafka 2.16.2 and psutil 7.2.2.
Matching versions do not imply identical platform binaries or measured speed.

[Spec 072](../specs/072-tuned-budget-linux-study.md) separately declares the
model pair, resource/concurrency profile, pilot, paired cells, conditional soak,
strict deadlines and tool-execution barrier before timing. Changing operating
system and admission concurrency together cannot identify an OS-only repair or
queue-only speedup. These probes establish executable context, not capacity.

The original Windows failure and its protocol deviations remain unchanged.
Linux timing results must be reported separately and cannot retrospectively
turn that failed generation into a completed comparison.
