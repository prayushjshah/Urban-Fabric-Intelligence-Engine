"""Distillation: a frontier teacher labels at scale, small local students learn its answers.

The owner's framing: *"You take a frontier model, compare your answers with the frontier model's
answers to the same question, and change your weights so your model generates the same results as
the frontier model."* The product then runs with no per-request token cost.

**The guardrail (non-negotiable).** Where we have a real measurement, the measurement wins, not the
teacher. The teacher's numbers are informed guesses; the precedent library measured them. So
distillation only ever

* sets priors and fills gaps where we have **no** measurement, and
* never overrides a measured value, a user-stated value, a safety floor, or a code limit in Comply.

Every distilled value carries provenance saying it came from the teacher, with the teacher's model
id and prompt version (:mod:`.provenance`).

Modules:

- :mod:`.corpus`: the deterministic label corpus (briefs from the conformance grammar, site
  summaries reused from the conformance scenarios), split so that nothing derived from a
  conformance **heldout** site can ever be trained on;
- :mod:`.teacher`: the batched, cached, budgeted teacher pass (three tasks: ``reading``,
  ``expectation``, ``paraphrase``) through the local Claude Code CLI;
- :mod:`.features`: brief + site summary -> a named numeric feature vector (deterministic);
- :mod:`.trees`: gradient-boosted regression trees and a one-vs-rest classifier, numpy only,
  deterministic (no new dependency, no GPU, same answer every run);
- :mod:`.expectation`: **student 2**, the expectation model (expected FSI, height, block size,
  shares, labels) that feeds parameter priors where we lack measurements;
- :mod:`.reader`: **student 1**, the brief reader: a trained local student whose output is
  schema-constrained (it is *built* as ``BriefSignals``, so it always validates), cached by input
  hash so the product path is deterministic;
- :mod:`.fit`: fitting the engine's own free parameters to the teacher's expectations on the
  **training** split only;
- :mod:`.report`: the evidence tables.

Versions are pinned: a changed prompt is a new :data:`TEACHER_VERSION`\\ s entry (new cache), so
reruns of the same version are comparable. Tests never call a real model.
"""

DISTIL_VERSION = "distil/1.0.0"
#: the corpus seed: distinct from ``conformance.MASTER_SEED`` so briefs never coincide
DISTIL_SEED = 20260925

#: scenarios per teacher call (the owner's budget line: 20 per call, up to 300 calls)
TEACHER_BATCH = 20
#: paraphrase items per call (each answer is 10 paraphrases, so batches are smaller)
PARAPHRASE_BATCH = 5
#: total real CLI calls allowed across every task (the ledger caps it)
DEFAULT_TEACHER_BUDGET = 300

__all__ = [
    "DEFAULT_TEACHER_BUDGET",
    "DISTIL_SEED",
    "DISTIL_VERSION",
    "PARAPHRASE_BATCH",
    "TEACHER_BATCH",
]
