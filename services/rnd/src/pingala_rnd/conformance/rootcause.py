"""Likely root cause of a mismatch cluster, traced to code (``file:line``) or to data.

A cluster key is ``kind:subject:op:reason`` (:func:`.report.cluster_key`). The reason codes of
:mod:`.checks` already say *which stage* went wrong (``not_read``: the brief reader; ``intent_*``:
the builder and its data; ``kernel_*`` / ``short:<cap>``: the kernel), so each rule below maps a
key pattern to the stage, a plain explanation and code anchors. Anchors are regexes located in
the repository when the report is built, so the line numbers stay right as the code moves.

This is a diagnosis aid for the fix-and-reinforce loop, not a verdict: each cluster also carries
its members' evidence (expected vs got) so a reader can check it.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from functools import cache
from typing import Any

#: name -> (repo-relative path, regex of the anchor line)
ANCHORS: dict[str, tuple[str, str]] = {
    "reader.storeys": ("services/intent/src/pingala_intent/signals.py",
                       r"stor\(e\)\?y\|stor\(e\)\?ys"),
    "reader.fsi": ("services/intent/src/pingala_intent/signals.py", r"\(fsi\|far\)\\s\*\(of"),
    "reader.open": ("services/intent/src/pingala_intent/signals.py",
                    r"%\\s\*\(green\|open\|park\)"),
    "reader.carfree": ("services/intent/src/pingala_intent/signals.py", r'r"car\[- \]free",'),
    "reader.places": ("services/intent/src/pingala_intent/signals.py",
                      r"places = re\.findall"),
    "reader.quantities": ("services/intent/src/pingala_intent/signals.py",
                          r"def read_quantities"),
    "reader.rules": ("services/intent/src/pingala_intent/signals.py", r"def read_brief_rules"),
    "builder.height_max": ("services/intent/src/pingala_intent/builder.py",
                           r'h_max, hmax, _ = self\.value\("height_max"'),
    "builder.storeys": ("services/intent/src/pingala_intent/builder.py", r"if s\.storeys_max:"),
    "builder.blocks": ("services/intent/src/pingala_intent/builder.py",
                       r"size_min, size_max, perimeter = self\._blocks"),
    "builder.pedestrian": ("services/intent/src/pingala_intent/builder.py",
                           r'self\.value\("pedestrian_only_share"'),
    "builder.organic": ("services/intent/src/pingala_intent/builder.py", r"def _organicness"),
    "density.resolve": ("services/intent/src/pingala_intent/density.py",
                        r"    def resolve\(self\)"),
    "density.secondary": ("services/intent/src/pingala_intent/density.py",
                          r"    def secondary\(self"),
    "density.tertiary": ("services/intent/src/pingala_intent/density.py",
                         r"    def tertiary\(self"),
    "density.context": ("services/intent/src/pingala_intent/density.py", r"    def context\(self"),
    "conflicts.code": ("services/intent/src/pingala_intent/conflicts.py",
                       r"def add_code_conflicts"),
    "edit.rules": ("services/intent/src/pingala_intent/mock.py", r"^EDIT_RULES: list"),
    "edit.fallback": ("services/intent/src/pingala_intent/mock.py",
                      r"patch, summary = text_to_patch\(parent, request_words"),
    "edit.green": ("services/intent/src/pingala_intent/mock.py", r'"/open_space/ratio",'),
    "kernel.cap_reason": ("libs/kernel/src/pingala_kernel/stages/s4_massing.py",
                          r"def _cap_reason"),
    "kernel.cap_labels": ("libs/kernel/src/pingala_kernel/stages/s4_massing.py",
                          r'"intent_height": "the precedents'),
    "kernel.envelope": ("libs/kernel/src/pingala_kernel/heightpolicy.py", r"def envelope_cap"),
    "kernel.floors_cap": ("libs/kernel/src/pingala_kernel/typology.py", r"def floors_cap"),
    "kernel.typology_select": ("libs/kernel/src/pingala_kernel/typology.py",
                               r"^def select\(ctx"),
    "kernel.parking": ("libs/kernel/src/pingala_kernel/stages/s8_parking.py",
                       r"share_street = 0\.0 if car_free"),
    "kernel.network": ("libs/kernel/src/pingala_kernel/stages/s1_network.py",
                       r'ped_share = float\(pval\(mob\.get\("pedestrian_only_share"'),
    "kernel.open_space": ("libs/kernel/src/pingala_kernel/stages/s7_open_space.py",
                          r"^def run\(ctx"),
    "kernel.parcels": ("libs/kernel/src/pingala_kernel/stages/s3_parcels.py", r"^def run\(ctx"),
    "kernel.shortfall": ("libs/kernel/src/pingala_kernel/stages/s4_massing.py",
                         r"Why the FSI target is not met"),
}


@cache
def locate(name: str) -> str:
    """``path:line`` of an anchor (``path`` alone when the pattern is not found)."""
    from pingala_rnd.conformance.build import repo_root

    rel, pattern = ANCHORS[name]
    try:
        text = (repo_root() / rel).read_text(encoding="utf-8").splitlines()
    except OSError:
        return rel
    rx = re.compile(pattern)
    for i, line in enumerate(text, 1):
        if rx.search(line):
            return f"{rel}:{i}"
    return rel


#: (key regex, stage, cause, anchors) - first match wins
RULES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (r"^run:", "harness/runtime",
     "The scenario did not finish (Python error or native crash); see the run record's trace.",
     ()),
    (r":edit_applied:edit_not_understood$", "edit reader (rules fallback)",
     "The rule-based chat-edit fallback only knows taller/lower, denser/less dense, more green, "
     "fewer cars, glazing, plots and podiums: numbers ('FSI 7', 'max height 200 m', '10 floors', "
     "'30% open space'), block size and named places are not understood, so nothing is applied.",
     ("edit.rules", "edit.fallback")),
    (r":edit_applied:edit_(question|no_change|conflict|error)$", "edit reader",
     "The edit reader answered with a question or a change that moves nothing (locked, capped or "
     "already at the value).", ("edit.fallback",)),
    (r":(fsi_target|height_cap|storeys_cap|open_min|car_free|direction|height_reach|"
     r"safety_\w+|comply_\w+|explore_delta):edit_not_applied$", "edit reader",
     "Edit checks fail because the edit was never applied (see the edit_applied cluster).",
     ("edit.rules",)),
    (r":fsi_target:short:intent_height$", "builder + kernel (height policy)",
     "The stated FSI is not reached: plots stop at the intent's upper height, which the builder "
     "takes from the library's measured heights (mean + 2 SD) even when the brief states an FSI; "
     "nothing raises the height allowance to what the stated FSI needs, so the kernel reports "
     "'the precedents' upper height' as the binding cap (an engine choice, not a user cap or a "
     "safety floor).", ("builder.height_max", "kernel.cap_reason", "kernel.cap_labels")),
    (r":fsi_target:short:street_envelope$", "kernel (street envelope)",
     "The daylight envelope to the street caps plot heights, so the stated FSI is not reached "
     "(a design rule, not a user cap or safety floor in the owner's list).",
     ("kernel.envelope", "kernel.cap_reason")),
    (r":fsi_target:short:(typology_character|context_gradient)$", "kernel (typology / context)",
     "The typology's character height or the context step caps plots below what the stated FSI "
     "needs.", ("kernel.floors_cap", "kernel.cap_reason")),
    (r":fsi_target:short:(plate_shrinks_with_height|plot_size)$", "kernel (spacing floors)",
     "Spacing that grows with height leaves too little plate on most plots, but the explanation "
     "does not attribute the majority of the capped plots to it.",
     ("kernel.cap_reason",)),
    (r":fsi_target:short_unreported$", "kernel (shortfall report)",
     "The FSI falls short and the variant carries no fsi_shortfall explanation.",
     ("kernel.shortfall",)),
    (r":fsi_target:not_read$", "brief reader",
     "The brief's amount (FSI / homes / people / built-up area) was not read into the intent "
     "(the FSI target does not carry the user's number).",
     ("reader.fsi", "reader.quantities")),
    (r":fsi_target:intent_target_differs$", "builder (density hierarchy)",
     "The intent's FSI target differs from the stated one although the brief was read.",
     ("density.resolve",)),
    (r":fsi_target:overshoot$", "kernel (volume)",
     "The design builds more floor area than the stated FSI.", ("kernel.shortfall",)),
    (r":(height_cap|storeys_cap):not_read$", "brief reader",
     "The stated maximum height is not read: the rule reader parses storeys/floors but has no "
     "pattern for 'max height N m' / 'N metres', so the intent keeps the data height.",
     ("reader.storeys", "builder.height_max")),
    (r":(height_cap|storeys_cap):intent_above$", "builder",
     "The intent's height_max is above the stated cap although the brief was read.",
     ("builder.storeys",)),
    (r":(height_cap|storeys_cap):kernel_exceeds$", "kernel (massing)",
     "The kernel builds above the intent's (stated) maximum height.", ("kernel.cap_reason",)),
    (r":(height_reach|storeys_reach):tallest_short", "builder + kernel (height policy)",
     "The design falls short on FSI but the tallest building stays well below the stated maximum "
     "height: the allowance the user gave is not used before the FSI is given up.",
     ("builder.height_max", "kernel.cap_reason")),
    (r":open_min:not_read$", "brief reader",
     "The open-space share is not read ('Keep N% of the site as parks' / 'N% open space' "
     "phrasings outside the rule reader's 'N% green|open|park' pattern).", ("reader.open",)),
    (r":open_min:(kernel_below|intent_below)$", "kernel (open space)",
     "The design keeps less open space than the stated / edited share.", ("kernel.open_space",)),
    (r":car_free:not_read$", "brief reader / edit reader",
     "Car-free is not read into car_access_level 'none'.", ("reader.carfree", "edit.rules")),
    (r":car_free:on_street_parking$", "kernel (parking)",
     "Car access is 'none' but on-street parking remains.", ("kernel.parking",)),
    (r":safety_spacing:", "kernel (safety floor)", "Spacing violations in the design as built.",
     ("kernel.cap_reason",)),
    (r":safety_streets:", "kernel (network)", "Streets missing, too narrow or with issues.",
     ("kernel.network",)),
    (r":comply_", "kernel (code check)", "Comply mode: the design exceeds the code or presents "
     "violations as compliant.", ("conflicts.code",)),
    (r":explore_delta:", "kernel (baseline report)", "Explore on a DCPR site without the code "
     "delta.", ("conflicts.code",)),
    (r":contradiction_surfaced:not_surfaced$", "intent conflicts",
     "The brief contradicts itself but nothing surfaces it: intent conflicts are only "
     "'brief_vs_code', so car-free-but-drive-to-every-plot and similar internal contradictions are "
     "silent (constitution: conflicts are surfaced, never silent).", ("conflicts.code",)),
    (r":direction:(wrong_direction|too_small)$", "edit reader + kernel",
     "The edit changes the intent but the design barely moves (or moves the wrong way) on the "
     "named metric: the rule edit's step is small (e.g. more green = open space +0.05) and the "
     "optimiser's top option can differ from the edited intent.", ("edit.green", "edit.rules")),
    (r"^oracle:original:fsi:intent_", "builder + data (density hierarchy)",
     "The intent's FSI target is outside Claude's range: the density hierarchy took it from a tier "
     "whose data disagrees (named place / feel / surroundings / code tiers), or the named place "
     "was not read.", ("density.resolve", "density.secondary", "density.tertiary",
                       "density.context", "reader.places")),
    (r"^oracle:original:fsi:kernel_low$", "kernel (volume delivery)",
     "The intent's FSI target is inside Claude's range but the kernel delivers far less (the "
     "height caps bind: see the FSI shortfall clusters).",
     ("kernel.cap_reason", "builder.height_max")),
    (r"^oracle:original:fsi:kernel_high$", "kernel (volume)", "Delivered FSI above expectations.",
     ("kernel.shortfall",)),
    (r"^oracle:original:height_max_m:intent_", "builder + data (heights)",
     "The intent's tallest height (library heights, mean + 2 SD of the region's places) is outside "
     "Claude's range for this brief.", ("builder.height_max",)),
    (r"^oracle:original:height_max_m:kernel_", "kernel (height policy)",
     "The intent's height is in range but the built tallest building is not.",
     ("kernel.cap_reason",)),
    (r"^oracle:original:block_area_m2:intent_", "builder + data (blocks)",
     "The intent's block size (precedents' measured blocks) is outside Claude's range.",
     ("builder.blocks",)),
    (r"^oracle:original:block_area_m2:kernel_", "kernel (parcels / blocks)",
     "The intent's block size is in range but the kernel's blocks are not (subdivision, context "
     "streets cutting the site).", ("kernel.parcels",)),
    (r"^oracle:original:open_share:intent_", "builder + data (open space)",
     "The intent's open-space ratio is outside Claude's range.", ("kernel.open_space",)),
    (r"^oracle:original:open_share:kernel_", "kernel (open space)",
     "The intent's open space is in range but the design's is not.", ("kernel.open_space",)),
    (r"^oracle:original:pedestrian_share:intent_", "builder + data (pedestrian streets)",
     "The intent's pedestrian-only share (a quantile of the library's measured places) is outside "
     "Claude's range (e.g. superblocks, Venice, pols want most inner streets pedestrian).",
     ("builder.pedestrian",)),
    (r"^oracle:original:pedestrian_share:kernel_", "kernel (network)",
     "The intent's pedestrian share is in range but the network's is not.", ("kernel.network",)),
    (r"^oracle:original:typology:", "kernel (typology selection) + reader (places)",
     "The dominant building typology differs from Claude's: the kernel's typology selection "
     "(site / climate / brief-word evidence) does not map the named place or feel to its type, "
     "and the rule reader only reads places written 'like <Capitalised Name>'.",
     ("kernel.typology_select", "reader.places")),
    (r"^oracle:original:street_pattern:intent_", "builder + data (street pattern)",
     "The intent's organicness contradicts Claude's street pattern (precedents chosen for the "
     "brief have a different pattern).", ("builder.organic", "reader.places")),
    (r"^oracle:original:street_pattern:kernel_", "kernel (network)",
     "The intent's organicness points the right way but the built street pattern does not "
     "(context streets continued into the site dominate the orientation).",
     ("kernel.network",)),
    (r"^oracle:original:car_access:", "brief reader / builder",
     "Car access differs from Claude's reading of the brief.", ("reader.carfree",)),
    (r"^oracle:edit:[\w.]+:edit_not_applied$", "edit reader (rules fallback)",
     "The edit was not applied, so its expected effect is missing.", ("edit.rules",)),
    (r"^oracle:edit:[\w.]+:direction:", "edit reader + kernel",
     "The edited design moves the wrong way (or not at all) on a metric Claude expects the edit "
     "to change.", ("edit.rules", "kernel.cap_reason")),
    (r"^oracle:edit:[\w.]+:magnitude:", "edit reader + kernel",
     "The edit moves the right way but by a different amount than Claude expects (rule edits "
     "use fixed steps: x1.2 / x1.25 / +0.05).", ("edit.rules",)),
    (r"^oracle:edit:(typology|street_pattern)", "kernel + edit catalogue",
     "A named-place edit does not change the typology / street pattern: the edit catalogue has "
     "no place or typology parameter, so a place can only be approximated by numbers.",
     ("edit.rules", "kernel.typology_select")),
)


def _evidence(members: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    got = [m.get("got") for m in members if isinstance(m.get("got"), int | float)]
    out: dict[str, Any] = {}
    if got:
        out["got_median"] = round(statistics.median(got), 3)
    exp = [m.get("expected") for m in members if isinstance(m.get("expected"), int | float)]
    if exp:
        out["expected_median"] = round(statistics.median(exp), 3)
    labels = [m.get("got") for m in members if isinstance(m.get("got"), str)]
    if labels:
        out["got_labels"] = dict(Counter(labels).most_common(5))
    return out


def root_cause(key: str, members: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    for pattern, stage, cause, anchors in RULES:
        if re.search(pattern, key):
            return {"stage": stage, "cause": cause, "where": [locate(a) for a in anchors],
                    "evidence": _evidence(members)}
    return {"stage": "unclassified", "cause": "No rule yet: inspect the example.", "where": [],
            "evidence": _evidence(members)}


__all__ = ["ANCHORS", "RULES", "locate", "root_cause"]
