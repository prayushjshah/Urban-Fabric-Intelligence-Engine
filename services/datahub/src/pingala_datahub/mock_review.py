"""Stand-in review, library, settings, queue and designer-status routes (Data Hub mock, T008).

In memory and deterministic, with the same response shapes and the same headline rules as the real
service (:mod:`pingala_datahub.review`): validators only (404 otherwise), one lease holder per
layer,
actions need the lease, approvals count once per validator, merge at ``required_reviews``, at most 5
reviewers, a flag returns the area to review, rollback needs ``senior_validator``, settings need
``data_admin``. It keeps no quality flags, so layers can always be marked reviewed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_schema.factories import fid

from pingala_datahub.actor import Actor, require_capability, require_service
from pingala_datahub.cells import Cell, cells_for_bbox

LAYERS = ("streets", "buildings", "land_use", "code")
LABELS = {
    "streets": "Streets",
    "buildings": "Buildings",
    "land_use": "Land use & plan",
    "code": "Code & area type",
}
MAX_REVIEWERS = 5
NOW = datetime(2026, 9, 17, 12, 0, tzinfo=UTC)


def hidden() -> PingalaError:
    return PingalaError(
        "NOT_FOUND", "We couldn't find what you were looking for. Check the link and try again."
    )


def conflict(message: str) -> PingalaError:
    return PingalaError("CONFLICT", message)


@dataclass
class MockArea:
    avid: str
    area_id: str
    org_id: str
    name: str
    cells: list[str]
    number: int = 1
    status: str = "open"  # open | awaiting_reviews | merged | returned
    projects: set[str] = field(default_factory=set)
    reviews: list[dict[str, Any]] = field(default_factory=list)
    progress: dict[str, dict[str, str]] = field(default_factory=dict)
    leases: dict[str, dict[str, Any]] = field(default_factory=dict)
    resolutions: dict[str, dict[str, Any]] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    required_reviews: int = 2


@dataclass
class MockState:
    areas: dict[str, MockArea] = field(default_factory=dict)
    settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    versions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # cell -> versions
    current: dict[str, str | None] = field(default_factory=dict)
    queue: dict[str, dict[str, Any]] = field(default_factory=dict)
    lanes: dict[str, bool] = field(
        default_factory=lambda: {"on_demand": False, "background": False}
    )
    usages: dict[str, dict[str, Any]] = field(default_factory=dict)
    notices: dict[str, dict[str, Any]] = field(default_factory=dict)
    seq: int = 0

    def org_settings(self, org_id: str) -> dict[str, Any]:
        return self.settings.setdefault(org_id, {"required_reviews": 2, "context_band_m": 300.0})

    def tick(self) -> str:
        self.seq += 1
        return (NOW + timedelta(seconds=self.seq)).isoformat()

    def register_collection(
        self, org_id: str, cells: list[str], project_id: str | None, name: str
    ) -> MockArea:
        key = ",".join(sorted(cells))
        for area in self.areas.values():
            if (
                area.org_id == org_id
                and ",".join(sorted(area.cells)) == key
                and area.status not in ("merged", "returned")
            ):
                if project_id:
                    area.projects.add(project_id)
                return area
        avid = str(fid(f"mock-area-version:{org_id}:{key}:{len(self.areas)}"))
        area = MockArea(
            avid=avid,
            area_id=str(fid(f"mock-area:{org_id}:{key}")),
            org_id=org_id,
            name=name,
            cells=sorted(cells),
            projects={project_id} if project_id else set(),
            required_reviews=self.org_settings(org_id)["required_reviews"],
        )
        area.history.append(
            {
                "id": f"h-{avid}-0",
                "at": self.tick(),
                "actor": "Data Hub",
                "action": "Collected streets, buildings and land use for a new site",
                "entity": "Area",
            }
        )
        self.areas[avid] = area
        return area


def _person(actor: Actor) -> dict[str, str]:
    return {"id": actor.id, "name": actor.name or actor.id}


def _items(area: MockArea, layer: str) -> list[dict[str, Any]]:
    min_lon, min_lat, max_lon, max_lat = Cell.from_key(area.cells[0]).bbox
    cx, cy = (min_lon + max_lon) / 2, (min_lat + max_lat) / 2
    d = 0.0002
    ring = [[cx, cy + d], [cx + d, cy + d], [cx + d, cy + 2 * d], [cx, cy + 2 * d], [cx, cy + d]]
    osm = {"source": "OpenStreetMap", "licence": "ODbL-1.0"}
    base: dict[str, list[dict[str, Any]]] = {
        "streets": [
            {
                "id": str(fid(f"mock-item:{area.area_id}:street")),
                "layer": "streets",
                "external_ref": "mock:street/1",
                "label": "Mock Lane",
                "detail": "Residential street",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[cx - 4 * d, cy], [cx + 4 * d, cy]],
                },
                "value": {
                    "key": "width_m",
                    "label": "Width",
                    "value": 9.0,
                    "unit": "m",
                    "estimated": True,
                },
                "flags": [
                    {
                        "kind": "estimated",
                        "severity": "info",
                        "message": "Street width 9 m is assumed from the street type, "
                        "not measured.",
                    }
                ],
                "evidence": {
                    "sources": [{**osm, "value": "No width mapped (assumed 9 m)"}],
                    "method": "Assumed from the street type (no width mapped).",
                    "photos": [],
                },
            }
        ],
        "buildings": [
            {
                "id": str(fid(f"mock-item:{area.area_id}:building")),
                "layer": "buildings",
                "external_ref": "mock:building/1",
                "label": "Residential building 1",
                "detail": "About 10 m tall",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "value": {
                    "key": "floors",
                    "label": "Height",
                    "value": 3,
                    "unit": "floors",
                    "estimated": True,
                },
                "flags": [],
                "evidence": {"sources": [{**osm, "value": "No height mapped"}], "photos": []},
            }
        ],
        "land_use": [
            {
                "id": str(fid(f"mock-item:{area.area_id}:land-use")),
                "layer": "land_use",
                "external_ref": "mock:landuse/1",
                "label": "Residential (1)",
                "detail": "Land use and plan reservation",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "value": {
                    "key": "zone",
                    "label": "Zone",
                    "value": "residential",
                    "unit": None,
                    "estimated": False,
                    "options": ["commercial", "residential"],
                },
                "flags": [],
                "evidence": {"sources": [{**osm, "value": "residential"}], "photos": []},
            }
        ],
        "code": [
            {
                "id": f"code_pack:{area.area_id}",
                "layer": "code",
                "external_ref": f"code:{area.area_id}/pack",
                "label": "Building code",
                "detail": "Which rules apply to sites here",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "value": {
                    "key": "code_pack",
                    "label": "Code",
                    "value": "No local code applied",
                    "unit": None,
                    "estimated": True,
                    "options": ["DCPR 2034", "UDCPR 2020", "GDCR 2017", "No local code applied"],
                },
                "flags": [],
                "evidence": {
                    "sources": [
                        {
                            "source": "Coarse jurisdiction outlines",
                            "value": "No local code applied",
                            "licence": "Pingala internal reference outlines",
                        }
                    ],
                    "photos": [],
                },
            }
        ],
    }
    out = []
    for item in base[layer]:
        resolution = area.resolutions.get(item["id"])
        item = {**item, "value": dict(item["value"]), "resolution": resolution}
        if resolution and resolution["action"] == "correct" and "value" in resolution:
            item["value"]["value"] = resolution["value"]
            item["value"]["estimated"] = False
        out.append(item)
    return out


def install_mock_review(
    app: FastAPI, actor_of: Callable[[Request], Actor], state: MockState
) -> None:
    def validator(request: Request) -> Actor:
        who = actor_of(request)
        if not who.has("validator"):
            raise hidden()
        return who

    def area_for(who: Actor, avid: str) -> MockArea:
        area = state.areas.get(avid)
        if area is None or area.org_id != who.org_id:
            raise hidden()
        return area

    def approvals(area: MockArea) -> int:
        return len({r["reviewer"]["id"] for r in area.reviews if r["outcome"] == "approved"})

    def role(area: MockArea, who: Actor) -> str:
        if area.status == "merged":
            return "merged"
        mine = next((r for r in area.reviews if r["reviewer"]["id"] == who.id), None)
        if mine and mine["completed_at"]:
            return "already_reviewed"
        if mine is None and len(area.reviews) >= MAX_REVIEWERS:
            return "panel_full"
        others = any(
            r["reviewer"]["id"] != who.id and r["outcome"] == "approved" for r in area.reviews
        )
        return "later_review" if others else "first_review"

    def open_for(area: MockArea, who: Actor) -> str:
        current = role(area, who)
        if current == "merged" or area.status not in ("open", "awaiting_reviews"):
            raise conflict("This area is already verified or closed. Nothing more to review.")
        if current == "already_reviewed":
            raise conflict(
                "You've already reviewed this area. The next review must come from a "
                "different validator."
            )
        if current == "panel_full":
            raise conflict(
                "The review panel for this area is full: 5 validators are already reviewing it."
            )
        return current

    def lease_of(area: MockArea, layer: str) -> dict[str, Any] | None:
        lease = area.leases.get(layer)
        if lease and datetime.fromisoformat(lease["expires_at"]) > datetime.now(UTC):
            return lease
        return None

    def ensure_review(area: MockArea, who: Actor) -> dict[str, Any]:
        mine = next((r for r in area.reviews if r["reviewer"]["id"] == who.id), None)
        if mine is None:
            if len(area.reviews) >= MAX_REVIEWERS:
                raise conflict(
                    "The review panel for this area is full: 5 validators are already reviewing it."
                )
            mine = {
                "reviewer": _person(who),
                "ordinal": len(area.reviews) + 1,
                "outcome": None,
                "started_at": state.tick(),
                "completed_at": None,
            }
            area.reviews.append(mine)
        return mine

    def row(area: MockArea, who: Actor) -> dict[str, Any]:
        return {
            "area_version_id": area.avid,
            "area_id": area.area_id,
            "name": area.name,
            "status": "awaiting_reviews"
            if approvals(area)
            else ("returned" if area.number > 1 and not area.reviews else "awaiting_first_review"),
            "flags_by_layer": dict.fromkeys(LAYERS, 0),
            "flags_total": 0,
            "projects_waiting": len(area.projects),
            "reviews_done": approvals(area),
            "reviews_required": area.required_reviews,
            "reviewers": len(area.reviews),
            "max_reviewers": MAX_REVIEWERS,
            "mine": any(r["reviewer"]["id"] == who.id for r in area.reviews),
            "can_review": role(area, who) in ("first_review", "later_review"),
            "created_at": area.history[-1]["at"] if area.history else NOW.isoformat(),
        }

    def merge(area: MockArea, who_id: str) -> list[dict[str, Any]]:
        merged = []
        for key in area.cells:
            versions = state.versions.setdefault(key, [])
            vid = str(fid(f"mock-library:{key}:{len(versions) + 1}:{area.avid}"))
            versions.append({"id": vid, "number": len(versions) + 1, "created_at": state.tick()})
            merged.append(
                {
                    "cell_key": key,
                    "previous_version_id": state.current.get(key),
                    "version_id": vid,
                    "number": len(versions),
                }
            )
            state.current[key] = vid
        area.status = "merged"
        area.leases = {}
        area.history.insert(
            0,
            {
                "id": f"h-{state.seq}",
                "at": state.tick(),
                "actor": "Data Hub",
                "action": "Merged into the main library",
                "entity": "Area",
            },
        )
        for project in sorted(area.projects):
            notice_id = str(fid(f"mock-notice:{project}:{area.avid}"))
            state.notices[notice_id] = {
                "id": notice_id,
                "project_id": project,
                "kind": "verified",
                "summary": "Local data for your site has been checked by a professional. "
                "Nothing changed.",
                "changes": [],
                "created_at": state.tick(),
                "seen_at": None,
            }
        return merged

    @app.get("/review/queue")
    async def review_queue(request: Request) -> dict[str, Any]:
        who = validator(request)
        rows = [
            row(a, who)
            for a in state.areas.values()
            if a.org_id == who.org_id and a.status in ("open", "awaiting_reviews")
        ]
        rows.sort(key=lambda r: (-r["projects_waiting"], r["created_at"]))
        return {"areas": rows}

    @app.get("/review/areas/{avid}")
    async def review_area(avid: str, request: Request) -> dict[str, Any]:
        who = validator(request)
        area = area_for(who, avid)
        bbox = [
            min(Cell.from_key(k).bbox[0] for k in area.cells),
            min(Cell.from_key(k).bbox[1] for k in area.cells),
            max(Cell.from_key(k).bbox[2] for k in area.cells),
            max(Cell.from_key(k).bbox[3] for k in area.cells),
        ]
        ring = [
            [bbox[0], bbox[1]],
            [bbox[2], bbox[1]],
            [bbox[2], bbox[3]],
            [bbox[0], bbox[3]],
            [bbox[0], bbox[1]],
        ]
        layers = []
        for layer in LAYERS:
            lease = lease_of(area, layer)
            layers.append(
                {
                    "layer": layer,
                    "label": LABELS[layer],
                    "review_state": area.progress.get(who.id, {}).get(layer, "not_started"),
                    "lease_holder": lease["holder"] if lease else None,
                    "lease_expires_at": lease["expires_at"] if lease else None,
                    "flags": 0,
                    "items": len(_items(area, layer)),
                }
            )
        return {
            "area_version_id": area.avid,
            "area_id": area.area_id,
            "number": area.number,
            "name": area.name,
            "status": row(area, who)["status"] if area.status != "merged" else "merged",
            "required_reviews": area.required_reviews,
            "max_reviewers": MAX_REVIEWERS,
            "reviews": area.reviews,
            "layers": layers,
            "my_role": role(area, who),
            "bbox": bbox,
            "boundary": {"type": "Polygon", "coordinates": [ring]},
            "projects_waiting": len(area.projects),
            "cells": area.cells,
        }

    @app.post("/review/areas/{avid}/claim")
    async def claim(avid: str, request: Request) -> dict[str, Any]:
        who = validator(request)
        area = area_for(who, avid)
        layer = (await request.json()).get("layer")
        if layer not in LAYERS:
            raise PingalaError(
                "VALIDATION_FAILED", "Choose a layer: streets, buildings, land_use or code."
            )
        open_for(area, who)
        lease = lease_of(area, layer)
        if lease and lease["holder"]["id"] != who.id:
            raise conflict(
                f"{lease['holder']['name']} is reviewing {LABELS[layer]} right now. "
                "You can look, but not change it yet."
            )
        ensure_review(area, who)
        expires = (datetime.now(UTC) + timedelta(minutes=15)).isoformat()
        area.leases[layer] = {"holder": _person(who), "expires_at": expires}
        area.progress.setdefault(who.id, {}).setdefault(layer, "in_progress")
        return {"layer": layer, "holder": _person(who), "expires_at": expires}

    @app.delete("/review/areas/{avid}/claim/{layer}")
    async def release(avid: str, layer: str, request: Request) -> dict[str, Any]:
        who = validator(request)
        area = area_for(who, avid)
        lease = area.leases.get(layer)
        released = bool(lease and lease["holder"]["id"] == who.id)
        if released:
            area.leases.pop(layer, None)
        return {"layer": layer, "released": released}

    @app.get("/review/areas/{avid}/layers/{layer}/items")
    async def items(avid: str, layer: str, request: Request) -> dict[str, Any]:
        who = validator(request)
        area = area_for(who, avid)
        if layer not in LAYERS:
            raise PingalaError("VALIDATION_FAILED", "Choose a layer.")
        return {"items": _items(area, layer), "next_cursor": None}

    @app.post("/review/areas/{avid}/actions")
    async def action(avid: str, request: Request) -> dict[str, Any]:
        who = validator(request)
        area = area_for(who, avid)
        body = await request.json()
        layer = body.get("layer")
        open_for(area, who)
        lease = lease_of(area, layer)
        if lease is None or lease["holder"]["id"] != who.id:
            raise conflict(f"Open {LABELS.get(layer, layer)} before changing it.")
        known = {i["id"]: i for i in _items(area, layer)}
        at = state.tick()
        for item_id in body.get("item_ids") or []:
            item = known.get(item_id)
            if item is None:
                raise PingalaError("NOT_FOUND", "That item is no longer in this layer.")
            resolution: dict[str, Any] = {"action": body["action"], "by": _person(who), "at": at}
            if body["action"] == "correct":
                resolution["value"] = (body.get("after") or {}).get(item["value"]["key"])
            if body.get("reason"):
                resolution["reason"] = body["reason"]
            area.resolutions[item_id] = resolution
            area.history.insert(
                0,
                {
                    "id": f"h-{state.seq}",
                    "at": at,
                    "actor": _person(who)["name"],
                    "action": f"{body['action'].title()}ed {item['value']['label'].lower()}",
                    "entity": f"{LABELS[layer]}: {item['label']}",
                },
            )
        return {
            "id": str(fid(f"mock-action:{avid}:{state.seq}")),
            "layer": layer,
            "action": body["action"],
            "item_ids": body.get("item_ids") or [],
            "at": at,
        }

    @app.post("/review/areas/{avid}/layers/{layer}/complete")
    async def complete(avid: str, layer: str, request: Request) -> dict[str, Any]:
        who = validator(request)
        area = area_for(who, avid)
        open_for(area, who)
        lease = lease_of(area, layer)
        if lease is None or lease["holder"]["id"] != who.id:
            raise conflict(f"Open {LABELS.get(layer, layer)} before changing it.")
        area.progress.setdefault(who.id, {})[layer] = "reviewed"
        area.leases.pop(layer, None)
        return {"layer": layer, "review_state": "reviewed"}

    @app.post("/review/areas/{avid}/reviews")
    async def submit(avid: str, request: Request) -> dict[str, Any]:
        who = validator(request)
        area = area_for(who, avid)
        body = await request.json()
        current = open_for(area, who)
        outcome = body.get("outcome")
        if outcome == "flagged" and not (body.get("notes") or "").strip():
            raise PingalaError(
                "VALIDATION_FAILED", "Say what the problem is so the area can be fixed."
            )
        if outcome == "approved" and current == "first_review":
            missing = [
                LABELS[x] for x in LAYERS if area.progress.get(who.id, {}).get(x) != "reviewed"
            ]
            if missing:
                raise conflict(
                    "Mark every layer reviewed before approving the area. Still to "
                    "do: " + ", ".join(missing) + "."
                )
        review = ensure_review(area, who)
        review.update(outcome=outcome, completed_at=state.tick())
        if outcome == "flagged":
            area.status = "returned"
            nxt = MockArea(
                avid=str(fid(f"mock-area-version:{area.avid}:next")),
                area_id=area.area_id,
                org_id=area.org_id,
                name=area.name,
                cells=area.cells,
                number=area.number + 1,
                projects=set(area.projects),
                resolutions=dict(area.resolutions),
                history=list(area.history),
                required_reviews=area.required_reviews,
            )
            state.areas[nxt.avid] = nxt
            return {
                "review": review,
                "status": "returned",
                "merged": False,
                "area_version_id": nxt.avid,
                "message": "Flagged. The area went back to review, and designers using it "
                "will be told.",
            }
        if approvals(area) >= area.required_reviews:
            merged = merge(area, who.id)
            return {
                "review": review,
                "status": "merged",
                "merged": True,
                "message": "Verified. The area is now part of the main library.",
                "library_versions": merged,
            }
        area.status = "awaiting_reviews"
        return {
            "review": review,
            "status": "awaiting_reviews",
            "merged": False,
            "message": "Approved. It now needs a review by a different validator "
            f"({approvals(area)} of {area.required_reviews} reviews).",
        }

    @app.get("/review/areas/{avid}/history")
    async def history(avid: str, request: Request) -> list[dict[str, Any]]:
        who = validator(request)
        return list(area_for(who, avid).history)

    @app.post("/library/cells/{cell_key}/rollback")
    async def rollback(cell_key: str, request: Request) -> dict[str, Any]:
        who = actor_of(request)
        require_capability(who, "senior_validator")
        body = await request.json()
        versions = state.versions.get(cell_key, [])
        target = body.get("to_version_id")
        if target != "provisional" and target not in {v["id"] for v in versions}:
            raise PingalaError("NOT_FOUND", "That library version doesn't exist for this place.")
        new = None if target == "provisional" else target
        previous = state.current.get(cell_key)
        if new == previous:
            raise conflict("That version is already the current one. Choose an earlier version.")
        if not (body.get("reason") or "").strip():
            raise PingalaError("VALIDATION_FAILED", "Say why the data is being rolled back.")
        state.current[cell_key] = new
        return {
            "cell_key": cell_key,
            "current_version_id": new,
            "previous_version_id": previous,
            "status": "verified" if new else "provisional",
            "message": "Rolled back.",
            "notices": 0,
            "versions": [{**v, "current": v["id"] == new} for v in versions],
        }

    @app.get("/settings")
    async def get_settings_route(request: Request) -> dict[str, Any]:
        who = actor_of(request)
        if not who.has("data_admin"):
            raise hidden()
        return dict(state.org_settings(who.org_id))

    @app.patch("/settings")
    async def patch_settings_route(request: Request) -> dict[str, Any]:
        who = actor_of(request)
        if not who.has("data_admin"):
            raise hidden()
        body = await request.json()
        current = state.org_settings(who.org_id)
        required = body.get("required_reviews")
        if required is not None:
            if (
                isinstance(required, bool)
                or not isinstance(required, int)
                or not 2 <= required <= 5
            ):
                raise PingalaError(
                    "VALIDATION_FAILED", "Required reviews must be a whole number from 2 to 5."
                )
            current["required_reviews"] = required
            for area in state.areas.values():
                if area.org_id == who.org_id and area.status in ("open", "awaiting_reviews"):
                    area.required_reviews = required
        if body.get("context_band_m") is not None:
            current["context_band_m"] = float(body["context_band_m"])
        return dict(current)

    @app.get("/queue")
    async def list_queue(
        request: Request,
        lane: str | None = Query(default=None),
        status: str | None = Query(default=None),
    ) -> dict[str, Any]:
        who = actor_of(request)
        require_capability(who, "data_admin")
        items_ = [
            q
            for q in state.queue.values()
            if q["org_id"] == who.org_id
            and (lane is None or q["lane"] == lane)
            and (status is None or q["status"] == status)
        ]
        return {
            "items": [{k: v for k, v in q.items() if k != "org_id"} for q in items_],
            "lanes": {
                name: {"queued": sum(1 for q in items_ if q["lane"] == name), "paused": paused}
                for name, paused in state.lanes.items()
            },
            "regions": [],
        }

    @app.post("/queue", status_code=202)
    async def add_queue(request: Request) -> JSONResponse:
        who = actor_of(request)
        require_capability(who, "data_admin")
        body = await request.json()
        from pingala_datahub.app import parse_bbox

        cells = sorted(
            body.get("cells")
            or [c.key for c in cells_for_bbox(*parse_bbox(body.get("bbox") or ""))]
        )
        area_id = str(fid(f"mock-queue:{who.org_id}:{','.join(cells)}"))
        created = area_id not in state.queue
        state.queue.setdefault(
            area_id,
            {
                "org_id": who.org_id,
                "area_id": area_id,
                "name": body.get("name", "Area"),
                "lane": "background",
                "priority": int(body.get("priority") or 0),
                "region": body.get("region"),
                "tags": body.get("tags") or [],
                "paused": False,
                "cells": cells,
                "status": "queued",
                "progress": {"done": 0, "of": 8},
                "failures": [],
                "collection_id": str(fid(f"mock-queue-request:{area_id}")),
            },
        )
        return JSONResponse(
            {
                "area_id": area_id,
                "collection_id": state.queue[area_id]["collection_id"],
                "created": created,
                "cells": cells,
                "lane": "background",
            },
            status_code=202,
        )

    @app.patch("/queue/lanes/{lane}")
    async def patch_lane(lane: str, request: Request) -> dict[str, Any]:
        who = actor_of(request)
        require_capability(who, "data_admin")
        if lane not in state.lanes:
            raise not_found("lane")
        state.lanes[lane] = bool((await request.json()).get("paused"))
        return {"lane": lane, "paused": state.lanes[lane]}

    @app.patch("/queue/{area_id}")
    async def patch_queue(area_id: str, request: Request) -> dict[str, Any]:
        who = actor_of(request)
        require_capability(who, "data_admin")
        entry = state.queue.get(area_id)
        if entry is None or entry["org_id"] != who.org_id:
            raise not_found("queue entry")
        body = await request.json()
        if body.get("priority") is not None:
            entry["priority"] = int(body["priority"])
        if body.get("paused") is not None:
            entry["paused"] = bool(body["paused"])
        return {k: v for k, v in entry.items() if k != "org_id"}

    @app.post("/usage")
    async def usage(request: Request) -> dict[str, Any]:
        who = actor_of(request)
        require_service(who)
        body = await request.json()
        record = {**body, "org_id": who.org_id}
        state.usages[f"{who.org_id}:{body['project_id']}"] = record
        return record

    @app.get("/projects/{project_id}/data-status")
    async def data_status(project_id: str, request: Request) -> dict[str, Any]:
        who = actor_of(request)
        mine = [
            a for a in state.areas.values() if a.org_id == who.org_id and project_id in a.projects
        ]
        if not mine:
            return {
                "project_id": project_id,
                "status": "none",
                "layers": [],
                "notices": [],
                "collection": None,
            }
        merged = all(state.current.get(k) for a in mine for k in a.cells)
        returned = any(a.status == "returned" for a in mine) and not merged
        status = "verified" if merged else ("returned_to_review" if returned else "provisional")
        layer_status = "verified" if merged else "provisional"
        return {
            "project_id": project_id,
            "status": status,
            "layers": [
                {"layer": x, "label": x.replace("_", " ").capitalize(), "status": layer_status}
                for x in ("streets", "buildings", "land_use")
            ],
            "notices": [
                n
                for n in state.notices.values()
                if n["project_id"] == project_id and not n["seen_at"]
            ],
            "collection": None,
        }

    @app.post("/projects/{project_id}/notices/{notice_id}/seen")
    async def seen(project_id: str, notice_id: str, request: Request) -> dict[str, Any]:
        actor_of(request)
        notice = state.notices.get(notice_id)
        if notice is None or notice["project_id"] != project_id:
            raise hidden()
        notice["seen_at"] = notice["seen_at"] or state.tick()
        return {"id": notice_id, "seen_at": notice["seen_at"]}

    @app.post("/sites/{site_id}/refresh-local-data")
    async def refresh(site_id: str, request: Request) -> dict[str, Any]:
        who = actor_of(request)
        if not any(
            u.get("site_id") == site_id and u["org_id"] == who.org_id for u in state.usages.values()
        ):
            raise hidden()
        return {
            "site_id": site_id,
            "summary": "Rules re-checked on current local data. Nothing "
            "regenerates until you choose to.",
            "conflicts": [],
            "status": "provisional",
        }
