"""Pass/fail checks per scenario: hard checks (deterministic, no model) and oracle checks.

**Hard checks** test what the brief or the edit *states* (ground truth) and the floors that always
hold. They are generated per scenario (:func:`hard_checks`, :func:`edit_hard_checks`) and stored
in the scenario JSON, then evaluated on the measured result (:func:`evaluate_hard`).

**Oracle checks** compare the result with Claude's expectation (a range or a label per metric,
:mod:`.oracle`) inside a tolerance band (:func:`evaluate_oracle`). Where a hard check covers the
same metric (the brief states it), the oracle check is marked ``covered`` and left out of the
oracle pass rate: user-stated values are ground truth, Claude's numbers are expectations.

Every failing check carries a ``reason`` code (e.g. ``not_read``, ``short:intent_height``,
``intent_outside``, ``kernel_outside``) so failures cluster by cause (:mod:`.report`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CHECKS_VERSION = "conformance-checks/1.1.0"

#: stated FSI / built-up area: achieved within this share of the target
FSI_TOL = 0.05
#: a stated maximum height is exceeded only beyond this (floor rounding)
HEIGHT_SLACK_M = 0.5
#: "the tallest reaches >= 90% of it" when the FSI needs tall buildings
REACH = 0.90
#: one storey, as the kernel builds them: a stated cap is reached to within one whole floor
FLOOR_HEIGHT_M = 3.2
#: a stated open-space share holds within this (absolute)
OPEN_SLACK = 0.02
#: relative edits ("more green", "denser") must move the metric at least this much
DIRECTION_MIN = 0.03
#: shares move at least this much (absolute) for a direction check
DIRECTION_MIN_SHARE = 0.01
#: oracle numeric band: Claude's range widened by this share (numbers) / absolute (shares)
ORACLE_TOL = 0.10
ORACLE_TOL_SHARE = 0.05
#: an edit effect "same" means the ratio stays inside 1 +/- this
SAME_BAND = 0.05

#: caps that legitimately stop the FSI short (a user cap or a safety floor); the kernel names
#: them in ``block_metrics.volume.plots_at_cap`` (``pingala_kernel.stages.s4_massing.CAP_LABELS``)
USER_CAPS = frozenset({"brief_height"})
SAFETY_CAPS = frozenset({"plot_size", "plate_shrinks_with_height"})
#: the code's caps count only in Comply (Explore reports the code, it does not apply it)
CODE_CAPS = frozenset({"code", "code_height_limit"})
#: engine choices that are NOT a reason to miss a stated FSI (the precedents' upper height, the
#: typology's character height, the context step, the daylight envelope)
ENGINE_CAPS = frozenset(
    {"intent_height", "typology_character", "context_gradient", "street_envelope"}
)

SHARE_METRICS = frozenset({"open_share", "pedestrian_share"})
ORACLE_NUMERIC = ("fsi", "height_max_m", "block_area_m2", "open_share", "pedestrian_share")
ORACLE_LABELS = ("typology", "street_pattern", "car_access")
EDIT_METRICS = (
    "fsi", "height_max_m", "block_area_m2", "open_share", "pedestrian_share", "on_street_parking"
)

#: stated keys an edit type replaces (the rest of the brief's statements must still hold)
SUPERSEDES: dict[str, frozenset[str]] = {
    "set_fsi": frozenset({"fsi", "units", "population", "bua_m2"}),
    "denser": frozenset({"fsi", "units", "population", "bua_m2"}),
    "less_dense": frozenset({"fsi", "units", "population", "bua_m2"}),
    "set_height": frozenset({"height_max_m", "storeys_max"}),
    "set_storeys": frozenset({"height_max_m", "storeys_max"}),
    "taller": frozenset({"height_max_m", "storeys_max"}),
    "set_open_space": frozenset({"open_space_min"}),
    "car_free": frozenset(),
    "place": frozenset(),
}

#: direction edits: (metric, +1 up / -1 down)
DIRECTION_EDITS: dict[str, tuple[str, int]] = {
    "more_green": ("open_share", 1),
    "smaller_blocks": ("block_area_m2", -1),
    "denser": ("fsi", 1),
    "less_dense": ("fsi", -1),
    "taller": ("height_max_m", 1),
    "lower": ("height_max_m", -1),
}

#: oracle metric -> stated keys that make it a hard check instead
COVERED_BY: dict[str, tuple[str, ...]] = {
    "fsi": ("fsi", "bua_m2"),
    "height_max_m": ("height_max_m", "storeys_max"),
    "open_share": ("open_space_min",),
    "car_access": ("car_free",),
}


# ------------------------------------------------------------------------------ spec


def _c(cid: str, subject: str, op: str, **params: Any) -> dict[str, Any]:
    return {"id": cid, "kind": "hard", "subject": subject, "op": op, "params": params}


def stated_checks(stated: Mapping[str, Any], subject: str, prefix: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if "fsi" in stated:
        out.append(_c(f"{prefix}.fsi", subject, "fsi_target", target=stated["fsi"], basis="fsi"))
    if "bua_m2" in stated:
        out.append(_c(f"{prefix}.bua", subject, "fsi_target", bua_m2=stated["bua_m2"],
                      basis="bua"))
    for key in ("units", "population"):
        if key in stated:
            out.append(_c(f"{prefix}.{key}", subject, "fsi_target", amount=stated[key], basis=key))
    if "height_max_m" in stated:
        h = float(stated["height_max_m"])
        out.append(_c(f"{prefix}.height_cap", subject, "height_cap", target_m=h))
        out.append(_c(f"{prefix}.height_reach", subject, "height_reach", target_m=h))
    if "storeys_max" in stated:
        n = int(stated["storeys_max"])
        out.append(_c(f"{prefix}.storeys_cap", subject, "storeys_cap", floors=n))
        out.append(_c(f"{prefix}.storeys_reach", subject, "storeys_reach", floors=n))
    if "open_space_min" in stated:
        out.append(_c(f"{prefix}.open_space", subject, "open_min", share=stated["open_space_min"]))
    if stated.get("car_free"):
        out.append(_c(f"{prefix}.car_free", subject, "car_free"))
    return out


def floor_checks(subject: str, mode: str, pack: str | None) -> list[dict[str, Any]]:
    prefix = "floor" if subject == "original" else "edit.floor"
    out = [
        _c(f"{prefix}.spacing", subject, "safety_spacing"),
        _c(f"{prefix}.streets", subject, "safety_streets"),
        _c(f"{prefix}.heights", subject, "safety_heights"),
    ]
    mprefix = "mode" if subject == "original" else "edit.mode"
    if mode == "comply":
        out += [
            _c(f"{mprefix}.comply_honest", subject, "comply_honest"),
            _c(f"{mprefix}.comply_code_fsi", subject, "comply_code_fsi"),
            _c(f"{mprefix}.comply_code_height", subject, "comply_code_height"),
        ]
    elif pack == "dcpr":
        out.append(_c(f"{mprefix}.explore_delta", subject, "explore_delta"))
    return out


def hard_checks(scenario: Mapping[str, Any]) -> list[dict[str, Any]]:
    brief = scenario["brief"]
    checks = stated_checks(brief["stated"], "original", "stated")
    if brief.get("contradiction"):
        checks.append(_c("contradiction.surfaced", "original", "contradiction_surfaced",
                         kind=brief["contradiction"]))
    checks += floor_checks("original", scenario["mode"], scenario["code"]["pack"])
    return checks


def edit_hard_checks(scenario: Mapping[str, Any]) -> list[dict[str, Any]]:
    edit = scenario["edit"]
    kind, params = edit["type"], edit.get("params") or {}
    out = [_c("edit.applied", "edit", "edit_applied")]
    if kind == "set_fsi":
        out.append(_c("edit.fsi", "edit", "fsi_target", target=params["fsi"], basis="fsi"))
    elif kind == "set_height":
        h = float(params["height_max_m"])
        out += [_c("edit.height_cap", "edit", "height_cap", target_m=h),
                _c("edit.height_reach", "edit", "height_reach", target_m=h)]
    elif kind == "set_storeys":
        n = int(params["storeys_max"])
        out += [_c("edit.storeys_cap", "edit", "storeys_cap", floors=n)]
    elif kind == "set_open_space":
        out.append(_c("edit.open_space", "edit", "open_min", share=params["open_space_min"]))
    elif kind == "car_free":
        out.append(_c("edit.car_free", "edit", "car_free"))
    if kind in DIRECTION_EDITS:
        metric, sign = DIRECTION_EDITS[kind]
        out.append(_c(f"edit.direction.{metric}", "edit", "direction", metric=metric, sign=sign))
    superseded = SUPERSEDES.get(kind, frozenset())
    kept = {k: v for k, v in scenario["brief"]["stated"].items() if k not in superseded}
    out += [
        {**c, "id": c["id"].replace("keep.", "edit.keep.", 1)}
        for c in stated_checks(kept, "edit", "keep")
        if c["op"] not in ("height_reach", "storeys_reach")  # reach belongs to the original ask
    ]
    out += floor_checks("edit", scenario["mode"], scenario["code"]["pack"])
    return out


def oracle_families(scenario: Mapping[str, Any]) -> list[dict[str, Any]]:
    stated = scenario["brief"]["stated"]
    out = []
    for metric in (*ORACLE_NUMERIC, *ORACLE_LABELS):
        covered = any(k in stated for k in COVERED_BY.get(metric, ()))
        out.append({"id": f"oracle.{metric}", "kind": "oracle", "subject": "original",
                    "metric": metric, "covered": covered})
    return out


# ------------------------------------------------------------------------------ evaluation


def _res(check: Mapping[str, Any], status: str, reason: str = "", expected: Any = None,
         got: Any = None, note: str = "") -> dict[str, Any]:
    return {
        "id": check["id"],
        "kind": check.get("kind", "hard"),
        "subject": check.get("subject", "original"),
        "op": check.get("op") or check.get("metric"),
        "status": status,
        "reason": reason,
        "expected": expected,
        "got": got,
        "note": note,
    }


def fsi_explained(m: Mapping[str, Any], mode: str) -> tuple[bool, str | None]:
    """Is a shortfall explained by a user cap or a safety floor (Comply: also the code)?"""
    caps = {k: int(v) for k, v in (m.get("plots_at_cap") or {}).items()}
    if not m.get("shortfall_text") or not caps:
        return False, None
    legit = USER_CAPS | SAFETY_CAPS | (CODE_CAPS if mode == "comply" else frozenset())
    total = sum(caps.values())
    good = sum(v for k, v in caps.items() if k in legit)
    top = max(caps, key=lambda k: (caps[k], k))
    return good * 2 >= total, top


def _fsi_target(check: Mapping[str, Any], run: Mapping[str, Any], view: Mapping[str, Any],
                ctx: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """The FSI the check expects, or ``(None, reason)``."""
    p = check["params"]
    basis = p.get("basis", "fsi")
    if basis == "fsi":
        return float(p["target"]), None
    if basis == "bua":
        area = float(ctx.get("site_area_m2") or 0)
        return (float(p["bua_m2"]) / area, None) if area > 0 else (None, "no_site_area")
    # homes / people: the engine converts with its own factors; the intent must have read it.
    # The converted target counts as read whether its provenance stayed ``user`` or a later cap
    # (in Comply, the code) took it over: the density hierarchy's chain says the amount was used
    # (RFC-0018, ``fsi_basis.chain``), and the code cap is the same cap basis ``fsi`` allows.
    intent = view.get("intent") or {}
    chain = " ".join(str(x) for x in (intent.get("fsi_chain") or []))
    used_amount = "=used" in chain and any(
        k in chain for k in ("homes", "population", "dwellings", "persons", "gfa")
    )
    if intent.get("fsi_target") is None or not (
        intent.get("fsi_source") == "user" or used_amount
    ):
        return None, "not_read"
    return float(intent["fsi_target"]), None


def evaluate_hard(check: Mapping[str, Any], run: Mapping[str, Any], scenario: Mapping[str, Any],
                  view_name: str = "top") -> dict[str, Any]:
    """Evaluate one hard check on the run record (``view_name``: ``top`` | ``briefed``)."""
    subject = check.get("subject", "original")
    part = run.get(subject) or {}
    mode = scenario["mode"]
    ctx = run.get("site_caps") or {}
    op = check["op"]
    if op == "edit_applied":
        status = part.get("status")
        ok = status in ("applied", "options_chosen")
        return _res(check, "pass" if ok else "fail", "" if ok else f"edit_{status}",
                    "applied", status, str(part.get("summary") or "")[:200])
    if subject == "edit" and part.get("status") not in ("applied", "options_chosen"):
        # blocked: ``edit.applied`` carries the failure; the rest can't be judged
        return _res(check, "na", "edit_not_applied", None, part.get("status"))
    m = part.get(view_name)
    if not m:
        return _res(check, "fail", "no_result", None, part.get("status") or run.get("status"))
    intent = part.get("intent") or {}
    p = check.get("params") or {}
    if op == "fsi_target":
        target, why = _fsi_target(check, run, part, ctx)
        if target is None:
            return _res(check, "fail", why or "no_target")
        if mode == "comply" and ctx.get("code_fsi"):
            target = min(target, float(ctx["code_fsi"]))
        got = float(m["fsi"])
        ratio = got / target if target > 0 else 0.0
        exp = round(target, 3)
        if abs(ratio - 1) <= FSI_TOL:
            return _res(check, "pass", "", exp, got)
        if ratio > 1:
            return _res(check, "fail", "overshoot", exp, got)
        it = intent.get("fsi_target")
        if it is not None and abs(it / target - 1) > FSI_TOL and p.get("basis") == "fsi":
            reason = "not_read" if intent.get("fsi_source") != "user" else "intent_target_differs"
            return _res(check, "fail", reason, exp, got, f"intent FSI {it}")
        ok, top = fsi_explained(m, mode)
        if ok:
            return _res(check, "pass", "explained", exp, got, f"binding: {top}")
        if not m.get("shortfall_text"):
            return _res(check, "fail", "short_unreported", exp, got)
        return _res(check, "fail", f"short:{top}", exp, got, str(m.get("shortfall_text"))[:200])
    if op in ("height_cap", "height_reach"):
        target = float(p["target_m"])
        if mode == "comply" and ctx.get("code_height_fixed_m"):
            target = min(target, float(ctx["code_height_fixed_m"]))
        got = float(m["height_max_m"])
        if op == "height_cap":
            if got <= target + HEIGHT_SLACK_M:
                return _res(check, "pass", "", target, got)
            ih = intent.get("height_max_m")
            missed = _misread(subject, intent, "height")
            if missed:
                return _res(check, "fail", missed, target, got, f"intent height_max {ih}")
            if ih is not None and ih > target + HEIGHT_SLACK_M:
                return _res(check, "fail", "intent_above", target, got, f"intent height_max {ih}")
            return _res(check, "fail", "kernel_exceeds", target, got,
                        f"intent height_max {ih}")
        return _reach(check, m, got, target, REACH * target, mode)
    if op in ("storeys_cap", "storeys_reach"):
        n = int(p["floors"])
        got = int(m["floors_max"])
        if op == "storeys_cap":
            if got <= n:
                return _res(check, "pass", "", n, got)
            ih = intent.get("height_max_m")
            reason = _misread(subject, intent, "storeys") or "kernel_exceeds"
            if reason == "kernel_exceeds" and ih is not None and ih > n * 3.2 + 3.2:
                reason = "intent_above"
            return _res(check, "fail", reason, n, got, f"intent height_max {ih}")
        return _reach(check, m, got, float(n), REACH * n, mode, storeys=True)
    if op == "open_min":
        share = float(p["share"])
        got = float(m["open_share"])
        if got >= share - OPEN_SLACK:
            return _res(check, "pass", "", share, got)
        io = intent.get("open_space_ratio")
        reason = _misread(subject, intent, "open") or "kernel_below"
        if reason == "kernel_below" and io is not None and io < share - OPEN_SLACK:
            reason = "intent_below"
        return _res(check, "fail", reason, share, got, f"intent open ratio {io}")
    if op == "car_free":
        access = intent.get("car_access")
        on_street = int(m["on_street_parking"])
        if access == "none" and on_street == 0:
            return _res(check, "pass", "", "none/0", f"{access}/{on_street}")
        reason = "not_read" if access != "none" else "on_street_parking"
        return _res(check, "fail", reason, "none/0", f"{access}/{on_street}")
    if op == "safety_spacing":
        v = int(m["spacing_violations"])
        return _res(check, "pass" if v == 0 else "fail", "" if v == 0 else "spacing", 0, v)
    if op == "safety_streets":
        bad = []
        if not m["edges"]:
            bad.append("no_streets")
        if m["street_issues"]:
            bad.append("street_issues")
        if m["narrow_edges"]:
            bad.append("narrow_streets")
        return _res(check, "fail" if bad else "pass", ",".join(bad), "workable",
                    {"edges": m["edges"], "issues": m["street_issues"],
                     "narrow": m["narrow_edges"]})
    if op == "safety_heights":
        ok = bool(m["heights_ok"])
        return _res(check, "pass" if ok else "fail", "" if ok else "heights_missing",
                    True, m["buildings"])
    if op == "comply_honest":
        ok = bool(m["passed"]) == (int(m["violations"]) == 0)
        return _res(check, "pass" if ok else "fail", "" if ok else "violations_as_compliant",
                    "passed == no violations",
                    {"passed": m["passed"], "violations": m["violations"]})
    if op == "comply_code_fsi":
        cap = ctx.get("code_fsi")
        if cap is None:
            return _res(check, "na", "no_code_fsi")
        ok = float(m["fsi"]) <= float(cap) * (1 + 0.02)
        return _res(check, "pass" if ok else "fail", "" if ok else "above_code_fsi", cap, m["fsi"])
    if op == "comply_code_height":
        # only a fixed code height caps the site; a street-width height (DCPR Reg. 19) depends on
        # the design and is checked per building by the kernel (``comply_honest``)
        cap = ctx.get("code_height_fixed_m")
        if cap is None:
            return _res(check, "na", "no_fixed_code_height")
        ok = float(m["height_max_m"]) <= float(cap) + HEIGHT_SLACK_M
        return _res(check, "pass" if ok else "fail", "" if ok else "above_code_height", cap,
                    m["height_max_m"])
    if op == "explore_delta":
        base = m.get("baseline") or {}
        ok = base.get("pack") == "dcpr" and base.get("fsi_permissible") is not None
        return _res(check, "pass" if ok else "fail", "" if ok else "no_code_delta", "dcpr delta",
                    base or None)
    if op == "contradiction_surfaced":
        return _surfaced(check, part, m)
    if op == "direction":
        orig = (run.get("original") or {}).get(view_name) or {}
        metric, sign = p["metric"], int(p["sign"])
        a, b = orig.get(metric), m.get(metric)
        if a is None or b is None:
            return _res(check, "fail", "no_result")
        a, b = float(a), float(b)
        if metric in SHARE_METRICS:
            moved = (b - a) * sign >= DIRECTION_MIN_SHARE
        else:
            moved = a > 0 and (b / a - 1) * sign >= DIRECTION_MIN
        reason = "" if moved else ("wrong_direction" if (b - a) * sign < 0 else "too_small")
        return _res(check, "pass" if moved else "fail", reason, f"{'+' if sign > 0 else '-'}",
                    {"before": a, "after": b})
    return _res(check, "na", f"unknown_op:{op}")


def _misread(subject: str, intent: Mapping[str, Any], what: str) -> str | None:
    """``not_read`` when the brief reader has no signal for the stated value (the brief's
    reading, ``brief_reading.signals``); ``None`` when it read one (then the builder moved it).
    For an edit the signals are the original brief's, so the edited value decides."""
    if subject != "original":
        return None
    signals = intent.get("signals") or {}
    if what in ("height", "storeys"):
        # RFC-0020: the reader carries both a height in metres and a storey count
        read = signals.get("height_max_m") or signals.get("storeys_max")
        return None if read else "not_read"
    if what == "open":
        return None if signals.get("open_space_share") else "not_read"
    return None


