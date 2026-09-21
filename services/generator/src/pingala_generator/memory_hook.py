"""Optional design-memory priors for the options study (``PINGALA_DESIGN_MEMORY=on``; default off).

When on, the generator asks the design memory built by the internal R&D loop (``pingala_rnd``,
optional package) for the parameters of the best past designs made for a similar brief + site,
and explores them right after the intent as briefed (``Optimiser.priors``). Every option stays
reproducible from its genome and seed; the intent itself is not changed. Any failure (package
not installed, no memory yet, unreadable files) means no priors: generation never depends on it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pingala_common.config import Settings, get_settings

log = logging.getLogger(__name__)

PriorProvider = Callable[..., list[dict[str, float]]]
MAX_PRIORS = 3


def _provider() -> PriorProvider | None:
    try:
        from pingala_rnd.memory import priors_for
    except ImportError:
        return None
    return priors_for


def design_memory_priors(
    intent: dict[str, Any],
    site: dict[str, Any],
    n: int,
    settings: Settings | None = None,
    provider: PriorProvider | None = None,
) -> list[dict[str, float]]:
    """Prior genomes for an options study of ``n`` options ([] when the setting is off)."""
    settings = settings or get_settings()
    if settings.pingala_design_memory != "on" or n < 2:
        return []
    fn = provider or _provider()
    if fn is None:
        return []
    try:
        genomes = fn(
            intent, site, memory_dir=Path(settings.design_memory_dir), limit=min(MAX_PRIORS, n - 1)
        )
    except Exception as exc:  # the memory is advisory: never fail a generation over it
        log.warning("design memory priors unavailable: %s", exc)
        return []
    return [dict(g) for g in genomes][: min(MAX_PRIORS, n - 1)]


__all__ = ["design_memory_priors"]
