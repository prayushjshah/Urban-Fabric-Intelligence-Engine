"""Professional review of collected areas (T031, T032, T041; research D6; FR-030..FR-046).

Rules (the web stand-in ``apps/web/src/api/validation/backend.ts`` applies the same ones):

- Only validators of the area's organisation see anything; everyone else gets a 404-style Problem.
- The review queue lists open area versions, most urgent first: projects waiting, then age.
- One lease holder per layer (15 minutes, renewed by every claim or action); actions need the lease.
- Items are grouped by source feature across the area's cells (a street crossing two cells is one
  item) and listed flagged first (high, warn, info, then unflagged).
- ``accept`` / ``correct`` / ``reject`` are overlays (``ValidationAction``) with before and after
  values and an optional reason; they resolve the item's quality flags. Corrections become
  training examples (:mod:`.training`).
- A layer can be marked reviewed once no ``warn``/``high`` flag waits for a decision (``info``
  flags such as "estimated" don't block). A first review needs all four layers reviewed.
- A validator's review counts once. Merge happens when distinct approvals reach the version's
  ``required_reviews`` (2..5). At most 5 reviewers per area version; a sixth is told the panel is
  full. Any flag returns the area to review: the version becomes ``returned`` and a new round
  (``number + 1``) opens, keeping every decision made on items.
- Every action is audited with before/after values (:mod:`.audit`).
"""

from __future__ import annotations

import base64
import json
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pingala_common.errors import PingalaError
from shapely.geometry import box, mapping
from shapely.ops import unary_union
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pingala_datahub import audit, library, training
from pingala_datahub.actor import Actor
from pingala_datahub.cells import Cell as GridCell
from pingala_datahub.collect import latest_dataset
from pingala_datahub.models import (
    MAX_REVIEWERS,
    REVIEW_LAYERS,
    Area,
    AreaVersion,
    Cell,
    Item,
    QualityFlag,
    Review,
    SourceDataset,
    ValidationAction,
    utcnow,
)
from pingala_datahub.official_evidence import official_evidence
from pingala_datahub.quality.streets import PLAIN_CLASS, WIDTH_BANDS_M
from pingala_datahub.registry import org_settings
from pingala_datahub.stages._official_common import OFFICIAL_SOURCES

LEASE_MINUTES = 15
STOREY_M = 3.2
DEFAULT_PAGE = 500
MAX_PAGE = 2000
LAYER_LABELS = {
    "streets": "Streets",
    "buildings": "Buildings",
    "land_use": "Land use & plan",
    "code": "Code & area type",
}
#: Data layers read for each reviewable layer.
DATA_LAYER = {"streets": "streets", "buildings": "buildings", "land_use": "land_use"}
BLOCKING = ("warn", "high")
SEVERITY_RANK = {"high": 0, "warn": 1, "info": 2}
SOURCE_NAMES = {
    "osm_overpass": "OpenStreetMap",
    "overture_buildings": "Overture Maps buildings",
    "ms_footprints": "Microsoft footprints",
    "google_open_buildings": "Google Open Buildings",
    "ghsl": "GHSL built height",
    "ghsl_built_h": "GHSL built height",
    "dp_maps": "Development plan",
    **OFFICIAL_SOURCES,
}
LAND_USE_OPTIONS = (
    "residential",
    "commercial",
    "retail",
    "mixed",
    "industrial",
    "institutional",
    "education",
    "religious",
    "recreation_ground",
    "park",
    "garden reservation",
    "cemetery",
    "farmland",
    "railway",
    "military",
    "construction",
    "brownfield",
    "greenfield",
    "grass",
    "forest",
)
CODE_PACKS = {
    "dcpr": "DCPR 2034",
    "udcpr": "UDCPR 2020",
    "gdcr": "GDCR 2017",
    "generic": "No local code applied",
}
AREA_TYPES = {
    "dcpr": {"island_city": "Island City", "suburbs": "Suburbs"},
    "other": {"congested": "Congested area", "non_congested": "Non-congested area"},
}
HIDDEN_MESSAGE = "We couldn't find what you were looking for. Check the link and try again."


def hidden(detail: str = "") -> PingalaError:
    return PingalaError("NOT_FOUND", HIDDEN_MESSAGE, detail=detail or None)


def conflict(message: str, detail: str | None = None) -> PingalaError:
    return PingalaError("CONFLICT", message, detail=detail)


def invalid(message: str) -> PingalaError:
    return PingalaError("VALIDATION_FAILED", message)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    from datetime import UTC

    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


# ---------------------------------------------------------------------------------------------
# Loading, people and roles


def require_validator(actor: Actor) -> None:
    if not actor.has("validator"):
        raise hidden(f"capability validator required (actor {actor.id})")


def load_version(session: Session, actor: Actor, area_version_id: str) -> tuple[AreaVersion, Area]:
    require_validator(actor)
    version = session.get(AreaVersion, area_version_id)
    area = session.get(Area, version.area_id) if version is not None else None
    if version is None or area is None or area.org_id != actor.org_id:
        raise hidden("area version not found for this organisation")
    return version, area


def remember_person(area: Area, actor: Actor) -> dict[str, str]:
    person = {"id": actor.id, "name": actor.name or actor.id}
    meta = dict(area.meta or {})
    people = dict(meta.get("people") or {})
    if people.get(actor.id) != person["name"]:
        people[actor.id] = person["name"]
        meta["people"] = people
        area.meta = meta
    return person


def person(area: Area, user_id: str | None) -> dict[str, str] | None:
    if not user_id:
        return None
    if user_id.startswith(("system:", "service:")):
        return {"id": user_id, "name": "Data Hub"}
    return {"id": user_id, "name": str((area.meta or {}).get("people", {}).get(user_id, user_id))}


def reviews_of(session: Session, version_id: str) -> list[Review]:
    return list(
        session.execute(
            select(Review).where(Review.area_version_id == version_id).order_by(Review.ordinal)
        ).scalars()
    )


def approvals(reviews: Sequence[Review]) -> int:
    """Distinct approving reviewers (a reviewer never counts twice)."""
    return len({r.reviewer_id for r in reviews if r.outcome == "approved"})


def role_of(version: AreaVersion, reviews: Sequence[Review], user_id: str) -> str:
    if version.status == "merged":
        return "merged"
    mine = next((r for r in reviews if r.reviewer_id == user_id), None)
    if mine is not None and mine.completed_at is not None:
        return "already_reviewed"
    if mine is None and len(reviews) >= MAX_REVIEWERS:
        return "panel_full"
    others = any(r.reviewer_id != user_id and r.outcome == "approved" for r in reviews)
    return "later_review" if others else "first_review"


def require_open_for(version: AreaVersion, reviews: Sequence[Review], user_id: str) -> str:
    role = role_of(version, reviews, user_id)
    if role == "merged" or version.status not in ("open", "awaiting_reviews"):
        raise conflict("This area is already verified or closed. Nothing more to review.")
    if role == "already_reviewed":
        raise conflict(
            "You've already reviewed this area. The next review must come from a different "
            "validator."
        )
    if role == "panel_full":
        raise conflict(
            f"The review panel for this area is full: {MAX_REVIEWERS} validators are already "
            "reviewing it."
        )
    return role