def _reach(check: Mapping[str, Any], m: Mapping[str, Any], got: float, target: float,
           need: float, mode: str = "explore", storeys: bool = False) -> dict[str, Any]:
    """The tallest building uses the height the brief allowed, when the FSI falls short.

    Two allowances, both evidenced on the 2026-09-23 baseline and both matching what the stated
    FSI check already does (:func:`fsi_explained`):

    - **one storey of granularity.** Floors are whole and 3.2 m tall, so a stated 18 m cap gives
      5 floors = 16.0 m and the next floor (19.2 m) would break the cap. Asking for 90% of 18 m
      = 16.2 m asks for a building that cannot be built under the cap.
    - **a legitimate binding cap.** A safety floor (``plot_size``,
      ``plate_shrinks_with_height``) or, in Comply, the code, is the same reason the stated FSI
      check accepts for falling short: the plot cannot hold a taller building at all. An
      *engine* cap (``intent_height``, ``typology_character``, ``context_gradient``,
      ``street_envelope``) still fails: there the design gave up height it was allowed.
    """
    goal = m.get("fsi_goal")
    short = goal is not None and float(m["fsi"]) < float(goal) * (1 - FSI_TOL)
    if not short:
        return _res(check, "na", "fsi_met", need, got)
    if got >= need - 1e-6:
        return _res(check, "pass", "", need, got)
    step = 1.0 if storeys else FLOOR_HEIGHT_M
    if got + step > target + 1e-6:
        # one more floor would break the stated cap: the design is already as tall as allowed
        return _res(check, "pass", "at_cap_within_a_floor", need, got)
    caps = {k: int(v) for k, v in (m.get("plots_at_cap") or {}).items()}
    if caps:
        legit = USER_CAPS | SAFETY_CAPS | (CODE_CAPS if mode == "comply" else frozenset())
        top = max(caps, key=lambda k: (caps[k], k))
        good = sum(v for k, v in caps.items() if k in legit)
        if good * 2 >= sum(caps.values()):
            return _res(check, "pass", f"explained:{top}", need, got,
                        str(m.get("shortfall_text"))[:200])
        return _res(check, "fail", f"tallest_short:{top}", need, got)
    return _res(check, "fail", "tallest_short:none", need, got)


