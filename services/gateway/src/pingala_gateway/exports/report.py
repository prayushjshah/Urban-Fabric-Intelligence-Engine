"""Tabular facts shared by the area sheet (XLSX) and the guideline book (PDF)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pingala_gateway.exports.model import ExportModel

KIND_LABELS = {
    "fsi_max": "Maximum FSI",
    "coverage_max": "Maximum ground coverage",
    "height_max": "Maximum height",
    "setback_front": "Front setback",
    "setback_side": "Side setback",
    "setback_rear": "Rear setback",
    "road_width_min": "Minimum road width",
    "parking_min": "Minimum parking",
    "use_restriction": "Use restriction",
    "open_space_min": "Minimum open space",
}
PACK_LABELS = {"dcpr": "DCPR 2034", "udcpr": "UDCPR", "gdcr": "GDCR", "generic": "Generic"}
#: Said wherever a design on a ``generic`` site would otherwise name a code (Constitution V).
NO_STATUTORY_CHECK = "None: no statutory check"
NO_STATUTORY_NOTICE = (
    "No statutory check: this design was not checked against local statutory rules (Pingala "
    "doesn't have them for this site's location yet, or none were chosen). Only the designer's "
    "own limits and generic site limits were applied."
)
#: shown next to a code rule a planner has not verified yet (RFC-0006 review_status)
UNVERIFIED = "not yet verified by a planner"
UNIT_LABELS = {"ratio": "ratio", "share": "share", "m": "m", "spaces_per_100m2": "per 100 m²"}


def source_label(provenance: dict[str, Any] | None) -> str:
    if not provenance:
        return "not recorded"
    source = provenance.get("source", "")
    if source == "code" and provenance.get("code_ref"):
        ref = provenance["code_ref"]
        return f"{PACK_LABELS.get(ref['pack'], ref['pack'])}, {ref['clause']}"
    if source == "user":
        return "Designer's limit"
    if source == "default" and provenance.get("note"):
        return "Site limit (no code or designer limit)"
    if source == "precedent":
        refs = provenance.get("precedent_refs") or []
        return f"Precedent ({len(refs)} reference{'s' if len(refs) != 1 else ''})"
    if source == "data":  # RFC-0014: measured data and the level it came from
        level = (provenance.get("data_ref") or {}).get("level", "global")
        return {"local": "Measured data (local)", "region": "Measured data (region)"}.get(
            level, "Measured data (all places)"
        )
    return "Default"


def unverified(item: dict[str, Any]) -> bool:
    """A code rule (constraint or violation) whose review status says no planner verified it."""
    status = item.get("review_status")
    return status is not None and status != "verified"


def violation_clause(violation: dict[str, Any]) -> str:
    """Where a broken limit comes from, in plain words (RFC-0006; older variants: '')."""
    ref = violation.get("code_ref")
    if ref:
        return f"{PACK_LABELS.get(ref['pack'], ref['pack'])}, {ref['clause']}"
    return {"user": "Designer's limit", "site": "Site limit"}.get(violation.get("source", ""), "")


def unchecked_rules(variant: dict[str, Any]) -> list[dict[str, Any]]:
    """Rules the design could not be checked against (RFC-0015): not broken, not met."""
    return list((variant.get("constraint_report") or {}).get("unchecked") or [])


def unchecked_summary(variant: dict[str, Any]) -> str | None:
    """ "5 rules not checked (needs the site's zone)", or None when every rule was checked."""
    rules = unchecked_rules(variant)
    if not rules:
        return None
    count = sum(int(u.get("rule_count", 1)) for u in rules)
    needs = sorted({n.replace("_", " ") for u in rules for n in u.get("needs", [])})
    what = f" (needs the site's {', '.join(needs)})" if needs else ""
    return f"{count} rule{'s' if count != 1 else ''} not checked{what}"


def design_mode(variant: dict[str, Any]) -> str:
    """RFC-0018: the mode the variant was made in (absent = comply, UPS < 1.9.0)."""
    return "explore" if variant.get("mode") == "explore" else "comply"


def baseline_of(variant: dict[str, Any]) -> dict[str, Any] | None:
    """The Explore-mode baseline report (the code the design was not held to), or None."""
    if design_mode(variant) != "explore":
        return None
    base = (variant.get("constraint_report") or {}).get("baseline")
    return base if isinstance(base, dict) else None


def _delta(item: dict[str, Any]) -> str:
    share = item.get("delta_share")
    return f"{share * 100:+.0f}%" if isinstance(share, int | float) else f"{item['delta']:+g}"


def baseline_note(variant: dict[str, Any]) -> str | None:
    """Plain words for every export of an Explore-mode design, e.g. "Explore mode: not held to
    DCPR 2034; exceeds it on 3 rules (FSI 3.1 · DCPR 2034 allows FSI 2.4 here · +29%; ...)".
    ``None`` in Comply mode."""
    if design_mode(variant) != "explore":
        return None
    base = baseline_of(variant)
    if base is None:
        return (
            "Explore mode: no statutory baseline for this site; only the designer's limits and "
            "Pingala's safety floors applied."
        )
    label = base.get("label") or PACK_LABELS.get(base.get("pack", ""), base.get("pack", "code"))
    items = base.get("items") or []
    if not items:
        extra = " on the rules checked" if base.get("unchecked") else ""
        return (
            f"Explore mode: not held to {label}; the design is within it{extra}. Not a statutory "
            "submission."
        )
    kinds = []
    for item in items[:4]:
        what = KIND_LABELS.get(item.get("kind", ""), item.get("kind", "rule"))
        kinds.append(item["message"] if item.get("kind") == "fsi_max" else f"{what} {_delta(item)}")
    more = f"; and {len(items) - 4} more" if len(items) > 4 else ""
    return (
        f"Explore mode: not held to {label}; exceeds it on {len(items)} rule"
        f"{'s' if len(items) != 1 else ''} ({'; '.join(kinds)}{more}). Not a statutory "
        "submission: switch the project to Comply mode to design within the code."
    )


def violation_groups(violations: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Violations grouped by clause, in first-seen order ('' = not recorded)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for v in violations:
        groups.setdefault(violation_clause(v), []).append(v)
    return list(groups.items())


@dataclass
class ExportReport:
    variant: dict[str, Any]
    model: ExportModel
    site: dict[str, Any] | None = None
    code_check: dict[str, Any] | None = None
    simplifications: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """The design's own report: safety floors and the designer's limits (and, in Comply
        mode, the code)."""
        return bool(self.variant["constraint_report"]["passed"])

    @property
    def compliant(self) -> bool:
        """Never true for an Explore-mode design that goes beyond its statutory baseline
        (RFC-0018, FR-003)."""
        base = baseline_of(self.variant)
        return self.passed and not (base is not None and base.get("status") == "exceeds")

    @property
    def mode(self) -> str:
        return design_mode(self.variant)

    @property
    def statutory_check(self) -> bool:
        """Whether the design was checked against a statutory code pack. ``generic`` (no local
        rules in Pingala for the site, or none chosen) is never presented as a statutory check."""
        pack = ((self.site or {}).get("code_pack") or {}).get("id")
        return bool(pack) and pack != "generic"

    def site_area_m2(self) -> float | None:
        if self.site and self.site.get("area_ha") is not None:
            return round(float(self.site["area_ha"]) * 10_000, 1)
        return None

    def summary_rows(self) -> list[list[Any]]:
        v = self.variant
        m = v["metrics"]
        s = v["scores"]
        pack = (self.site or {}).get("code_pack") or {}
        rows: list[list[Any]] = [
            ["Variant", v["id"], ""],
            ["Seed", str(v["seed"]), ""],
            ["Site area", self.site_area_m2(), "m²"],
            [
                "Code pack",
                PACK_LABELS.get(pack.get("id", ""), pack.get("id", "not set"))
                if self.statutory_check
                else NO_STATUTORY_CHECK,
                "",
            ],
            ["Zone", pack.get("zone", ""), ""],
            ["FSI achieved", m["fsi_achieved"], "ratio"],
            ["Built-up area", m["built_area_m2"], "m²"],
            *(
                [["FSI permissible", m["fsi_permissible"], "ratio"]]
                if m.get("fsi_permissible") is not None
                else []
            ),
            *(
                [["FSI-exempt area (parking podiums)", m["fsi_exempt_area_m2"], "m²"]]
                if m.get("fsi_exempt_area_m2") is not None
                else []
            ),
            ["Open space ratio", m["open_space_ratio"], "share"],
            ["Parking provided", m["parking_provided"], "spaces"],
            ["Buildings", len(v["buildings"]), "count"],
            ["Plots", len(v["parcels"]), "count"],
            ["Blocks", len(v["blocks"]), "count"],
            ["Streets", len(v["network"]["edges"]), "count"],
            ["Score: overall", s["overall"], "0-1"],
            ["Score: yield", s["yield"], "0-1"],
            ["Score: walkability", s["walkability"], "0-1"],
            ["Score: character match", s["character_match"], "0-1"],
            ["Score: daylight (proxy)", s["daylight_proxy"], "0-1"],
            [
                "Hard constraints",
                self._verdict(),
                "",
            ],
        ]
        if self.mode == "explore" or "mode" in v:
            label = PACK_LABELS.get(pack.get("id", ""), pack.get("id", "")) or "the code"
            rows.insert(
                3,
                [
                    "Design mode",
                    f"Explore: {label} not applied; reported as a baseline"
                    if self.mode == "explore"
                    else f"Comply: {label} binds",
                    "",
                ],
            )
        base = baseline_of(v)
        if base is not None and base.get("fsi_permissible") is not None:
            allowed = float(base["fsi_permissible"])
            got = float(m["fsi_achieved"])
            at = next(i for i, r in enumerate(rows) if r[0] == "Built-up area")
            rows.insert(
                at + 1,
                [
                    f"FSI against {base.get('label', 'the code')}",
                    f"{got:g} · allows {allowed:g} here · {(got / allowed - 1) * 100:+.0f}%"
                    if allowed
                    else f"{got:g}",
                    "ratio",
                ],
            )
        not_checked = unchecked_summary(v)
        if not_checked:  # RFC-0015: said next to the verdict, never counted as broken
            rows.append(["Rules not checked", not_checked, ""])
        coverage = (m.get("block_metrics") or {}).get("ground_coverage")
        if coverage is not None:
            at = next(i for i, r in enumerate(rows) if r[0] == "Open space ratio")
            rows.insert(at + 1, ["Ground coverage", coverage, "share"])
        return rows

    def _verdict(self) -> str:
        v = self.variant
        if not self.passed:
            return f"NOT COMPLIANT: {len(v['constraint_report']['violations'])} broken"
        base = baseline_of(v)
        if self.mode == "explore":
            if base is None:
                return "designer's limits and safety floors met; no statutory baseline"
            label = base.get("label", "the code")
            if base.get("status") == "exceeds":
                n = len(base.get("items") or [])
                return (
                    f"designer's limits and safety floors met; Explore: exceeds {label} on {n} "
                    f"rule{'s' if n != 1 else ''} (not compliant with {label})"
                )
            return f"designer's limits and safety floors met; Explore: within {label}"
        return "all met" if self.statutory_check else "designer's limits met; no statutory check"

    def use_rows(self) -> list[list[Any]]:
        by_use = self.variant["metrics"]["built_area_by_use"]
        return [[use, area, "m²"] for use, area in sorted(by_use.items())]

    def plot_rows(self) -> list[list[Any]]:
        buildings: dict[str, list[dict[str, Any]]] = {}
        for item in self.model.layers["Buildings"]:
            buildings.setdefault(item.attributes["parcel_id"], []).append(
                {"id": item.id, **item.attributes}
            )
        rows: list[list[Any]] = []
        for plot in self.model.layers["Plots"]:
            area = plot.attributes["area_m2"]
            on_plot: list[dict[str, Any] | None] = [*buildings.get(plot.id, [])] or [None]
            for b in on_plot:
                if b is None:
                    rows.append(
                        [plot.id, plot.attributes["block_id"], area, "", "", 0, 0, 0, 0, 0.0, 0.0]
                    )
                    continue
                podium = b.get("structure") == "podium"
                fsi_bua = 0.0 if podium else b["bua_m2"]  # podium parking is FSI-exempt
                rows.append(
                    [
                        plot.id,
                        plot.attributes["block_id"],
                        area,
                        b["id"],
                        f"{b['use']} (podium)" if podium else b["use"],
                        b["floors"],
                        b["height_m"],
                        b["footprint_m2"],
                        b["bua_m2"],
                        round(b["footprint_m2"] / area, 3) if area else None,
                        round(fsi_bua / area, 3) if area else None,
                    ]
                )
        return rows

    def constraint_rows(self) -> list[list[Any]]:
        """Checked limits, unchecked limits and violations (never silently dropped)."""
        rows: list[list[Any]] = []
        violations = self.variant["constraint_report"]["violations"]
        broken = {v["constraint_id"] for v in violations}
        base = baseline_of(self.variant)
        # RFC-0018 Explore mode: the code was reported against, not applied
        exceeded = {i["constraint_id"] for i in (base or {}).get("items") or []}
        explore = self.mode == "explore"
        per_building: set[str] = set()
        for hc in (self.site or {}).get("hard_constraints", []):
            applies = hc.get("applies_to") or {}
            scope = applies.get("road_class") or applies.get("use") or applies.get("scope", "")
            source = source_label(hc.get("provenance"))
            if unverified(hc):
                source = f"{source}; {UNVERIFIED}"
            design = bool(hc.get("depends_on_design"))
            if design:  # RFC-0006: resolved building by building; value = least demanding case
                ref = (hc.get("provenance") or {}).get("code_ref") or {}
                if ref.get("rule_id"):
                    per_building.add(ref["rule_id"])
            status = "checked, met"
            code = (hc.get("provenance") or {}).get("source") == "code"
            if hc["id"] in broken:
                status = "BROKEN"
            elif explore and code:
                status = (
                    "EXCEEDED (Explore: not applied)"
                    if hc["id"] in exceeded
                    else "baseline, within (Explore: not applied)"
                )
            elif design:
                status = "checked per building, met"
            rows.append(
                [
                    status,
                    f"{KIND_LABELS.get(hc['kind'], hc['kind'])} ({scope})",
                    hc["value"],
                    hc.get("unit", ""),
                    "depends on each building; at least this" if design else "",
                    source,
                ]
            )
        for clause, group in violation_groups(violations):
            for v in group:
                source = clause or v["constraint_id"]
                if unverified(v):
                    source = f"{source}; {UNVERIFIED}"
                rows.append(
                    [
                        "VIOLATION",
                        v["message"],
                        v["limit"],
                        UNIT_LABELS.get(v.get("unit", ""), ""),
                        v["actual"],
                        source,
                    ]
                )
        for item in (base or {}).get("items") or []:  # RFC-0018: beyond the baseline, by how much
            source = violation_clause(item) or item["constraint_id"]
            if unverified(item):
                source = f"{source}; {UNVERIFIED}"
            rows.append(
                [
                    "EXCEEDS BASELINE",
                    f"{item['message']} ({_delta(item)})",
                    item["limit"],
                    UNIT_LABELS.get(item.get("unit", ""), ""),
                    item["actual"],
                    source,
                ]
            )
        listed: set[str] = set()
        for u in [*unchecked_rules(self.variant), *((base or {}).get("unchecked") or [])]:
            needs = ", ".join(u.get("needs", []))
            listed.update(u.get("needs", []))
            source = violation_clause(u) or u["constraint_id"]
            if unverified(u):
                source = f"{source}; {UNVERIFIED}"
            rows.append(
                [
                    "NOT CHECKED",
                    u["message"],
                    "",
                    "",
                    f"needs: {needs}" if needs else "missing details",
                    source,
                ]
            )
        for u in (self.code_check or {}).get("unchecked_limits", []):
            if u.get("waiting_for") == "design" and u.get("rule_id") in per_building:
                continue  # already listed above as a per-building constraint
            if u.get("waiting_for", "site") == "site" and set(u.get("needs", [])) & listed:
                continue  # the design's own unchecked rules above already say so
            needs = ", ".join(u.get("needs", []))
            pack = PACK_LABELS.get((self.code_check or {}).get("pack", ""), "")
            rows.append(
                [
                    "NOT CHECKED" if u.get("waiting_for", "site") == "site" else "DESIGN-DEPENDENT",
                    KIND_LABELS.get(u.get("kind", ""), u.get("kind", "")),
                    "",
                    "",
                    f"needs: {needs}" if needs else "missing details",
                    f"{pack}, {u.get('clause', '')}".strip(", "),
                ]
            )
        # A generic (no statutory rules) site has no code check to miss; the book says so instead.
        if self.code_check is None and (self.site is None or self.statutory_check):
            rows.append(
                [
                    "NOT CHECKED",
                    "Code-pack limits that need more site details",
                    "",
                    "",
                    "The code check was unavailable when this file was made; open the site's "
                    "code check before relying on this design.",
                    "",
                ]
            )
        return rows

    def advisories(self) -> list[dict[str, Any]]:
        return list((self.code_check or {}).get("advisories", []))