def web_status(session: Session, version: AreaVersion, reviews: Sequence[Review]) -> str:
    if version.status == "merged":
        return "merged"
    if version.status == "returned":
        return "returned"
    if version.status == "awaiting_reviews" or approvals(reviews) > 0:
        return "awaiting_reviews"
    if version.number > 1 and not reviews:
        previous = session.execute(
            select(AreaVersion.status).where(
                AreaVersion.area_id == version.area_id, AreaVersion.number == version.number - 1
            )
        ).scalar_one_or_none()
        if previous == "returned":
            return "returned"
    return "awaiting_first_review"


# ---------------------------------------------------------------------------------------------
# Layer state and leases (AreaVersion.layers JSON)


def layer_entries(version: AreaVersion) -> dict[str, dict[str, Any]]:
    entries = {e["layer"]: dict(e) for e in (version.layers or [])}
    for layer in REVIEW_LAYERS:
        entries.setdefault(
            layer,
            {
                "layer": layer,
                "review_state": "not_started",
                "lease_holder": None,
                "lease_expires_at": None,
            },
        )
    for entry in entries.values():
        entry.setdefault("progress", {})
    return entries


def save_layers(version: AreaVersion, entries: dict[str, dict[str, Any]]) -> None:
    version.layers = [entries[layer] for layer in REVIEW_LAYERS]


def active_lease(entry: dict[str, Any], now: datetime | None = None) -> dict[str, Any] | None:
    holder = entry.get("lease_holder")
    expires = entry.get("lease_expires_at")
    if not holder or not expires:
        return None
    if datetime.fromisoformat(expires) <= (now or utcnow()):
        return None
    return {"holder": holder, "expires_at": expires}


def _lease_view(area: Area, entry: dict[str, Any]) -> dict[str, Any]:
    lease = active_lease(entry)
    return {
        "holder": person(area, lease["holder"]) if lease else None,
        "expires_at": lease["expires_at"] if lease else None,
    }


def require_lease(area: Area, entry: dict[str, Any], actor: Actor) -> None:
    lease = active_lease(entry)
    label = LAYER_LABELS[entry["layer"]]
    if lease is None:
        raise conflict(f"Open {label} before changing it.")
    if lease["holder"] != actor.id:
        who = person(area, lease["holder"]) or {"name": "Another validator"}
        raise conflict(
            f"{who['name']} is reviewing {label} right now. You can look, but not change it yet."
        )


def _renew(entry: dict[str, Any], actor: Actor) -> None:
    entry["lease_holder"] = actor.id
    entry["lease_expires_at"] = (utcnow() + timedelta(minutes=LEASE_MINUTES)).isoformat()


def check_layer(layer: str) -> str:
    if layer not in REVIEW_LAYERS:
        raise invalid("Choose a layer: streets, buildings, land_use or code.")
    return layer


# ---------------------------------------------------------------------------------------------
# Items


@dataclass
class ItemGroup:
    """One reviewable item: every stored copy of a source feature across the area's cells."""

    ref: str
    items: list[Item] = field(default_factory=list)
    source_id: str = ""
    licence: str = ""

    @property
    def id(self) -> str:
        return self.items[0].id

    @property
    def ids(self) -> list[str]:
        return [i.id for i in self.items]

    @property
    def rep(self) -> Item:
        return self.items[0]


def layer_groups(session: Session, area: Area, layer: str) -> OrderedDict[str, ItemGroup]:
    data_layer = DATA_LAYER[layer]
    groups: OrderedDict[str, ItemGroup] = OrderedDict()
    for cell_key in sorted(area.cells):
        sources = sorted(
            set(
                session.execute(
                    select(SourceDataset.source_id).where(
                        SourceDataset.cell_key == cell_key, SourceDataset.layer == data_layer
                    )
                ).scalars()
            )
        )
        for source_id in sources:
            ds = latest_dataset(session, cell_key, data_layer, source_id)
            if ds is None or ds.missing:
                continue
            rows = session.execute(
                select(Item).where(Item.source_dataset_id == ds.id).order_by(Item.external_ref)
            ).scalars()
            for item in rows:
                group = groups.get(item.external_ref)
                if group is None:
                    group = groups[item.external_ref] = ItemGroup(
                        item.external_ref, source_id=source_id, licence=ds.licence
                    )
                group.items.append(item)
    return groups


def area_actions(session: Session, area: Area) -> list[ValidationAction]:
    ids = library.area_version_ids(session, area.id)
    return list(
        session.execute(
            select(ValidationAction)
            .where(ValidationAction.area_version_id.in_(ids))
            .order_by(ValidationAction.at, ValidationAction.id)
        ).scalars()
    )


def latest_by_item(actions: Sequence[ValidationAction]) -> dict[str, ValidationAction]:
    out: dict[str, ValidationAction] = {}
    for action in actions:
        if action.action == "flag_problem":
            continue
        for item_id in action.item_ids or []:
            out[item_id] = action
    return out


def flags_by_item(session: Session, area: Area, layer: str) -> dict[str, list[QualityFlag]]:
    rows = session.execute(
        select(QualityFlag).where(
            QualityFlag.cell_key.in_(list(area.cells)),
            QualityFlag.layer == DATA_LAYER[layer],
            QualityFlag.item_id.is_not(None),
        )
    ).scalars()
    out: dict[str, list[QualityFlag]] = {}
    for flag in rows:
        out.setdefault(str(flag.item_id), []).append(flag)
    return out


def _floors(attrs: dict[str, Any]) -> int | None:
    if attrs.get("floors"):
        return int(attrs["floors"])
    if attrs.get("height_m"):
        return max(1, round(float(attrs["height_m"]) / STOREY_M))
    return None


def current_attributes(group: ItemGroup, last: ValidationAction | None) -> dict[str, Any]:
    attrs = dict(group.rep.attributes or {})
    if last is not None and last.action == "correct" and last.after:
        attrs.update(last.after)
    return attrs


def item_value(layer: str, attrs: dict[str, Any], corrected: bool) -> dict[str, Any]:
    if layer == "streets":
        return {
            "key": "width_m",
            "label": "Width",
            "value": float(attrs.get("width_m") or 0),
            "unit": "m",
            "estimated": bool(attrs.get("width_estimated")) and not corrected,
        }
    if layer == "buildings":
        return {
            "key": "floors",
            "label": "Height",
            "value": _floors(attrs) or 1,
            "unit": "floors",
            "estimated": bool(attrs.get("height_estimated")) and not corrected,
        }
    zone = str(attrs.get("zone") or attrs.get("kind") or "unknown")
    options = sorted({*LAND_USE_OPTIONS, zone})
    return {
        "key": "zone",
        "label": "Zone",
        "value": zone,
        "unit": None,
        "estimated": False,
        "options": options,
    }


def _plain_method(method: str | None) -> str | None:
    if not method:
        return None
    text = str(method)
    if text.startswith("estimate:class_default"):
        return "Assumed from the street type (no width mapped)."
    if "tile_median" in text:
        return "Assumed from the median floors of nearby tagged buildings."
    if "default_floors" in text:
        return "Assumed from a default number of floors (no height mapped)."
    if "lanes" in text:
        return "Worked out from the number of lanes plus footpaths."
    if "sidewalk" in text:
        return "Measured between the mapped footpaths."
    return text