def _surfaced(check: Mapping[str, Any], part: Mapping[str, Any], m: Mapping[str, Any]
              ) -> dict[str, Any]:
    kind = check["params"]["kind"]
    intent = part.get("intent") or {}
    conflicts = intent.get("conflicts") or []
    notes = " ".join(str(n) for n in (intent.get("signals") or {}).get("notes") or [])
    text = " ".join(c.get("message", "") for c in conflicts).lower() + " " + notes.lower()
    if kind in ("fsi_vs_storeys", "fsi_vs_height", "green_vs_density", "place_vs_height"):
        caps = m.get("plots_at_cap") or {}
        if m.get("shortfall_text") and caps.get("brief_height"):
            return _res(check, "pass", "", "surfaced", "fsi shortfall names the brief height")
        if any(w in text for w in ("storey", "floor", "height", "fsi", "density")):
            return _res(check, "pass", "", "surfaced", "conflict")
        return _res(check, "fail", "not_surfaced", "surfaced", None)
    if any(w in text for w in ("car", "vehicle", "access")):
        return _res(check, "pass", "", "surfaced", "conflict")
    return _res(check, "fail", "not_surfaced", "surfaced", None)


# ------------------------------------------------------------------------------ oracle


def _band(lo: float, hi: float, metric: str) -> tuple[float, float]:
    if metric in SHARE_METRICS:
        return max(0.0, lo - ORACLE_TOL_SHARE), min(1.0, hi + ORACLE_TOL_SHARE)
    return lo * (1 - ORACLE_TOL), hi * (1 + ORACLE_TOL)


