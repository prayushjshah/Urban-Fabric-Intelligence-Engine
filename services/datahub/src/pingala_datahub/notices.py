"""Designer notices and the designer-facing local data status (T047, T048; FR-020..FR-025).

Designers never see the validation machinery. They get:

- ``GET /projects/{id}/data-status``: ``{project_id, status, layers[], notices[], collection?}``;
- one-time ``DataNotice`` rows when data under their site changes: ``verified`` /
  ``verified_with_changes`` (after a merge, listing only site-relevant changes: road width along the
  site, zone, code pack or area type, and the permissible FSI worked out with
  ``pingala_codepacks.evaluate`` before and after when the project's code inputs are known),
  ``returned_to_review`` (a validator flagged a problem) and ``rolled_back``;
- ``POST /sites/{id}/refresh-local-data``: the site's code limits re-worked on the current data,
  listing what became stricter, before anything regenerates.

Which projects use which cells is recorded by the site service (``POST /usage``) in ``hub_state``
rows ``usage:<org>:<project>`` (site id, WGS84 bbox, cells, code pack and code inputs). Existing
designs are never changed: they keep the data versions they were made with (RFC-0002).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from pingala_common.errors import PingalaError
from shapely.geometry import box, shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from pingala_datahub.actor import Actor
from pingala_datahub.cells import cells_for_bbox
from pingala_datahub.library import STATUS_LABELS, coverage
from pingala_datahub.models import (
    Area,
    AreaVersion,
    CollectionRequest,
    DataNotice,
    HubState,
    Item,
    LibraryVersion,
    ValidationAction,
    iso,
    utcnow,
)
from pingala_datahub.plan import CORE_LAYERS, LAYER_NAMES

USAGE_PREFIX = "usage:"
#: Streets within this distance (metres) of the site edge count as "along the site".
ROAD_NEAR_M = 25.0
METRES_PER_DEG = 111_320.0
SUMMARIES = {
    "verified": "Local data for your site has been checked by a professional. Nothing changed.",
    "verified_with_changes": (
        "Local data for your site has been checked by a professional, with changes."
    ),
    "returned_to_review": (
        "A professional found a problem in the local data for your site. It stays provisional "
        "while it is fixed."
    ),
}
STATUS_LAYERS = (*CORE_LAYERS, "heights")
CODE_LABELS = {
    "dcpr": "DCPR 2034",
    "udcpr": "UDCPR 2020",
    "gdcr": "GDCR 2017",
    "generic": "No local code applied",
}


def _hidden() -> PingalaError:
    return PingalaError(
        "NOT_FOUND", "We couldn't find what you were looking for. Check the link and try again."
    )


# ---------------------------------------------------------------------------------------------
# Usage (which project's site uses which cells)


def usage_key(org_id: str, project_id: str) -> str:
    return f"{USAGE_PREFIX}{org_id}:{project_id}"


def register_usage(
    session: Session,
    *,
    org_id: str,
    project_id: str,
    bbox: Sequence[float],
    site_id: str | None = None,
    code_pack: str | None = None,
    inputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cells = [c.key for c in cells_for_bbox(*bbox)]
    key = usage_key(org_id, project_id)
    row = session.get(HubState, key)
    value: dict[str, Any] = dict(row.value) if row is not None else {}
    value.update(
        org_id=org_id,
        project_id=project_id,
        bbox=[float(v) for v in bbox],
        cells=cells,
        updated_at=utcnow().isoformat(),
    )
    if site_id:
        value["site_id"] = site_id
    if code_pack:
        value["code_pack"] = code_pack
    if inputs is not None:
        value["inputs"] = {k: v for k, v in inputs.items() if v is not None}
    if row is None:
        session.add(HubState(key=key, value=value, updated_at=utcnow()))
    else:
        row.value = value
        row.updated_at = utcnow()
    # Areas of the organisation covering the site now count the project as waiting (queue order).
    for area in session.execute(select(Area).where(Area.org_id == org_id)).scalars():
        if set(area.cells) & set(cells) and project_id not in (area.project_ids or []):
            area.project_ids = [*(area.project_ids or []), project_id]
    session.flush()
    return value


def all_usages(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(
        select(HubState).where(HubState.key.like(f"{USAGE_PREFIX}%")).order_by(HubState.key)
    ).scalars()
    return [dict(r.value) for r in rows]


def usages_for_cells(session: Session, cells: Iterable[str]) -> list[dict[str, Any]]:
    wanted = set(cells)
    return [u for u in all_usages(session) if wanted & set(u.get("cells", []))]


def usages_for_area(session: Session, area: Area) -> list[dict[str, Any]]:
    """Recorded site usages touching the area, plus projects that only requested collection."""
    found = {u["project_id"]: u for u in usages_for_cells(session, area.cells)}
    for project_id in area.project_ids or []:
        found.setdefault(
            project_id,
            {
                "project_id": project_id,
                "org_id": area.org_id,
                "bbox": (area.meta or {}).get("bbox"),
                "cells": list(area.cells),
            },
        )
    return [found[k] for k in sorted(found)]


# ---------------------------------------------------------------------------------------------
# Site-relevant changes


def _site_shape(usage: dict[str, Any]) -> Any:
    bbox = usage.get("bbox")
    return box(*bbox) if bbox else None


def _metres(geom_a: Any, geom_b: Any) -> float:
    """Approximate distance in metres between two WGS84 geometries (equirectangular)."""
    lat = geom_b.centroid.y
    scale = math.cos(math.radians(lat))
    deg = geom_a.distance(geom_b)
    return deg * METRES_PER_DEG * max(scale, 0.2)


def corrections_near_site(
    session: Session, area: Area, usage: dict[str, Any]
) -> list[dict[str, Any]]:
    """Validator corrections in the area that matter to this site (streets along it, zones on it,
    the code decision)."""
    site = _site_shape(usage)
    version_ids = list(
        session.execute(select(AreaVersion.id).where(AreaVersion.area_id == area.id)).scalars()
    )
    actions = session.execute(
        select(ValidationAction)
        .where(
            ValidationAction.area_version_id.in_(version_ids),
            ValidationAction.action == "correct",
        )
        .order_by(ValidationAction.at, ValidationAction.id)
    ).scalars()
    out: list[dict[str, Any]] = []
    for action in actions:
        if action.layer == "code":
            out.append(
                {"layer": "code", "before": action.before, "after": action.after, "name": None}
            )
            continue
        if action.layer not in ("streets", "land_use") or site is None:
            continue
        item = session.get(Item, (action.item_ids or [None])[0])
        if item is None or not item.geometry:
            continue
        geom = shape(item.geometry)
        if action.layer == "streets":
            width = float((action.after or {}).get("width_m") or 0)
            if _metres(geom, site) > ROAD_NEAR_M + width / 2:
                continue
        elif not geom.intersects(site):
            continue
        out.append(
            {
                "layer": action.layer,
                "before": action.before or {},
                "after": action.after or {},
                "name": (item.attributes or {}).get("name"),
                "raw": item.attributes or {},
            }
        )
    return out


def _fsi(pack: str | None, inputs: dict[str, Any]) -> float | None:
    if not pack or pack == "generic":
        return None
    try:
        from pingala_codepacks import evaluate

        result = evaluate(pack, inputs, kinds=("fsi_max",))
    except Exception:  # no pack for this jurisdiction, or inputs the pack can't read
        return None
    values = [float(h["value"]) for h in result.hard_constraints if h["kind"] == "fsi_max"]
    return min(values) if values else None


def site_changes(
    session: Session, area: Area, usage: dict[str, Any], code: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """``[{what, old, new, affects?}]`` for this site only (FR-025)."""
    changes: list[dict[str, Any]] = []
    inputs = dict(usage.get("inputs") or {})
    pack = usage.get("code_pack")
    after_inputs = dict(inputs)
    widest_before: float | None = None
    widest_after: float | None = None
    road_changes: list[dict[str, Any]] = []
    for c in corrections_near_site(session, area, usage):
        if c["layer"] == "streets" and "width_m" in c["after"]:
            old = c["before"].get("width_m")
            new = c["after"]["width_m"]
            if old is None or float(old) == float(new):
                continue
            widest_before = max(widest_before or 0.0, float(old))
            widest_after = max(widest_after or 0.0, float(new))
            name = f" ({c['name']})" if c.get("name") else ""
            road_changes.append(
                {
                    "what": f"Road width along the site{name}",
                    "old": f"{old:g} m",
                    "new": f"{float(new):g} m",
                }
            )
        elif c["layer"] == "land_use":
            old = c["before"].get("zone") or c["before"].get("kind") or c["raw"].get("kind")
            new = c["after"].get("zone") or c["after"].get("kind")
            if old != new:
                changes.append(
                    {
                        "what": "Land use on the site",
                        "old": str(old),
                        "new": str(new),
                        "affects": "Zone used for code checks",
                    }
                )
    if widest_after is not None and widest_before is not None:
        current = inputs.get("road_width_m")
        if current is None:
            inputs["road_width_m"] = widest_before
            after_inputs["road_width_m"] = widest_after
        elif abs(float(current) - widest_before) < 0.01 or widest_after > float(current):
            # the corrected road was the one the site used, or it is now the widest
            after_inputs["road_width_m"] = widest_after
    decided = code or {}
    if decided.get("code_pack") and pack and decided["code_pack"] != pack:
        changes.append(
            {
                "what": "Building code",
                "old": CODE_LABELS.get(pack, pack),
                "new": CODE_LABELS.get(decided["code_pack"], decided["code_pack"]),
                "affects": "Which rules apply to your site",
            }
        )
    if (
        decided.get("area_type")
        and inputs.get("area_type")
        and decided["area_type"] != inputs["area_type"]
    ):
        changes.append(
            {
                "what": "Area type",
                "old": str(inputs["area_type"]).replace("_", " "),
                "new": str(decided["area_type"]).replace("_", " "),
                "affects": "Setbacks and permissible FSI",
            }
        )
        after_inputs["area_type"] = decided["area_type"]
    fsi_before = _fsi(pack, inputs)
    fsi_after = _fsi(pack, after_inputs)
    affects = None
    if fsi_before is not None and fsi_after is not None and fsi_before != fsi_after:
        verb = "rises" if fsi_after > fsi_before else "falls"
        affects = f"Permissible FSI {verb} from {fsi_before:g} to {fsi_after:g}"
    for change in road_changes:
        change["affects"] = affects or "Road width used for code checks"
    changes = road_changes + changes
    if affects and not road_changes:
        changes.append(
            {
                "what": "Permissible FSI",
                "old": f"{fsi_before:g}",
                "new": f"{fsi_after:g}",
                "affects": affects,
            }
        )
    return changes[:8]


# ---------------------------------------------------------------------------------------------
# Notice writers (called by review hooks and rollback)


def _add_notice(
    session: Session,
    *,
    project_id: str,
    kind: str,
    summary: str,
    changes: list[dict[str, Any]],
    event_key: str,
    site_id: str | None,
    area_id: str | None,
) -> DataNotice | None:
    exists = session.execute(
        select(DataNotice.id).where(
            DataNotice.project_id == project_id, DataNotice.event_key == event_key
        )
    ).first()
    if exists is not None:
        return None
    notice = DataNotice(
        project_id=project_id,
        kind=kind,
        summary=summary,
        changes=changes,
        event_key=event_key[:120],
        site_id=site_id,
        area_id=area_id,
        created_at=utcnow(),
    )
    session.add(notice)
    session.flush([notice])
    return notice


def on_merge(
    session: Session, area: Area, version: AreaVersion, merged: list[dict[str, Any]]
) -> list[DataNotice]:
    from pingala_datahub.review import area_actions, code_decision

    code = code_decision(area, area_actions(session, area))
    out = []
    for usage in usages_for_area(session, area):
        changes = site_changes(session, area, usage, code)
        kind = "verified_with_changes" if changes else "verified"
        notice = _add_notice(
            session,
            project_id=usage["project_id"],
            kind=kind,
            summary=SUMMARIES[kind],
            changes=changes,
            event_key=f"merge:{version.id}",
            site_id=usage.get("site_id"),
            area_id=area.id,
        )
        if notice is not None:
            out.append(notice)
    return out


def on_returned(session: Session, area: Area, version: AreaVersion) -> list[DataNotice]:
    out = []
    for usage in usages_for_area(session, area):
        notice = _add_notice(
            session,
            project_id=usage["project_id"],
            kind="returned_to_review",
            summary=SUMMARIES["returned_to_review"],
            changes=[],
            event_key=f"returned:{version.id}",
            site_id=usage.get("site_id"),
            area_id=area.id,
        )
        if notice is not None:
            out.append(notice)
    return out


def on_rollback(session: Session, result: dict[str, Any]) -> list[DataNotice]:
    cell_key = result["cell_key"]
    target = result.get("current_version_id")
    number = None
    if target:
        lib = session.get(LibraryVersion, target)
        number = lib.number if lib else None
    summary = (
        f"Local data for your site returned to an earlier checked version (version {number})."
        if number
        else "Local data for your site returned to provisional data while it is checked again."
    )
    out = []
    projects: dict[str, dict[str, Any]] = {
        u["project_id"]: u for u in usages_for_cells(session, [cell_key])
    }
    for area in session.execute(select(Area)).scalars():
        if cell_key in area.cells:
            for project_id in area.project_ids or []:
                projects.setdefault(project_id, {"project_id": project_id})
    for project_id in sorted(projects):
        notice = _add_notice(
            session,
            project_id=project_id,
            kind="rolled_back",
            summary=summary,
            changes=[],
            event_key=f"rollback:{result['audit_id']}",
            site_id=projects[project_id].get("site_id"),
            area_id=None,
        )
        if notice is not None:
            out.append(notice)
    return out


# ---------------------------------------------------------------------------------------------
# Designer-facing routes


def notice_view(notice: DataNotice) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": notice.id,
        "kind": notice.kind,
        "summary": notice.summary,
        "changes": list(notice.changes or []),
        "created_at": iso(notice.created_at),
        "seen_at": iso(notice.seen_at),
    }
    if notice.site_id:
        out["site_id"] = notice.site_id
    return out


def _project_cells(session: Session, actor: Actor, project_id: str) -> list[str]:
    usage = session.get(HubState, usage_key(actor.org_id, project_id))
    if usage is not None:
        return list(usage.value.get("cells") or [])
    cells: set[str] = set()
    for area in session.execute(select(Area).where(Area.org_id == actor.org_id)).scalars():
        if project_id in (area.project_ids or []):
            cells.update(area.cells)
    return sorted(cells)


def data_status(session: Session, actor: Actor, project_id: str) -> dict[str, Any]:
    cells = _project_cells(session, actor, project_id)
    notices = (
        [
            notice_view(n)
            for n in session.execute(
                select(DataNotice)
                .where(DataNotice.project_id == project_id, DataNotice.seen_at.is_(None))
                .order_by(DataNotice.created_at.desc(), DataNotice.id.desc())
            ).scalars()
        ]
        if cells
        else []
    )
    base: dict[str, Any] = {"project_id": project_id, "notices": notices, "collection": None}
    if not cells:
        return {**base, "status": "none", "layers": []}
    cov = coverage(session, cells)
    status = cov["designer_status"]
    layer_status = {"returned_to_review": "provisional", "none": "missing"}.get(status, status)
    available = [set(c["layers_available"]) for c in cov["cells"]]
    layers = []
    for layer in STATUS_LAYERS:
        present = bool(available) and all(layer in a for a in available)
        if present:
            state = layer_status
        elif status == "collecting":
            state = "collecting"
        else:
            state = "missing"
        layers.append({"layer": layer, "label": LAYER_NAMES.get(layer, layer), "status": state})
    request = (
        session.execute(
            select(CollectionRequest)
            .where(
                CollectionRequest.project_id == project_id,
                CollectionRequest.status.in_(("queued", "running")),
            )
            .order_by(CollectionRequest.requested_at.desc())
        )
        .scalars()
        .first()
    )
    if request is not None:
        stages = list(request.stages or [])
        done = sum(1 for e in stages if e["status"] in ("done", "skipped", "failed"))
        running = next((e for e in stages if e["status"] == "running"), None)
        base["collection"] = {
            "id": request.id,
            "progress": round(done / len(stages), 3) if stages else 0.0,
            "label": f"{running['label']}…" if running else STATUS_LABELS["collecting"],
        }
    return {**base, "status": status, "layers": layers}


def mark_seen(session: Session, actor: Actor, project_id: str, notice_id: str) -> dict[str, Any]:
    notice = session.get(DataNotice, notice_id)
    if notice is None or notice.project_id != project_id:
        raise _hidden()
    if notice.seen_at is None:
        notice.seen_at = utcnow()
    return {"id": notice.id, "seen_at": iso(notice.seen_at)}


def _usage_for_site(session: Session, actor: Actor, site_id: str) -> dict[str, Any]:
    for usage in all_usages(session):
        if usage.get("site_id") == site_id and (
            actor.is_service or usage.get("org_id") == actor.org_id
        ):
            return usage
    raise _hidden()


def _widest_road_near(session: Session, usage: dict[str, Any], storage_root: Path) -> float | None:
    from pingala_datahub.library import resolve_cell

    site = _site_shape(usage)
    if site is None:
        return None
    widest: float | None = None
    for key in usage.get("cells", []):
        try:
            resolved = resolve_cell(session, key, ["streets"], storage_root=storage_root)
        except PingalaError:
            continue
        for feature in resolved["layers"].get("streets", {}).get("features", []):
            props = feature.get("properties") or {}
            width = props.get("width_m")
            if not width or not feature.get("geometry") or props.get("analysis") is False:
                continue
            if _metres(shape(feature["geometry"]), site) <= ROAD_NEAR_M + float(width) / 2:
                widest = max(widest or 0.0, float(width))
    return widest


def refresh_site(
    session: Session, actor: Actor, site_id: str, *, storage_root: Path
) -> dict[str, Any]:
    """Re-work the site's code limits on the current data; list what became stricter.
    ``storage_root`` resolves the library snapshots' ``store://`` URIs."""
    usage = _usage_for_site(session, actor, site_id)
    cells = list(usage.get("cells") or [])
    status = coverage(session, cells)["designer_status"] if cells else "none"
    inputs = dict(usage.get("inputs") or {})
    pack = usage.get("code_pack")
    conflicts: list[dict[str, str]] = []
    road = _widest_road_near(session, usage, storage_root)
    after = dict(inputs)
    if (
        road is not None
        and inputs.get("road_width_m") is not None
        and float(inputs["road_width_m"]) != road
    ):
        after["road_width_m"] = road
    fsi_before, fsi_after = _fsi(pack, inputs), _fsi(pack, after)
    notes = []
    if road is not None and after.get("road_width_m") != inputs.get("road_width_m"):
        notes.append(f"The widest road along the site is now {road:g} m.")
    if fsi_before is not None and fsi_after is not None and fsi_after != fsi_before:
        notes.append(f"The permissible FSI is now {fsi_after:g} (was {fsi_before:g}).")
        if fsi_after < fsi_before:
            conflicts.append(
                {
                    "message": (
                        f"The permissible FSI fell from {fsi_before:g} to {fsi_after:g}; designs "
                        f"above FSI {fsi_after:g} will no longer meet the code."
                    )
                }
            )
    label = "verified" if status == "verified" else "current"
    summary = (
        f"Rules re-checked on {label} local data. "
        + " ".join(notes)
        + (" Nothing regenerates until you choose to.")
    )
    return {
        "site_id": site_id,
        "summary": " ".join(summary.split()),
        "conflicts": conflicts,
        "status": status,
        "inputs": after,
    }