def _label(layer: str, group: ItemGroup, attrs: dict[str, Any]) -> tuple[str, str]:
    ref_tail = group.ref.split("/")[-1].split(":")[-1][:18]
    if layer == "streets":
        cls = str(attrs.get("class", "road")).removesuffix("_link")
        plain = PLAIN_CLASS.get(cls, cls.replace("_", " "))
        name = attrs.get("name") or f"Unnamed {plain}"
        return str(name), plain[:1].upper() + plain[1:]
    if layer == "buildings":
        use = str(attrs.get("use") or "building").replace("_", " ")
        if use in ("yes", "building"):
            use = ""
        height = attrs.get("height_m")
        tall = f"About {round(float(height))} m tall" if height else "Height unknown"
        noun = f"{use[:1].upper() + use[1:]} building" if use else "Building"
        return f"{noun} {ref_tail}", tall
    kind = str(attrs.get("zone") or attrs.get("kind") or "land use").replace("_", " ")
    return f"{kind[:1].upper() + kind[1:]} ({ref_tail})", "Land use and plan reservation"


def _source_value(layer: str, attrs: dict[str, Any]) -> str:
    if layer == "streets":
        if attrs.get("width_estimated"):
            return f"No width mapped (assumed {_fmt(attrs.get('width_m'))} m)"
        return f"{_fmt(attrs.get('width_m'))} m"
    if layer == "buildings":
        if attrs.get("height_estimated"):
            return f"No height mapped (assumed {_fmt(attrs.get('height_m'))} m)"
        floors = _floors(attrs)
        return f"{floors} floors" if floors else f"{_fmt(attrs.get('height_m'))} m"
    return str(attrs.get("kind") or "unknown")


