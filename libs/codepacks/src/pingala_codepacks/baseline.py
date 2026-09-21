"""The statutory FSI baseline of a site, through the code pack's own evaluation (RFC-0018 seam).

Explore mode compares every design with it ("FSI 7.1 · DCPR allows 2.4 here · +196%"); Comply
mode caps the FSI target at it. It is only ever read from the pack's ``evaluate`` API (the same
evaluation the site service runs for ``POST /sites/{id}/constraints``), never typed in.

This is the seam for a fuller FSI engine: ``baseline_fsi`` returns ``{value, scheme, citations,
conditions}`` so a pack that evaluates FSI schemes (incentive, premium, transfer or compensatory
FSI) can return the scheme it applied and its conditions without changing any caller. The packs
as encoded today give the base permissible FSI only; ``conditions`` says so in plain words, so
nobody mistakes the base value for the site's real ceiling.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from pingala_codepacks.evaluator import PackError, evaluate, packs

PACK_LABELS: Final[dict[str, str]] = {
    "dcpr": "DCPR 2034",
    "udcpr": "UDCPR",
    "gdcr": "GDCR",
    "generic": "Generic rules",
}
#: What the encoded pack does NOT evaluate yet for FSI (said with every baseline of that pack).
#: A pack that encodes its schemes returns them through ``scheme`` and drops its entry here.
NOT_EVALUATED: Final[dict[str, str]] = {
    "dcpr": "base Table 12 only: schemes (Reg. 33, fungible 31(3)) not yet evaluated",
}


def pack_label(pack: str | None) -> str:
    return PACK_LABELS.get(str(pack or ""), str(pack or "the code").upper())


def _inputs(code_pack: Mapping[str, Any]) -> dict[str, Any]:
    base = {
        k: v
        for k, v in (code_pack.get("inputs") or {}).items()
        if v is not None and isinstance(v, str | int | float | bool)
    }
    if code_pack.get("zone"):
        base["zone"] = code_pack["zone"]
    return base


def baseline_fsi(site: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The site's statutory FSI: ``{value, pack, label, scheme, citations, conditions,
    constraint_id?, review_status?}``, or ``None`` when the site has no code pack, the pack has
    no FSI rule for these inputs, or an input it needs is missing (then nothing is guessed).

    Evaluated through ``pingala_codepacks.evaluate`` with the site's recorded pack inputs; when
    the pack cannot be evaluated here (unknown pack), the site's own ``fsi_max`` hard constraint
    with code provenance (written by the same evaluation in the site service) is used."""
    if not site:
        return None
    code_pack = site.get("code_pack") or {}
    pack = code_pack.get("id")
    found: list[dict[str, Any]] = []
    if pack and pack != "generic" and pack in _packs():
        try:
            ev = evaluate(str(pack), _inputs(code_pack), kinds={"fsi_max"})
            found = [hc for hc in ev.hard_constraints if hc["kind"] == "fsi_max"]
        except (PackError, KeyError, ValueError, TypeError):
            found = []
    if not found:
        found = [
            hc
            for hc in site.get("hard_constraints", []) or []
            if hc.get("kind") == "fsi_max"
            and not hc.get("depends_on_design")
            and (hc.get("provenance") or {}).get("source") == "code"
        ]
    if not found:
        return None
    best = min(found, key=lambda hc: (float(hc["value"]), hc["id"]))
    ref = dict((best.get("provenance") or {}).get("code_ref") or {})
    pack = ref.get("pack") or pack
    conditions = [NOT_EVALUATED[pack]] if pack in NOT_EVALUATED else []
    out: dict[str, Any] = {
        "value": float(best["value"]),
        "pack": pack,
        "label": pack_label(pack),
        "scheme": "base",
        "citations": [ref] if ref else [],
        "conditions": conditions,
        "constraint_id": best["id"],
        "provenance": dict(best.get("provenance") or {}),
    }
    if best.get("review_status"):
        out["review_status"] = best["review_status"]
    return out


def baseline_text(base: Mapping[str, Any]) -> str:
    """ "DCPR 2034 allows FSI 2.4 here (base Table 12 only: schemes ... not yet evaluated)"."""
    value = f"{float(base['value']):.2f}".rstrip("0").rstrip(".")
    extra = f" ({'; '.join(base['conditions'])})" if base.get("conditions") else ""
    return f"{base['label']} allows FSI {value} here{extra}"


def _packs() -> frozenset[str]:
    try:
        return frozenset(packs())
    except OSError:
        return frozenset()


__all__ = ["NOT_EVALUATED", "PACK_LABELS", "baseline_fsi", "baseline_text", "pack_label"]
