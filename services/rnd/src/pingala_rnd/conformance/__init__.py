"""Conformance harness: 500 scenarios with pass/fail checks, one chat edit each, a Claude oracle.

Modules (``docs/rnd/conformance-spec.md`` is the owner-facing spec):

- :mod:`.grammar`: brief tiers (explicit numbers, named places, feel words, site-only, mixes,
  contradictions) and the edit grammar, each with its ground-truth *stated* values;
- :mod:`.build`: the versioned scenario set (sites reused from the R&D scenarios, the Mumbai demo
  site added), held-out split, site summaries;
- :mod:`.measure`: what a variant delivers (from ``metrics``, ``block_metrics``, buildings,
  ``constraint_report``);
- :mod:`.checks`: hard checks (deterministic, no model) and oracle checks (Claude's expectation
  with a tolerance band);
- :mod:`.oracle`: the Claude oracle through the local Claude Code CLI (batched, cached, budgeted);
- :mod:`.editpath`: the product's chat-edit route (``pingala_intent.mock.build_app``) in process;
- :mod:`.runner`: scenario + edit through the software (sharded workers, resumable, crash retry);
- :mod:`.report`: pass rates, mismatch clusters with root causes, held-out vs training.
"""

CONFORMANCE_VERSION = "conformance/1.0.0"
MASTER_SEED = 20260922