def _conflicting(flags: Sequence[QualityFlag]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for flag in flags:
        ev = flag.evidence or {}
        if ev.get("check") == "height_disagreement":
            for v in ev.get("values", []):
                name = SOURCE_NAMES.get(v.get("source"), v.get("source"))
                floors = (
                    f"{int(v['recorded_floors'])} floors"
                    if v.get("recorded_floors")
                    else f"about {round(float(v.get('floors') or 0))} floors"
                )
                how = "" if v.get("estimated", True) else " measured"
                out.append(
                    {
                        "source": str(name),
                        "value": f"{_fmt(v.get('height_m'))} m{how} ({floors})",
                    }
                )
        elif flag.kind == "conflict" and ev.get("other_ref"):
            share = ev.get("iou", ev.get("overlap_share"))
            value = f"{ev['other_ref']}" + (
                f" ({round(float(share) * 100)}% overlap)" if share is not None else ""
            )
            out.append({"source": "Other outline or land use", "value": value})
        elif flag.kind == "outlier" and ev.get("band_m"):
            low, high = ev["band_m"]
            out.append({"source": "Typical for this street type", "value": f"{low:g}-{high:g} m"})
        elif flag.kind == "outlier" and ev.get("limits_m"):
            low, high = ev["limits_m"]
            out.append({"source": "Plausible building heights", "value": f"{low:g}-{high:g} m"})
    return out


def _resolution(area: Area, last: ValidationAction | None, key: str) -> dict[str, Any] | None:
    if last is None:
        return None
    out: dict[str, Any] = {
        "action": last.action,
        "by": person(area, last.actor_id),
        "at": _iso(last.at),
    }
    if last.action == "correct" and last.after:
        if key == "floors":
            value = _floors(last.after)
        elif key == "zone":
            value = last.after.get("zone") or last.after.get("kind")
        else:
            value = last.after.get(key)
        if value is not None:
            out["value"] = value
    if last.reason:
        out["reason"] = last.reason
    return out


def group_view(
    area: Area,
    layer: str,
    group: ItemGroup,
    flags: Sequence[QualityFlag],
    last: ValidationAction | None,
    official: Sequence[dict[str, str]] = (),
) -> dict[str, Any]:
    corrected = last is not None and last.action == "correct"
    attrs = current_attributes(group, last)
    raw = dict(group.rep.attributes or {})
    value = item_value(layer, attrs, corrected)
    label, detail = _label(layer, group, attrs)
    seen: set[tuple[str, str]] = set()
    flag_views = []
    for flag in sorted(flags, key=lambda f: (SEVERITY_RANK.get(f.severity, 3), f.kind, f.id)):
        key = (flag.kind, flag.message)
        if key in seen:
            continue
        seen.add(key)
        flag_views.append({"kind": flag.kind, "severity": flag.severity, "message": flag.message})
    method_source = raw.get("width_source") if layer == "streets" else raw.get("height_source")
    evidence: dict[str, Any] = {
        "sources": [
            {
                "source": SOURCE_NAMES.get(group.source_id, group.source_id),
                "value": _source_value(layer, raw),
                "licence": group.licence,
            },
            # official open data matching this item (reference cities), shown as evidence
            *official,
        ],
        "photos": [],
    }
    if layer != "land_use" and value["estimated"] and _plain_method(method_source):
        evidence["method"] = _plain_method(method_source)
    conflicting = _conflicting(flags)
    if conflicting:
        evidence["conflicting_values"] = conflicting
    return {
        "id": group.id,
        "layer": layer,
        "external_ref": group.ref,
        "label": label,
        "detail": detail,
        "geometry": group.rep.geometry,
        "value": value,
        "flags": flag_views,
        "evidence": evidence,
        "resolution": _resolution(area, last, value["key"]),
    }


def _rank(view: dict[str, Any]) -> int:
    if not view["flags"]:
        return 3
    return min(SEVERITY_RANK.get(f["severity"], 3) for f in view["flags"])


# -- code & area type (reviewed as two area-level items) ---------------------------------------


def area_boundary(area: Area) -> Any:
    return unary_union([box(*GridCell.from_key(k).bbox) for k in area.cells]).envelope


def code_suggestion(area: Area) -> dict[str, Any]:
    """Jurisdiction suggestion from the site service's coarse outlines (never applied silently)."""
    centre = area_boundary(area).centroid
    out: dict[str, Any] = {
        "code_pack": "generic",
        "reason": "No local code pack covers this place yet.",
        "area_type": None,
        "uncertain": False,
    }
    try:
        from pingala_site import jurisdiction
        from shapely.geometry import Polygon

        suggestion = jurisdiction.suggest(centre.x, centre.y)
        out.update(
            code_pack=suggestion.code_pack,
            reason=suggestion.reason,
            area_type=suggestion.area_type,
            area_type_reason=suggestion.area_type_reason,
        )
        outlines = {
            "dcpr": jurisdiction.GREATER_MUMBAI,
            "gdcr": jurisdiction.GUJARAT,
            "udcpr": jurisdiction.MAHARASHTRA,
        }
        ring = outlines.get(suggestion.code_pack)
        near_edge = ring is not None and Polygon(ring).exterior.distance(centre) < 0.02
        near_island = suggestion.code_pack == "dcpr" and (
            abs(centre.y - jurisdiction.ISLAND_CITY_NORTH_LAT) < 0.01
            or abs(centre.x - jurisdiction.ISLAND_CITY_EAST_LON) < 0.01
        )
        out["uncertain"] = bool(near_edge or near_island)
    except Exception:  # the site service is optional here; the validator decides anyway
        pass
    return out


def code_item_ids(area: Area) -> dict[str, str]:
    return {"code_pack": f"code_pack:{area.id}", "area_type": f"area_type:{area.id}"}


def code_decision(area: Area, actions: Sequence[ValidationAction]) -> dict[str, Any]:
    """The reviewed code pack and area type (validator corrections over the suggestion)."""
    suggestion = code_suggestion(area)
    ids = code_item_ids(area)
    last = latest_by_item(actions)
    pack = suggestion["code_pack"]
    area_type = suggestion.get("area_type")
    pack_action = last.get(ids["code_pack"])
    if pack_action is not None and pack_action.action == "correct" and pack_action.after:
        pack = _key_for(CODE_PACKS, pack_action.after.get("code_pack"), pack)
    type_action = last.get(ids["area_type"])
    types = AREA_TYPES["dcpr" if pack == "dcpr" else "other"]
    if type_action is not None and type_action.action == "correct" and type_action.after:
        area_type = _key_for(types, type_action.after.get("area_type"), area_type)
    return {
        "code_pack": pack,
        "area_type": area_type,
        "suggested": {
            "code_pack": suggestion["code_pack"],
            "area_type": suggestion.get("area_type"),
        },
    }


def _key_for(options: dict[str, str], label: Any, default: Any) -> Any:
    for key, text in options.items():
        if label in (key, text):
            return key
    return default


def code_views(session: Session, area: Area, actions: Sequence[ValidationAction]) -> list[dict]:
    suggestion = code_suggestion(area)
    decision = code_decision(area, actions)
    ids = code_item_ids(area)
    last = latest_by_item(actions)
    boundary = mapping(area_boundary(area))
    boundary = {"type": "Polygon", "coordinates": [list(map(list, boundary["coordinates"][0]))]}
    pack = decision["code_pack"]
    types = AREA_TYPES["dcpr" if pack == "dcpr" else "other"]
    uncertain = (
        [
            {
                "kind": "uncertain_jurisdiction",
                "severity": "warn",
                "message": (
                    "The area is close to a jurisdiction or area-type boundary in our coarse "
                    "outlines; "
                    "confirm which rules apply."
                ),
            }
        ]
        if suggestion["uncertain"]
        else []
    )
    source = {
        "source": "Coarse jurisdiction outlines (site service)",
        "value": CODE_PACKS.get(suggestion["code_pack"], suggestion["code_pack"]),
        "licence": "Pingala internal reference outlines",
    }
    pack_last = last.get(ids["code_pack"])
    type_last = last.get(ids["area_type"])
    type_value = types.get(str(decision.get("area_type")), "Not set")
    return [
        {
            "id": ids["code_pack"],
            "layer": "code",
            "external_ref": f"code:{area.id}/pack",
            "label": "Building code",
            "detail": "Which rules apply to sites here",
            "geometry": boundary,
            "value": {
                "key": "code_pack",
                "label": "Code",
                "value": CODE_PACKS.get(pack, pack),
                "unit": None,
                "estimated": pack_last is None,
                "options": list(CODE_PACKS.values()),
            },
            "flags": uncertain,
            "evidence": {
                "sources": [source],
                "method": suggestion["reason"],
                "photos": [],
            },
            "resolution": _resolution(area, pack_last, "code_pack"),
        },
        {
            "id": ids["area_type"],
            "layer": "code",
            "external_ref": f"code:{area.id}/area-type",
            "label": "Area type",
            "detail": "Changes setbacks and permissible FSI",
            "geometry": boundary,
            "value": {
                "key": "area_type",
                "label": "Area type",
                "value": type_value,
                "unit": None,
                "estimated": type_last is None,
                "options": [*types.values(), "Not set"],
            },
            "flags": uncertain if pack == "dcpr" else [],
            "evidence": {
                "sources": [{**source, "value": type_value}],
                **(
                    {"method": suggestion["area_type_reason"]}
                    if suggestion.get("area_type_reason")
                    else {}
                ),
                "photos": [],
            },
            "resolution": _resolution(area, type_last, "area_type"),
        },
    ]


def layer_views(session: Session, area: Area, layer: str) -> list[dict[str, Any]]:
    """All items of a layer, flagged first (high, warn, info, then the rest), stable order."""
    actions = area_actions(session, area)
    if layer == "code":
        views = code_views(session, area, actions)
    else:
        last = latest_by_item(actions)
        flags = flags_by_item(session, area, layer)
        groups = layer_groups(session, area, layer)
        official = official_evidence(
            session, area.cells, layer, [(g.ref, g.rep.geometry) for g in groups.values()]
        )
        views = []
        for group in groups.values():
            group_flags = [f for i in group.ids for f in flags.get(i, [])]
            latest = max(
                (last[i] for i in group.ids if i in last),
                key=lambda a: (a.at, a.id),
                default=None,
            )
            views.append(
                group_view(
                    area, layer, group, group_flags, latest, official.get(group.ref, ())
                )
            )
    indexed = list(enumerate(views))
    indexed.sort(key=lambda iv: (_rank(iv[1]), iv[0]))
    return [v for _, v in indexed]


def _cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode()).decode().rstrip("=")


def _offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return max(
            0, int(json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))["o"])
        )
    except (ValueError, KeyError, TypeError):
        raise invalid("That page link has expired. Reload the layer.") from None


def items_page(
    session: Session,
    actor: Actor,
    area_version_id: str,
    layer: str,
    *,
    flagged_first: bool = True,
    cursor: str | None = None,
    limit: int = DEFAULT_PAGE,
) -> dict[str, Any]:
    check_layer(layer)
    _, area = load_version(session, actor, area_version_id)
    views = layer_views(session, area, layer)
    if not flagged_first:
        views.sort(key=lambda v: v["external_ref"])
    start = _offset(cursor)
    limit = max(1, min(limit, MAX_PAGE))
    page = views[start : start + limit]
    more = start + limit < len(views)
    return {"items": page, "next_cursor": _cursor(start + limit) if more else None}


def open_blocking(session: Session, area: Area, layer: str) -> int:
    """Items with a warn/high flag and no decision yet (they block 'Mark layer reviewed')."""
    return sum(
        1
        for v in layer_views(session, area, layer)
        if v["resolution"] is None and any(f["severity"] in BLOCKING for f in v["flags"])
    )


# ---------------------------------------------------------------------------------------------
# Queue and area detail


