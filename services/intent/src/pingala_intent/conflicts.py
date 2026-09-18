"""Deterministic conflict detection (Constitution V): hard limits win and every clash is reported.

Never delegated to the language model. Limits come from the site's hard constraints (code packs such
as DCPR 2034, or user limits already merged by the site service) plus any limits sent with the brief.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from pingala_schema.factories import fid

#: UPS ``ConstraintKind`` values a conflict's ``rule_kind`` can take
RULE_KINDS = frozenset(
    {
        "fsi_max",
        "coverage_max",
        "height_max",
        "setback_front",
        "setback_side",
        "setback_rear",
        "road_width_min",
        "parking_min",
        "use_restriction",
        "open_space_min",
    }
)


@dataclass(frozen=True)
class Limit:
    kind: str
    value: float
    provenance: dict[str, Any]
    constraint_id: str | None

    @property
    def conflict_kind(self) -> str:
        source = self.provenance.get("source")
        if source == "user":
            return "brief_vs_user_limit"
        # the buildable envelope's own height cap (no code or user limit): a site limit
        return "brief_vs_site" if source == "default" else "brief_vs_code"

    def source_text(self) -> str:
        source = self.provenance.get("source")
        if source == "user":
            return "your limit"
        if source == "default":
            return "the site's height cap"
        ref = self.provenance.get("code_ref", {})
        return f"{ref.get('pack', 'local').upper()} {ref.get('clause', 'code')}".strip()


def collect_limits(
    site: dict[str, Any] | None, user_limits: dict[str, Any] | None, user_id: str
) -> list[Limit]:
    limits: list[Limit] = []
    for hc in (site or {}).get("hard_constraints", []):
        if hc.get("depends_on_design"):
            continue  # resolved per building once the design exists (RFC-0006), not site-wide
        limits.append(Limit(hc["kind"], float(hc["value"]), hc["provenance"], hc["id"]))
    user_prov = {"source": "user", "user_ref": {"user_id": user_id}}
    for key, kind in (
        ("height_max_m", "height_max"),
        ("fsi_max", "fsi_max"),
        ("ground_coverage_max", "coverage_max"),
    ):
        if user_limits and user_limits.get(key) is not None:
            limits.append(Limit(kind, float(user_limits[key]), user_prov, None))
    return limits


def _conflict(
    intent: dict[str, Any], limit: Limit, message: str, params: list[str]
) -> dict[str, Any]:
    conflict: dict[str, Any] = {
        "id": fid(f"conflict:{intent['id']}:{limit.kind}:{limit.value}:{limit.constraint_id}"),
        "kind": limit.conflict_kind,
        "message": message,
        "affected_params": params,
        "resolution": "auto_resolved_by_constraint",
    }
    if limit.constraint_id:
        conflict["constraint_ref"] = limit.constraint_id
    # RFC-0006: name the rule a brief-vs-code conflict comes from
    if limit.kind in RULE_KINDS:
        conflict["rule_kind"] = limit.kind
    ref = limit.provenance.get("code_ref")
    if limit.provenance.get("source") == "code" and ref and ref.get("pack") and ref.get("clause"):
        conflict["code_ref"] = {k: ref[k] for k in ("pack", "clause", "rule_id") if k in ref}
    return conflict


def apply_limits(intent: dict[str, Any], limits: list[Limit]) -> None:
    m, net, os_ = intent["massing"], intent["network"], intent["open_space"]
    for lim in sorted(limits, key=lambda x: (x.kind, x.value, x.constraint_id or "")):
        if lim.kind == "height_max" and m["height_max"]["value"] > lim.value:
            was = m["height_max"]["value"]
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The brief suggests buildings up to {was:g} m, but {lim.source_text()} allows at most "
                    f"{lim.value:g} m. Heights will stop at {lim.value:g} m.",
                    ["/massing/height_max", "/massing/height_mean"],
                )
            )
            m["height_max"].update(value=lim.value, provenance=copy.deepcopy(lim.provenance))
            m["height_mean"]["value"] = round(min(m["height_mean"]["value"], lim.value * 0.75), 1)
            m["height_min"]["value"] = round(
                min(m["height_min"]["value"], m["height_mean"]["value"]), 1
            )
        elif lim.kind == "fsi_max" and m["fsi_target"]["value"] > lim.value:
            was = m["fsi_target"]["value"]
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The brief aims for a built intensity of FSI {was:g}, but {lim.source_text()} permits "
                    f"FSI {lim.value:g} on this plot. The design will stay within FSI {lim.value:g}.",
                    ["/massing/fsi_target"],
                )
            )
            m["fsi_target"].update(value=lim.value, provenance=copy.deepcopy(lim.provenance))
        elif lim.kind == "coverage_max" and m["ground_coverage"]["value"] > lim.value:
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"Buildings would cover {round(m['ground_coverage']['value'] * 100)}% of each plot, but "
                    f"{lim.source_text()} allows {round(lim.value * 100)}%. Coverage will be reduced.",
                    ["/massing/ground_coverage"],
                )
            )
            m["ground_coverage"].update(value=lim.value, provenance=copy.deepcopy(lim.provenance))
        elif lim.kind == "road_width_min":
            narrow = [
                lv for lv, p in sorted(net["row_width_by_level"].items()) if p["value"] < lim.value
            ]
            if narrow:
                names = ", ".join("lanes" if lv == "lane" else f"{lv} streets" for lv in narrow)
                intent["conflicts"].append(
                    _conflict(
                        intent,
                        lim,
                        f"The precedents suggest narrower {names} than {lim.source_text()} allows "
                        f"(minimum {lim.value:g} m). They will be {lim.value:g} m wide.",
                        [f"/network/row_width_by_level/{lv}" for lv in narrow],
                    )
                )
                for lv in narrow:
                    net["row_width_by_level"][lv].update(
                        value=lim.value, provenance=copy.deepcopy(lim.provenance)
                    )
        elif lim.kind == "open_space_min" and os_["ratio"]["value"] < lim.value:
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The design keeps {round(os_['ratio']['value'] * 100)}% open space, but "
                    f"{lim.source_text()} requires at least {round(lim.value * 100)}%. Open space will be increased.",
                    ["/open_space/ratio"],
                )
            )
            os_["ratio"].update(value=lim.value, provenance=copy.deepcopy(lim.provenance))
        elif lim.kind == "setback_front" and intent["street_edge"]["setback"]["value"] < lim.value:
            edge = intent["street_edge"]
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The precedents build right up to the street, but {lim.source_text()} requires a "
                    f"{lim.value:g} m front setback. Fronts will sit {lim.value:g} m back.",
                    ["/street_edge/setback"],
                )
            )
            edge["setback"].update(value=lim.value, provenance=copy.deepcopy(lim.provenance))
