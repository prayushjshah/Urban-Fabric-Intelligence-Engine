"""The headline only says what the brief asked for (no markets from a square, no modern twist)."""

from __future__ import annotations

from pingala_intent.signals import BriefSignals, read_brief_rules
from pingala_intent.summary import compose_summary


def test_square_alone_is_not_described_as_markets() -> None:
    signals = BriefSignals.model_validate({"attractors": ["plaza"], "density": "high"})
    headline = compose_summary(signals)
    assert "Small squares" in headline
    assert "Markets" not in headline


def test_markets_are_named_when_asked_for_even_in_plural() -> None:
    signals = read_brief_rules("Courtyard homes with markets on every corner")
    assert "market" in [str(k.root) for k in signals.style_keywords or []]
    assert "Markets and small squares" in compose_summary(signals)


def test_no_modern_twist_unless_the_brief_says_so() -> None:
    signals = BriefSignals.model_validate({"density": "high", "height": "high", "storeys_max": 40})
    assert "modern twist" not in compose_summary(signals)
