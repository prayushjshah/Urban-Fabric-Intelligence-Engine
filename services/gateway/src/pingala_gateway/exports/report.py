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


def source_label(provenance: dict[str, Any] | None) -> str:
    if not provenance:
        return "not recorded"
    source = provenance.get("source", "")
    if source == "code" and provenance.get("code_ref"):
        ref = provenance["code_ref"]
        return f"{PACK_LABELS.get(ref['pack'], ref['pack'])}, {ref['clause']}"
    if source == "user":
        return "Designer's limit"
    if source == "precedent":
        refs = provenance.get("precedent_refs") or []
        return f"Precedent ({len(refs)} reference{'s' if len(refs) != 1 else ''})"
    return "Default"


@dataclass
class ExportReport:
    variant: dict[str, Any]
    model: ExportModel
    site: dict[str, Any] | None = None
    code_check: dict[str, Any] | None = None
    simplifications: list[str] = field(default_factory=list)

    @property
    def compliant(self) -> bool:
        return bool(self.variant["constraint_report"]["passed"])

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
            ["Code pack", PACK_LABELS.get(pack.get("id", ""), pack.get("id", "not set")), ""],
            ["Zone", pack.get("zone", ""), ""],
            ["FSI achieved", m["fsi_achieved"], "ratio"],
            ["Built-up area", m["built_area_m2"], "m²"],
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
                "all met"
                if self.compliant
                else f"NOT COMPLIANT: {len(v['constraint_report']['violations'])} broken",
                "",
            ],
        ]
        coverage = (m.get("block_metrics") or {}).get("ground_coverage")
        if coverage is not None:
            rows.insert(8, ["Ground coverage", coverage, "share"])
        return rows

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
                rows.append(
                    [
                        plot.id,
                        plot.attributes["block_id"],
                        area,
                        b["id"],
                        b["use"],
                        b["floors"],
                        b["height_m"],
                        b["footprint_m2"],
                        b["bua_m2"],
                        round(b["footprint_m2"] / area, 3) if area else None,
                        round(b["bua_m2"] / area, 3) if area else None,
                    ]
                )
        return rows

    def constraint_rows(self) -> list[list[Any]]:
        """Checked limits, unchecked limits and violations (never silently dropped)."""
        rows: list[list[Any]] = []
        violations = self.variant["constraint_report"]["violations"]
        broken = {v["constraint_id"] for v in violations}
        for hc in (self.site or {}).get("hard_constraints", []):
            applies = hc.get("applies_to") or {}
            scope = applies.get("road_class") or applies.get("use") or applies.get("scope", "")
            rows.append(
                [
                    "BROKEN" if hc["id"] in broken else "checked, met",
                    f"{KIND_LABELS.get(hc['kind'], hc['kind'])} ({scope})",
                    hc["value"],
                    hc.get("unit", ""),
                    "",
                    source_label(hc.get("provenance")),
                ]
            )
        for v in violations:
            rows.append(
                ["VIOLATION", v["message"], v["limit"], "", v["actual"], v["constraint_id"]]
            )
        for u in (self.code_check or {}).get("unchecked_limits", []):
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
        if self.code_check is None:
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
