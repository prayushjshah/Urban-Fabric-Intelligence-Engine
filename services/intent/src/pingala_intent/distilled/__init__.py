"""The distilled students at **run time**: load a trained model and answer, with no token cost.

Training lives in ``services/rnd`` (``pingala_rnd.distil``); what a student *does with a brief*
lives here, in the product, so there is exactly one prediction path. A student trained in R&D and a
student serving a designer run the same code over the same saved JSON — a measured accuracy is
therefore a statement about the product, not about a research script that happens to agree with it.

- :mod:`.trees` — the saved boosted trees: bucket a row, walk a tree, score a class. No fitting.
- :mod:`.text` — brief text to features, and the numbers a brief contains to candidates.
- :mod:`.reader` — student 1: a brief to a UPS ``BriefSignals``, assembled field by field so the
  output is valid by construction.

Nothing here needs a GPU, a network call or a machine-learning framework: numpy and a JSON file.
"""

DISTILLED_RUNTIME = "distilled-runtime/1.0.0"

__all__ = ["DISTILLED_RUNTIME"]