def _flag_counts(
    session: Session, area: Area, actions: Sequence[ValidationAction]
) -> dict[str, int]:
    """Items per layer with a warn/high flag still waiting for a decision (cheap SQL count)."""
    decided = set(latest_by_item(actions))
    counts: dict[str, int] = dict.fromkeys(REVIEW_LAYERS, 0)
    rows = session.execute(
        select(QualityFlag.layer, QualityFlag.item_id, Item.external_ref)
        .join(Item, Item.id == QualityFlag.item_id)
        .where(
            QualityFlag.cell_key.in_(list(area.cells)),
            QualityFlag.severity.in_(BLOCKING),
            QualityFlag.resolved_by_action_id.is_(None),
        )
    ).all()
    seen: set[tuple[str, str]] = set()
    for layer, item_id, ref in rows:
        if layer not in counts or item_id in decided or (layer, ref) in seen:
            continue
        seen.add((layer, ref))
        counts[layer] += 1
    if code_suggestion(area)["uncertain"]:
        ids = code_item_ids(area)
        counts["code"] = sum(1 for i in ids.values() if i not in decided)
    return counts


def projects_waiting(area: Area) -> int:
    return len(set(area.project_ids or []) | set((area.meta or {}).get("uses", {}) or {}))


def queue_row(session: Session, actor: Actor, version: AreaVersion, area: Area) -> dict[str, Any]:
    reviews = reviews_of(session, version.id)
    actions = area_actions(session, area)
    flags = _flag_counts(session, area, actions)
    role = role_of(version, reviews, actor.id)
    return {
        "area_version_id": version.id,
        "area_id": area.id,
        "name": area.name,
        "status": web_status(session, version, reviews),
        "flags_by_layer": flags,
        "flags_total": sum(flags.values()),
        "projects_waiting": projects_waiting(area),
        "reviews_done": approvals(reviews),
        "reviews_required": version.required_reviews,
        "reviewers": len(reviews),
        "max_reviewers": MAX_REVIEWERS,
        "mine": any(r.reviewer_id == actor.id for r in reviews),
        "can_review": role in ("first_review", "later_review"),
        "created_at": _iso(version.created_at),
    }


def review_queue(session: Session, actor: Actor) -> dict[str, Any]:
    require_validator(actor)
    rows = session.execute(
        select(AreaVersion, Area)
        .join(Area, Area.id == AreaVersion.area_id)
        .where(Area.org_id == actor.org_id, AreaVersion.status.in_(("open", "awaiting_reviews")))
    ).all()
    areas = [queue_row(session, actor, v, a) for v, a in rows]
    areas.sort(key=lambda r: (-r["projects_waiting"], r["created_at"] or "", r["area_version_id"]))
    return {"areas": areas}


def area_detail(session: Session, actor: Actor, area_version_id: str) -> dict[str, Any]:
    version, area = load_version(session, actor, area_version_id)
    reviews = reviews_of(session, version.id)
    entries = layer_entries(version)
    actions = area_actions(session, area)
    flags = _flag_counts(session, area, actions)
    layers = []
    for layer in REVIEW_LAYERS:
        entry = entries[layer]
        lease = _lease_view(area, entry)
        count = 2 if layer == "code" else len(layer_groups(session, area, layer))
        layers.append(
            {
                "layer": layer,
                "label": LAYER_LABELS[layer],
                "review_state": entry["progress"].get(actor.id, "not_started"),
                "lease_holder": lease["holder"],
                "lease_expires_at": lease["expires_at"],
                "flags": flags[layer],
                "items": count,
            }
        )
    boundary = area_boundary(area)
    ring = [list(c) for c in mapping(boundary)["coordinates"][0]]
    return {
        "area_version_id": version.id,
        "area_id": area.id,
        "number": version.number,
        "name": area.name,
        "status": web_status(session, version, reviews),
        "required_reviews": version.required_reviews,
        "max_reviewers": MAX_REVIEWERS,
        "reviews": [review_view(area, r) for r in reviews],
        "layers": layers,
        "my_role": role_of(version, reviews, actor.id),
        "bbox": [round(v, 7) for v in boundary.bounds],
        "boundary": {"type": "Polygon", "coordinates": [ring]},
        "projects_waiting": projects_waiting(area),
        "cells": sorted(area.cells),
    }


def review_view(area: Area, review: Review) -> dict[str, Any]:
    out: dict[str, Any] = {
        "reviewer": person(area, review.reviewer_id),
        "ordinal": review.ordinal,
        "outcome": review.outcome,
        "started_at": _iso(review.started_at),
        "completed_at": _iso(review.completed_at),
    }
    if review.notes:
        out["notes"] = review.notes
    return out


# ---------------------------------------------------------------------------------------------
# Claims


def _ensure_review(
    session: Session, area: Area, version: AreaVersion, reviews: list[Review], actor: Actor
) -> Review:
    mine = next((r for r in reviews if r.reviewer_id == actor.id), None)
    if mine is not None:
        return mine
    if len(reviews) >= MAX_REVIEWERS:
        raise conflict(
            f"The review panel for this area is full: {MAX_REVIEWERS} validators are already "
            "reviewing it."
        )
    review = Review(
        area_version_id=version.id,
        reviewer_id=actor.id,
        ordinal=len(reviews) + 1,
        started_at=utcnow(),
    )
    session.add(review)
    session.flush([review])
    reviews.append(review)
    audit.record(
        session,
        actor_id=actor.id,
        org_id=area.org_id,
        action="claim",
        entity="area_version",
        entity_id=version.id,
        after={"_summary": "Started a review", "ordinal": review.ordinal},
    )
    return review


def claim(session: Session, actor: Actor, area_version_id: str, layer: str) -> dict[str, Any]:
    check_layer(layer)
    version, area = load_version(session, actor, area_version_id)
    reviews = reviews_of(session, version.id)
    require_open_for(version, reviews, actor.id)
    entries = layer_entries(version)
    entry = entries[layer]
    lease = active_lease(entry)
    if lease is not None and lease["holder"] != actor.id:
        who = person(area, lease["holder"]) or {"name": "Another validator"}
        until = datetime.fromisoformat(lease["expires_at"]).strftime("%H:%M UTC")
        raise conflict(
            f"{who['name']} is reviewing {LAYER_LABELS[layer]} until {until}. You can look, but "
            "not change it yet.",
            detail=json.dumps({"holder": who, "expires_at": lease["expires_at"]}),
        )
    me = remember_person(area, actor)
    _ensure_review(session, area, version, reviews, actor)
    _renew(entry, actor)
    entry["progress"].setdefault(actor.id, "in_progress")
    if entry.get("review_state") == "not_started":
        entry["review_state"] = "in_progress"
    save_layers(version, entries)
    return {"layer": layer, "holder": me, "expires_at": entry["lease_expires_at"]}


def release(session: Session, actor: Actor, area_version_id: str, layer: str) -> dict[str, Any]:
    check_layer(layer)
    version, _ = load_version(session, actor, area_version_id)
    entries = layer_entries(version)
    entry = entries[layer]
    released = entry.get("lease_holder") == actor.id
    if released:
        entry["lease_holder"] = None
        entry["lease_expires_at"] = None
        save_layers(version, entries)
    return {"layer": layer, "released": released}


# ---------------------------------------------------------------------------------------------
# Actions


def _number(raw: Any, low: float, high: float, message: str, integer: bool = False) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise invalid(message) from None
    if not (low <= value <= high) or (integer and not value.is_integer()):
        raise invalid(message)
    return int(value) if integer else round(value, 2)