#: oracle metric -> intent fact used to tell a builder/data miss from a kernel miss
INTENT_OF: dict[str, str] = {
    "fsi": "fsi_target",
    "height_max_m": "height_max_m",
    "block_area_m2": "block_size_m2",
    "open_share": "open_space_ratio",
    "pedestrian_share": "pedestrian_only_share",
}


def evaluate_oracle(family: Mapping[str, Any], answer: Mapping[str, Any] | None,
                    run: Mapping[str, Any], view_name: str = "top") -> dict[str, Any]:
    metric = family["metric"]
    check = {**family, "op": metric}
    if answer is None:
        return _res(check, "na", "no_oracle")
    part = run.get("original") or {}
    m = part.get(view_name)
    if not m:
        return _res(check, "fail", "no_result")
    intent = part.get("intent") or {}
    res = _oracle_one(check, metric, answer.get(metric), m, intent)
    res["covered"] = bool(family.get("covered"))
    return res


def _oracle_one(check: Mapping[str, Any], metric: str, exp: Any, m: Mapping[str, Any],
                intent: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(exp, Mapping):
        return _res(check, "na", "no_expectation")
    if metric in ORACLE_NUMERIC:
        lo, hi = float(exp["lo"]), float(exp["hi"])
        blo, bhi = _band(lo, hi, metric)
        got = m.get(metric)
        if got is None:
            return _res(check, "fail", "no_result")
        got = float(got)
        if blo <= got <= bhi:
            return _res(check, "pass", "", [lo, hi], got)
        side = "high" if got > bhi else "low"
        it = intent.get(INTENT_OF.get(metric, ""))
        stage = "kernel"
        if it is not None and not (blo <= float(it) <= bhi):
            stage = "intent"
        return _res(check, "fail", f"{stage}_{side}", [lo, hi], got, f"intent {it}")
    if metric == "typology":
        allowed = {exp.get("primary"), *(exp.get("acceptable") or [])} - {None}
        got = m.get("typology_dominant")
        ok = got in allowed
        return _res(check, "pass" if ok else "fail", "" if ok else f"typology:{got}",
                    sorted(allowed), got, f"block typology {m.get('typology')}")
    if metric == "street_pattern":
        want = exp.get("value")
        got = m.get("street_pattern")
        ok = got == want
        org = intent.get("organicness")
        stage = "kernel"
        if org is not None and (
            (want == "grid" and org > 0.4) or (want == "organic" and org < 0.5)
        ):
            stage = "intent"
        return _res(check, "pass" if ok else "fail", "" if ok else f"{stage}_{got}_not_{want}",
                    want, got, f"organicness {org}")
    if metric == "car_access":
        want = exp.get("value")
        got = intent.get("car_access")
        ok = got == want
        return _res(check, "pass" if ok else "fail", "" if ok else f"{got}_not_{want}", want, got)
    return _res(check, "na", f"unknown_metric:{metric}")


def evaluate_edit_oracle(answer: Mapping[str, Any] | None, run: Mapping[str, Any],
                         view_name: str = "top") -> list[dict[str, Any]]:
    """One check per effect Claude expects from the edit (direction and size of change)."""
    if answer is None:
        return [_res({"id": "oracle.edit", "kind": "oracle", "subject": "edit", "op": "edit"},
                     "na", "no_oracle")]
    edit_exp = answer.get("edit") or {}
    out: list[dict[str, Any]] = []
    orig = (run.get("original") or {}).get(view_name) or {}
    part = run.get("edit") or {}
    after = part.get(view_name) if part.get("status") in ("applied", "options_chosen") else None
    for eff in edit_exp.get("effects") or []:
        metric = eff.get("metric")
        check = {"id": f"oracle.edit.{metric}", "kind": "oracle", "subject": "edit", "op": metric}
        if metric not in EDIT_METRICS:
            continue
        if after is None:  # blocked (see ``edit.applied``)
            out.append(_res(check, "na", "edit_not_applied", eff.get("direction"),
                            part.get("status")))
            continue
        a, b = orig.get(metric), after.get(metric)
        if a is None or b is None:
            out.append(_res(check, "fail", "no_result"))
            continue
        a, b = float(a), float(b)
        direction = eff.get("direction")
        if a == 0 or (metric in SHARE_METRICS and a < 0.02):
            delta = b - a
            dead = 0.005 if metric in SHARE_METRICS else 0.5
            got_dir = "same" if abs(delta) <= dead else ("up" if delta > 0 else "down")
            ratio = None
        else:
            ratio = b / a
            got_dir = "same" if abs(ratio - 1) <= SAME_BAND else ("up" if ratio > 1 else "down")
        got = {"before": a, "after": b, "direction": got_dir,
               "ratio": round(ratio, 3) if ratio is not None else None}
        if got_dir != direction:
            out.append(_res(check, "fail", f"direction:{got_dir}_not_{direction}",
                            {"direction": direction, "ratio": [eff.get("ratio_lo"),
                                                               eff.get("ratio_hi")]}, got))
            continue
        lo, hi = eff.get("ratio_lo"), eff.get("ratio_hi")
        numeric = isinstance(lo, int | float) and isinstance(hi, int | float)
        if (ratio is not None and numeric
                and not float(lo) * (1 - ORACLE_TOL) <= ratio <= float(hi) * (1 + ORACLE_TOL)):
            size = "too_big" if ratio > float(hi) * (1 + ORACLE_TOL) else "too_small"
            if direction == "down":
                size = "too_big" if ratio < float(lo) * (1 - ORACLE_TOL) else "too_small"
            out.append(_res(check, "fail", f"magnitude:{size}",
                            {"direction": direction, "ratio": [lo, hi]}, got))
            continue
        out.append(_res(check, "pass", "", {"direction": direction, "ratio": [lo, hi]}, got))
    for key in ("typology_after", "street_pattern_after"):
        exp = edit_exp.get(key)
        if not isinstance(exp, Mapping):
            continue
        metric = "typology" if key == "typology_after" else "street_pattern"
        check = {"id": f"oracle.edit.{key}", "kind": "oracle", "subject": "edit", "op": metric}
        if after is None:
            out.append(_res(check, "na", "edit_not_applied", None, part.get("status")))
            continue
        out.append(_oracle_one(check, metric, exp, after, part.get("intent") or {}))
    return out


__all__ = [
    "CHECKS_VERSION",
    "DIRECTION_EDITS",
    "ENGINE_CAPS",
    "SAFETY_CAPS",
    "USER_CAPS",
    "edit_hard_checks",
    "evaluate_edit_oracle",
    "evaluate_hard",
    "evaluate_oracle",
    "fsi_explained",
    "hard_checks",
    "oracle_families",
]
