**What this is.** The conformance harness at 10,000 scenarios instead of 500, run on the current
engine (`003-policy-lab`) with no engine change of any kind: this document is the *before* of a
before/after. The spec is `docs/rnd/conformance-spec.md`, section "Version 2.0.0"; the experiment
records behind every number are described in `docs/ml/experiment-records.md`.

**What a number here means.** A **hard check** is arithmetic on the design the kernel produced — what
the brief *stated*, and the safety floors that always hold. No model is involved, in the generator,
in the checks, or in reading the briefs of this run (the rule reader does that). An **oracle check**
compares the design against what a competent urban designer would expect for a brief that gives no
numbers. Those expectations come from 500 cached Claude answers and from deterministic rules
distilled from them, and the two are reported apart, because a distilled expectation is weaker
evidence than a cached answer. An oracle mismatch is a *machine metric*: it points at something worth
looking at, and it never labels a design wrong on its own.

**The 500 are inside this set, unchanged.** Scenarios `C0001`-`C0500` are byte-identical to the
1.0.0 set, so any number in `docs/rnd/conformance-baseline.md` can be compared with its counterpart
here directly.

**Coverage.** The run order is stratified across tiers, splits and modes in proportion to their share
of the set, so the scenarios finished at any moment are a balanced sample rather than the first N.
Where this document says a coverage below 100%, the rates are that sample's rates, and rerunning
`pingala rnd conformance compare` after more scenarios finish rewrites the document with the fuller
numbers. The `core-1500` set named in the run outcome is the subset the owner re-measures on: it pins
all 500 history scenarios and is representative of the whole 10,000 to within a point on every
stratum.
