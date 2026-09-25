"""Fitting the option ranking: which of the eight options the engine shows first.

The engine generates eight options per study and shows one. Every one of them is a legitimate
design made from measured data, so *which* one is shown first is a free choice, not a measurement
(``docs/research/distillation/README.md`` §7). This package fits that choice to the teacher's
expectations and measures the result on the conformance held-out split.

Why re-ranking a stored option set is exact, not an approximation: the NSGA-II search is
weight-free. ``environmental_selection``, ``dominates`` and ``_better`` use the objective *vector*
(non-dominated rank and crowding), never the weighted overall; only ``Optimiser.result`` sorts the
survivors by ``rank_key``, i.e. by the compliance gate then the weighted ``overall``. So the eight
options are the same for any weighting, and changing the weights can only change their order. That
is why one dump of the option sets (:mod:`.dump`) is enough to measure any weighting
(:mod:`.report`) without running the kernel again.
"""

from __future__ import annotations

RANK_VERSION = "rank-fit/1.0.0"

__all__ = ["RANK_VERSION"]