def normalise_correction(layer: str, after: dict[str, Any] | None) -> dict[str, Any]:
    """Validate a correction and turn it into the attribute patch stored in the overlay."""
    after = dict(after or {})
    if not after:
        raise invalid("A correction needs the corrected value.")
    out: dict[str, Any] = {}
    if layer == "streets":
        if "width_m" in after:
            out["width_m"] = _number(
                after["width_m"], 1, 120, "Width in metres must be a number from 1 to 120."
            )
            out["width_estimated"] = False
            out["width_source"] = "validator"
        if "class" in after:
            cls = str(after["class"])
            if cls not in WIDTH_BANDS_M:
                raise invalid(f"Choose a street class: {', '.join(sorted(WIDTH_BANDS_M))}.")
            out["class"] = cls
    elif layer == "buildings":
        if "floors" in after:
            floors = int(
                _number(
                    after["floors"],
                    1,
                    150,
                    "Floors must be a whole number from 1 to 150.",
                    integer=True,
                )
            )
            out.update(floors=floors, height_m=round(floors * STOREY_M, 2))
        elif "height_m" in after:
            height = _number(
                after["height_m"], 2.5, 500, "Height in metres must be a number from 2.5 to 500."
            )
            out.update(height_m=height, floors=max(1, round(height / STOREY_M)))
        if out:
            out.update(height_estimated=False, height_source="validator")
    elif layer == "land_use":
        zone = after.get("zone", after.get("kind"))
        if not isinstance(zone, str) or not zone.strip() or len(zone) > 64:
            raise invalid("Choose the zone or land use from the list.")
        out.update(kind=zone.strip(), zone=zone.strip())
    elif layer == "code":
        if "code_pack" in after:
            if _key_for(CODE_PACKS, after["code_pack"], None) is None:
                raise invalid(f"Choose one of: {', '.join(CODE_PACKS.values())}.")
            out["code_pack"] = CODE_PACKS[_key_for(CODE_PACKS, after["code_pack"], None)]
        if "area_type" in after:
            labels = [*AREA_TYPES["dcpr"].values(), *AREA_TYPES["other"].values(), "Not set"]
            keys = [*AREA_TYPES["dcpr"], *AREA_TYPES["other"]]
            if after["area_type"] not in (*labels, *keys):
                raise invalid(f"Choose one of: {', '.join(labels)}.")
            out["area_type"] = after["area_type"]
    if not out:
        raise invalid("That value can't be corrected on this layer.")
    return out


def _display(layer: str, attrs: dict[str, Any], key: str | None = None) -> str:
    if layer == "streets":
        return f"{_fmt(attrs.get('width_m'))} m" if attrs.get("width_m") is not None else ""
    if layer == "buildings":
        floors = _floors(attrs)
        return f"{floors} floors" if floors else ""
    if layer == "land_use":
        return str(attrs.get("zone") or attrs.get("kind") or "")
    return str(attrs.get(key or "", ""))


