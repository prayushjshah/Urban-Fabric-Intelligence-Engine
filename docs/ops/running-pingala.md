# Running Pingala so a crash does not become an outage

The machine Pingala is developed on throws random access violations (the crash address moves
between runs; it has been caught inside the geometry kernel and inside the test runner). The same
must be survivable on a server. Three things carry it.

## 1. The kernel runs in its own process

`services/generator/src/pingala_generator/isolate.py`. Every kernel run happens in a long-lived
child process, so a native fault cannot take the API with it. The child imports the kernel once and
then answers one design at a time, so the process cost is paid on the first design, not on every
design.

When a child dies, the parent notices, throws it away, starts a fresh one and **runs the same seed
again** — the designer sees "This site hit an error; trying the same seed again" and then the
design. If the same seed dies a second time, the run fails with a message that says exactly that;
nothing hangs. An options study keeps the options that finished and its label says how many
stopped, so a short gallery is never passed off as a whole study.

| Setting | Default | What it does |
|---|---|---|
| `GENERATION_ISOLATION` | `subprocess` | `inprocess` runs the kernel in the API process (the old behaviour), for hosts that cannot start a child process |
| `GENERATION_WORKERS` | `2` | How many kernel workers may run at once |
| `GENERATION_TIMEOUT_S` | `600` | A run with no progress for this long is stopped rather than left hanging |

## 2. The API runs under a supervisor

```
uv run pingala watchdog            # the API on 127.0.0.1:8000, restarted whenever it dies
uv run pingala watchdog --port 8100 --max-restarts 20
```

The watchdog starts `pingala preview`, waits for `/healthz`, then watches both the process and the
health endpoint. If the server dies, or fails `--unhealthy-checks` health checks in a row, it is
stopped and started again. Every restart is printed with its reason, the exit code in plain words
("stopped with an access violation (0xC0000005)"), how long the server had been up, and the running
total:

```
[03:54:32] watchdog: starting the API on http://127.0.0.1:8123
[03:54:37] watchdog: the API is ready (schema 1.11.0, generation subprocess)
[03:55:31] watchdog: the server exited with code 4294967295 (0xFFFFFFFF) after 59s; starting it again (restart 1) in 1s
[03:55:32] watchdog: starting the API on http://127.0.0.1:8123
[03:55:35] watchdog: the API is ready (schema 1.11.0, generation subprocess)
```

`GET /healthz` is what it reads, and what a hosting platform should read:

```json
{
  "status": "ok", "ups_version": "1.11.0", "pid": 55828, "uptime_s": 34.1,
  "generation": {
    "isolation": "subprocess", "size": 2, "idle_workers": 1,
    "runs": 12, "workers_started": 2, "worker_crashes": 1,
    "retries_after_crash": 1,
    "last_crash": "the worker process stopped with an access violation (0xC0000005)"
  }
}
```

Nothing there is smoothed: a crash that happened is a crash the endpoint reports.

## 3. The web app waits instead of dying

`apps/web/src/api/live.ts`. A request that cannot reach the server is not an error straight away:
the client keeps trying for 90 seconds while the supervisor brings the server back, and tells the
screen "The server stopped answering for a moment. We're waiting for it and carrying on — nothing
is lost." A watched job the restarted server has forgotten is started again **once with the same
request** — with no seed in the request, the server derives the design's own repeatable seed from
the intent, so the redo gives the same design, not a different one. The job id the caller was given
never changes.

If the server never comes back, the wait ends with a plain message rather than a spinner for ever.

## Proving it, without waiting for the hardware

`PINGALA_KERNEL_FAULT` makes the isolated kernel worker fail on purpose, through the real code
path. It is ignored when `PINGALA_ENV=production`.

| Value | Effect |
|---|---|
| `crash` | every run dies with the Windows access-violation status |
| `crash_once` | dies until the file at `PINGALA_KERNEL_FAULT_MARKER` exists, so the retry succeeds |
| `hang` | never answers, so the timeout path runs |

A recorded run of the live smoke test with `PINGALA_KERNEL_FAULT=crash_once`: the first worker died
with an access violation, the replacement ran the same seed, and the journey finished in 10.1 s
with the design and the export in hand — the screen never showed an error.

```
kernel runs: 1, workers started: 2, crashes recovered: 1
(last: the worker process stopped with an access violation (0xC0000005))
```

## Checking it end to end

```
npm run -w apps/web e2e:live -- tests/e2e-live/resilience-live.spec.ts
```

One test: brief → Mumbai sample site → read → generate → export a GeoJSON → open the evidence view,
with the wall-clock of each step printed, and an assertion that the design was built in a child
process (`/healthz` `generation.runs` went up) and that the API never had to restart during the run.
