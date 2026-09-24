**Crashes across the whole run, not just the current pass.** The crash table above is the current
supervisor's log (`runs/baseline-10k/_supervisor.json`). This run was restarted twice by hand before
the numbers above were taken, and each restart begins a fresh log, so the earlier passes' crashes are
in their own files and counted here:

| Pass | Log | Crashes | Why it was restarted |
|---|---|---|---|
| 1 | `logs/baseline-10k.log` | 0 | to switch the scenario order to the stratified one |
| 2 | `logs/core-1500-part1.log` | 1 access violation, shard 5 of 8, on `C0100` | to pick up a fix to the supervisor's own resume file |
| 3 | `logs/core-1500.log` | the table above | — |

The access violation in pass 2 is the first the machine threw at this harness, and it behaved as
designed: the shard was detected as dead, the scenario it was on was named, and the shard restarted
from its checkpoint without repeating finished work. No scenario crashed twice, so none was written
out as `crashed`.

**What the restarts did not cost.** A finished scenario is a file on disk, so every restart resumed
from what was already done; the only work repeated is the scenarios that were in flight (at most one
per worker).

**Two faults the run itself found, both fixed and covered by tests.**

1. The first `core-1500` selection was not representative: a round-robin over the (tier, split, mode)
   strata drove the held-out share of a 1,500-scenario subset to 45% and the Comply share to 45%,
   against 20% and 16% in the whole set. The order is now proportional to each stratum's size.
2. The supervisor wrote its crash *list* under the same key `crash_stats` uses for the crash *count*,
   so the resume file never held the log and resuming after a crash would have raised. The log has
   its own key now, is written the moment a crash is detected, and a resume file in the old shape
   loads instead of raising.

**What is not measured here.** Judge v2's fidelity and realism are not computed by this harness, so
the gate's realism row reads `not_measured` until a benchmark run carries them. The property-based
fuzz harness is a separate deliverable in `docs/ml/flywheel-plan.md`; the gate reports its row as
`not_measured` and never counts it as a pass.