def act(
    session: Session,
    actor: Actor,
    area_version_id: str,
    *,
    layer: str,
    item_ids: Sequence[str],
    action: str,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    check_layer(layer)
    if action not in ("accept", "correct", "reject"):
        raise invalid("Choose accept, correct or reject.")
    if not item_ids:
        raise invalid("Choose at least one item.")
    version, area = load_version(session, actor, area_version_id)
    reviews = reviews_of(session, version.id)
    require_open_for(version, reviews, actor.id)
    entries = layer_entries(version)
    require_lease(area, entries[layer], actor)
    remember_person(area, actor)
    patch = normalise_correction(layer, after) if action == "correct" else None
    reason = (reason or "").strip() or None
    actions = area_actions(session, area)
    last = latest_by_item(actions)

    # Resolve the chosen ids to groups (every copy of the feature in the area).
    targets: list[tuple[list[str], dict[str, Any], str, str, Item | None]] = []
    if layer == "code":
        ids = code_item_ids(area)
        decision = code_decision(area, actions)
        for item_id in dict.fromkeys(item_ids):
            key = next((k for k, v in ids.items() if v == item_id), None)
            if key is None:
                raise PingalaError("NOT_FOUND", "That item is no longer in this layer.")
            before = {key: decision.get(key)}
            targets.append(([item_id], before, key.replace("_", " "), key, None))
    else:
        groups = layer_groups(session, area, layer)
        by_id = {i: g for g in groups.values() for i in g.ids}
        chosen: OrderedDict[str, ItemGroup] = OrderedDict()
        for item_id in item_ids:
            group = by_id.get(item_id)
            if group is None:
                raise PingalaError("NOT_FOUND", "That item is no longer in this layer.")
            chosen[group.ref] = group
        for group in chosen.values():
            latest = max(
                (last[i] for i in group.ids if i in last), key=lambda a: (a.at, a.id), default=None
            )
            attrs = current_attributes(group, latest)
            keys = patch.keys() if patch else ("width_m", "class", "height_m", "floors", "kind")
            before = {k: attrs.get(k) for k in keys if k in attrs}
            label, _ = _label(layer, group, attrs)
            targets.append((group.ids, before, label, "", group.rep))

    verb = {"accept": "Accepted", "correct": "Corrected", "reject": "Rejected"}[action]
    now = utcnow()
    created: list[ValidationAction] = []
    if action == "correct":
        for ids_, before, label, key, rep in targets:
            row = ValidationAction(
                area_version_id=version.id,
                actor_id=actor.id,
                at=now,
                layer=layer,
                item_ids=list(ids_),
                action="correct",
                before=before,
                after=dict(patch or {}),
                reason=reason,
            )
            session.add(row)
            session.flush([row])
            if rep is not None and training.tasks_for(patch or {}):
                examples = training.examples_for_correction(
                    session, rep, patch or {}, validator_id=actor.id, action_id=row.id
                )
                if examples:
                    row.training_example_id = examples[0].id
            what = "value" if layer == "code" else item_value(layer, before, False)["label"].lower()
            audit.record(
                session,
                actor_id=actor.id,
                org_id=area.org_id,
                action="correct",
                entity="area_version",
                entity_id=version.id,
                before=before,
                after={
                    **dict(patch or {}),
                    "_summary": f"Corrected {what}",
                    "_entity": f"{LAYER_LABELS[layer]}: {label}",
                    "_before": _display(layer, before, key),
                    "_after": _display(layer, dict(patch or {}), key),
                    "_action_id": row.id,
                    "_items": list(ids_),
                },
                reason=reason,
            )
            created.append(row)
    else:
        all_ids = [i for ids_, *_ in targets for i in ids_]
        befores = {ids_[0]: before for ids_, before, *_ in targets}
        row = ValidationAction(
            area_version_id=version.id,
            actor_id=actor.id,
            at=now,
            layer=layer,
            item_ids=all_ids,
            action=action,
            before=befores if len(targets) > 1 else next(iter(befores.values())),
            after=None,
            reason=reason,
        )
        session.add(row)
        session.flush([row])
        count = len(targets)
        noun = LAYER_LABELS[layer].lower() if count != 1 else targets[0][2]
        audit.record(
            session,
            actor_id=actor.id,
            org_id=area.org_id,
            action=action,
            entity="area_version",
            entity_id=version.id,
            before=row.before,
            after={
                "_summary": f"{verb} {count} {noun}" if count != 1 else f"{verb} {noun}",
                "_entity": LAYER_LABELS[layer]
                if count != 1
                else f"{LAYER_LABELS[layer]}: {targets[0][2]}",
                "_before": "" if count != 1 else _display(layer, targets[0][1], targets[0][3]),
                "_action_id": row.id,
                "_items": len(all_ids),
            },
            reason=reason,
        )
        created.append(row)

    flagged_ids = [i for r in created for i in (r.item_ids or [])]
    for chunk_start in range(0, len(flagged_ids), 500):
        chunk = flagged_ids[chunk_start : chunk_start + 500]
        session.execute(
            update(QualityFlag)
            .where(QualityFlag.item_id.in_(chunk), QualityFlag.resolved_by_action_id.is_(None))
            .values(resolved_by_action_id=created[-1].id)
        )
    _renew(entries[layer], actor)
    save_layers(version, entries)
    last_row = created[-1]
    return {
        "id": last_row.id,
        "area_version_id": version.id,
        "layer": layer,
        "action": action,
        "item_ids": list(last_row.item_ids or []),
        "before": last_row.before,
        "after": last_row.after,
        "reason": last_row.reason,
        "at": _iso(last_row.at),
        "actor": person(area, actor.id),
        "training_example_id": last_row.training_example_id,
        "actions": len(created),
    }


def complete_layer(
    session: Session, actor: Actor, area_version_id: str, layer: str
) -> dict[str, Any]:
    check_layer(layer)
    version, area = load_version(session, actor, area_version_id)
    reviews = reviews_of(session, version.id)
    require_open_for(version, reviews, actor.id)
    entries = layer_entries(version)
    entry = entries[layer]
    require_lease(area, entry, actor)
    open_items = open_blocking(session, area, layer)
    if open_items:
        s = "" if open_items == 1 else "s"
        raise conflict(
            f"{open_items} flagged item{s} still need{'s' if open_items == 1 else ''} a decision: "
            f"accept, correct or reject {'it' if open_items == 1 else 'each one'}."
        )
    entry["progress"][actor.id] = "reviewed"
    entry["lease_holder"] = None
    entry["lease_expires_at"] = None
    if all(e["progress"].get(actor.id) == "reviewed" for e in entries.values()):
        for e in entries.values():
            e["review_state"] = "reviewed"
    save_layers(version, entries)
    audit.record(
        session,
        actor_id=actor.id,
        org_id=area.org_id,
        action="complete_layer",
        entity="area_version",
        entity_id=version.id,
        after={"_summary": f"Marked {LAYER_LABELS[layer]} reviewed", "layer": layer},
    )
    return {"layer": layer, "review_state": "reviewed"}


# ---------------------------------------------------------------------------------------------
# Reviews, merge and return to review


@dataclass
class ReviewHooks:
    """Side effects the app wires in: designer notices after merge / return / rollback, and the
    precedent library refresh (``pingala_datahub.precedents``) after merge / rollback."""

    storage_root: Path
    on_merge: Callable[[Session, Area, AreaVersion, list[dict[str, Any]]], None] | None = None
    on_returned: Callable[[Session, Area, AreaVersion], None] | None = None
    on_rollback: Callable[[Session, dict[str, Any]], None] | None = None


def _reviewers(area: Area, reviews: Sequence[Review]) -> list[dict[str, Any]]:
    return [
        {
            "id": r.reviewer_id,
            "name": (person(area, r.reviewer_id) or {}).get("name"),
            "ordinal": r.ordinal,
            "outcome": r.outcome,
            "completed_at": _iso(r.completed_at),
        }
        for r in reviews
    ]


def merge_if_ready(
    session: Session,
    area: Area,
    version: AreaVersion,
    hooks: ReviewHooks,
    *,
    actor_id: str,
) -> list[dict[str, Any]] | None:
    """Merge when distinct approvals reach ``required_reviews``; returns the merged cells."""
    reviews = reviews_of(session, version.id)
    if version.status == "merged" or approvals(reviews) < version.required_reviews:
        return None
    decision = code_decision(area, area_actions(session, area))
    merged = library.merge_area_version(
        session,
        version,
        cells=area.cells,
        storage_root=hooks.storage_root,
        actor_id=actor_id,
        org_id=area.org_id,
        reviewers=_reviewers(area, reviews),
        code=decision,
    )
    entries = layer_entries(version)
    for entry in entries.values():
        entry["lease_holder"] = None
        entry["lease_expires_at"] = None
    save_layers(version, entries)
    audit.record(
        session,
        actor_id=actor_id,
        org_id=area.org_id,
        action="merge",
        entity="area_version",
        entity_id=version.id,
        after={
            "_summary": f"Merged into the main library ({len(merged)} places, version "
            f"{max((m['number'] for m in merged), default=1)})",
            "cells": merged,
            "approvals": approvals(reviews),
            "required_reviews": version.required_reviews,
        },
    )
    if hooks.on_merge is not None:
        hooks.on_merge(session, area, version, merged)
    return merged


def submit_review(
    session: Session,
    actor: Actor,
    area_version_id: str,
    *,
    outcome: str,
    notes: str | None,
    hooks: ReviewHooks,
) -> dict[str, Any]:
    if outcome not in ("approved", "flagged"):
        raise invalid("Choose approved or flagged.")
    version, area = load_version(session, actor, area_version_id)
    reviews = reviews_of(session, version.id)
    role = require_open_for(version, reviews, actor.id)
    notes = (notes or "").strip() or None
    if outcome == "flagged" and not notes:
        raise invalid("Say what the problem is so the area can be fixed.")
    entries = layer_entries(version)
    if outcome == "approved" and role == "first_review":
        missing = [
            LAYER_LABELS[layer]
            for layer in REVIEW_LAYERS
            if entries[layer]["progress"].get(actor.id) != "reviewed"
        ]
        if missing:
            raise conflict(
                "Mark every layer reviewed before approving the area. Still to do: "
                + ", ".join(missing)
                + "."
            )
    remember_person(area, actor)
    review = _ensure_review(session, area, version, reviews, actor)
    review.outcome = outcome
    review.completed_at = utcnow()
    review.notes = notes
    for entry in entries.values():
        if entry.get("lease_holder") == actor.id:
            entry["lease_holder"] = None
            entry["lease_expires_at"] = None
    save_layers(version, entries)
    session.flush()

    if outcome == "flagged":
        audit.record(
            session,
            actor_id=actor.id,
            org_id=area.org_id,
            action="flag_problem",
            entity="area_version",
            entity_id=version.id,
            before={"status": version.status},
            after={
                "status": "returned",
                "_summary": "Flagged a problem; the area returned to review",
            },
            reason=notes,
        )
        version.status = "returned"
        settings = org_settings(
            session,
            area.org_id,
            {"required_reviews": version.required_reviews, "context_band_m": 300.0},
        )
        next_round = AreaVersion(
            area_id=area.id,
            number=version.number + 1,
            status="open",
            required_reviews=settings.required_reviews,
            max_reviewers=MAX_REVIEWERS,
            layers=[
                {
                    "layer": layer,
                    "review_state": "not_started",
                    "lease_holder": None,
                    "lease_expires_at": None,
                    "progress": {},
                }
                for layer in REVIEW_LAYERS
            ],
            collection_id=version.collection_id,
        )
        session.add(next_round)
        session.flush([next_round])
        for key in area.cells:
            cell = session.get(Cell, key)
            if cell is not None and cell.current_version_id is None:
                cell.status = "returned_to_review"
        if hooks.on_returned is not None:
            hooks.on_returned(session, area, version)
        return {
            "review": review_view(area, review),
            "status": "returned",
            "merged": False,
            "area_version_id": next_round.id,
            "message": (
                "Flagged. The area went back to review, and designers using it will be told."
            ),
        }

    audit.record(
        session,
        actor_id=actor.id,
        org_id=area.org_id,
        action="approve" if role == "first_review" else "review",
        entity="area_version",
        entity_id=version.id,
        after={
            "outcome": "approved",
            "ordinal": review.ordinal,
            "_summary": "Approved the area (first review)"
            if role == "first_review"
            else "Confirmed the area",
        },
        reason=notes,
    )
    merged = merge_if_ready(session, area, version, hooks, actor_id=actor.id)
    reviews = reviews_of(session, version.id)
    done = approvals(reviews)
    if merged is None:
        version.status = "awaiting_reviews"
        for key in area.cells:
            cell = session.get(Cell, key)
            if cell is not None and cell.current_version_id is None:
                cell.status = "in_review"
    return {
        "review": review_view(area, review),
        "status": "merged" if merged is not None else "awaiting_reviews",
        "merged": merged is not None,
        "message": (
            "Verified. The area is now part of the main library."
            if merged is not None
            else "Approved. It now needs a review by a different validator "
            f"({done} of {version.required_reviews} reviews)."
        ),
        **({"library_versions": merged} if merged is not None else {}),
    }


# ---------------------------------------------------------------------------------------------
# History and settings


def history(session: Session, actor: Actor, area_version_id: str) -> list[dict[str, Any]]:
    _, area = load_version(session, actor, area_version_id)
    ids = library.area_version_ids(session, area.id)
    entries = audit.history(session, entity="area_version", entity_ids=ids, limit=5000)
    entries += [
        e
        for e in audit.history(session, entity="cell", entity_ids=list(area.cells), limit=5000)
        if e.action == "rollback"
    ]
    entries += audit.history(session, entity="settings", entity_ids=[area.org_id], limit=500)
    out = [history_view(area, e) for e in entries]
    first = (
        session.execute(
            select(AreaVersion).where(AreaVersion.area_id == area.id).order_by(AreaVersion.number)
        )
        .scalars()
        .first()
    )
    if first is not None:
        out.append(
            {
                "id": f"collected-{area.id}",
                "at": _iso(first.created_at),
                "actor": "Data Hub",
                "action": (
                    "Collected streets, buildings and land use for a new site"
                    if area.origin == "on_demand"
                    else "Collected from the background queue"
                ),
                "entity": "Area",
            }
        )
    out.sort(key=lambda e: e["at"] or "", reverse=True)
    return out


ACTION_SENTENCES = {
    "claim": "Started a review",
    "approve": "Approved the area (first review)",
    "review": "Confirmed the area",
    "flag_problem": "Flagged a problem; the area returned to review",
    "merge": "Merged into the main library",
    "rollback": "Rolled the data back to an earlier version",
    "setting_change": "Changed the required reviews",
    "complete_layer": "Marked a layer reviewed",
}


def history_view(area: Area, entry: Any) -> dict[str, Any]:
    after = entry.after if isinstance(entry.after, dict) else {}
    before = entry.before if isinstance(entry.before, dict) else {}
    who = person(area, entry.actor_id) or {"name": entry.actor_id}
    out: dict[str, Any] = {
        "id": entry.id,
        "at": _iso(entry.at),
        "actor": who["name"],
        "action": after.get("_summary") or ACTION_SENTENCES.get(entry.action, entry.action),
        "entity": after.get("_entity")
        or {
            "cell": f"Place {entry.entity_id}",
            "settings": "Settings",
        }.get(entry.entity, "Area"),
    }
    if after.get("_before"):
        out["before"] = str(after["_before"])
    elif entry.entity in ("cell", "settings") and before:
        out["before"] = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in before.items())
    if after.get("_after"):
        out["after"] = str(after["_after"])
    elif entry.entity in ("cell", "settings"):
        plain = {k: v for k, v in after.items() if not k.startswith("_")}
        if plain:
            out["after"] = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in plain.items())
    if entry.reason:
        out["reason"] = entry.reason
    return out


