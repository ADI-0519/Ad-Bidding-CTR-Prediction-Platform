# Spec 068: finite HTTP drain budget

Status: implemented and focused-tested; no new load result.

## Observed issue and scope

The retained failed prefix HTTP cell logged Windows CPython 3.12.7
`_ProactorBasePipeTransport._call_connection_lost` reset exceptions before
shutdown. Its normal server-completion receipt is absent; the owner forcibly
closed that exact process after its twelve-second observation budget. This does
not identify the cause of the preceding overload or its exact shutdown wait.

The installed Python callback calls socket shutdown before socket close and
server detach. A reset at that operation can skip transport cleanup. The
[upstream issue](https://github.com/python/cpython/issues/160429) and
[fix](https://github.com/python/cpython/pull/160909) describe this failure path.
Do not patch the installed standard library, suppress its errors, alter old
evidence, or infer that a newer 3.12 patch release necessarily fixes it.

The serving CLI currently leaves Uvicorn's graceful-shutdown timeout at its
unbounded default. Expose a finite drain budget through Uvicorn's supported
configuration, without replacing the server or model inference path.

## Contract

- `serve --graceful-shutdown-seconds N` accepts a positive whole number of
  seconds, default **5**. Whole seconds match Uvicorn's documented option and
  installed `timeout_graceful_shutdown: int | None` interface.
- Reject zero, negative and non-integer values before creating/loading the
  application or starting Uvicorn. `nan`, infinities and booleans are not valid
  command-line integer values.
- Pass the validated value unchanged as `uvicorn.run(...,
  timeout_graceful_shutdown=N)`; preserve all existing host, port, access-log,
  inference-slot and local service-timeout settings.
- This bounds Uvicorn's connection/request-task drain phase. After timeout,
  Uvicorn cancels remaining request tasks and continues lifespan shutdown.
- This is **not** a hard process-exit or native-inference cancellation guarantee.
  The existing model executor waits for actual work completion during lifespan
  shutdown. A separate identity-checked process supervisor remains responsible
  for bounded observation and forced cleanup when necessary.
- Timed-out inference still retains its admission slot until native work ends.
  No API/inference, request denominator, SLO or capacity gate changes belong to
  this increment. No repeated load experiment is implied by these tests.

## Acceptance before implementation

1. CLI invocation with no override forwards five seconds; an explicit valid
   override is forwarded without changing the existing service configuration.
2. Invalid drain budgets cannot initialize the app or start the server.
3. A real installed Uvicorn server with a synthetic never-closing listener exits
   its drain wait after its configured finite timeout and reaches lifespan
   shutdown. No socket, model, load or patched third-party implementation is
   required for this controlled regression.
4. A synthetic unfinished ASGI task is cancelled by that real Uvicorn timeout;
   lifespan shutdown is still attempted. Existing native-work lifetime tests
   must remain unchanged and passing.

Record the initial failing CLI checks, focused passing checks and actual locked
Uvicorn version. Historical Windows results retain their original executable
checkpoint. Deployment/runtime validation is a separate experiment.

## Executed checks

Before the CLI patch, the default-budget assertion failed because the Uvicorn
keyword was absent, and the explicit override failed as an unrecognized option.
After the patch, the four dedicated tests and unchanged CLI/API/frontier/
calibration CLI suites passed: **37 tests and 57 subtests** under the existing
CPython 3.12.7 environment with Uvicorn **0.55.0**. Ruff lint/format checks passed.
The controlled Uvicorn fixtures use a one-second drain timeout and an independent
five-second test watchdog; they are cancellation/forwarding checks, not latency
measurements or evidence that the old service meets its load target.

A separate deterministic call of the installed Python transport callback with a
synthetic reset recorded only `protocol.connection_lost` and `socket.shutdown`.
`socket.close` and server detach were never called; active-count remained one,
the connection-lost flag remained false, and socket/server references remained.
This directly reproduces the cleanup defect without actual sockets, models or
load, but does not reconstruct the old process's exact final stack or explain
its preceding request losses. No installed standard-library file was changed.