def get_settings(session: Session, actor: Actor, defaults: dict[str, Any]) -> dict[str, Any]:
    if not actor.has("data_admin"):
        raise hidden("capability data_admin required")
    row = org_settings(session, actor.org_id, defaults)
    return {"required_reviews": row.required_reviews, "context_band_m": row.context_band_m}


def patch_settings(
    session: Session,
    actor: Actor,
    defaults: dict[str, Any],
    *,
    required_reviews: int | None,
    context_band_m: float | None,
    hooks: ReviewHooks,
) -> dict[str, Any]:
    if not actor.has("data_admin"):
        raise hidden("capability data_admin required")
    row = org_settings(session, actor.org_id, defaults)
    before = {"required_reviews": row.required_reviews, "context_band_m": row.context_band_m}
    if required_reviews is not None:
        if (
            isinstance(required_reviews, bool)
            or not isinstance(required_reviews, int)
            or not (2 <= required_reviews <= MAX_REVIEWERS)
        ):
            raise invalid("Required reviews must be a whole number from 2 to 5.")
        row.required_reviews = required_reviews
    if context_band_m is not None:
        if not (0 <= float(context_band_m) <= 1000):
            raise invalid("The surrounding band must be from 0 to 1000 metres.")
        row.context_band_m = float(context_band_m)
    after = {"required_reviews": row.required_reviews, "context_band_m": row.context_band_m}
    if after != before:
        audit.record(
            session,
            actor_id=actor.id,
            org_id=actor.org_id,
            action="setting_change",
            entity="settings",
            entity_id=actor.org_id,
            before=before,
            after={**after, "_summary": "Changed the data settings"},
        )
    if row.required_reviews != before["required_reviews"]:
        # Applies to every area version not merged yet (FR-043); some may now have enough reviews.
        pending = session.execute(
            select(AreaVersion, Area)
            .join(Area, Area.id == AreaVersion.area_id)
            .where(
                Area.org_id == actor.org_id,
                AreaVersion.status.in_(("open", "awaiting_reviews")),
            )
        ).all()
        for version, area in pending:
            version.required_reviews = row.required_reviews
            session.flush([version])
            merge_if_ready(session, area, version, hooks, actor_id=actor.id)
    return after


def count_open_versions(session: Session, org_id: str) -> int:
    return int(
        session.execute(
            select(func.count(AreaVersion.id))
            .join(Area, Area.id == AreaVersion.area_id)
            .where(Area.org_id == org_id, AreaVersion.status.in_(("open", "awaiting_reviews")))
        ).scalar_one()
    )
