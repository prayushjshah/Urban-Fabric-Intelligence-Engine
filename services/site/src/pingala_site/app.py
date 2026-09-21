"""M6 Site processor service (T061-T066, T106-T109): the real implementation behind the M6 contract.

Contract endpoints (contracts/module-interfaces.md M6, shared contract suite with ``mock.py``):

- ``POST /sites``: multipart ``file`` (DXF/DWG/3DM/KML/KMZ/GeoJSON; optional form fields
  ``project_id``, ``crs``, ``units``) or JSON ``{geometry, project_id?, crs?, units?,
  adjacent_roads?}`` → ``SiteContext`` (``awaiting_confirmation``) with every repair listed.
- ``GET /sites/{id}``: the stored ``SiteContext``.
- ``POST /sites/{id}/confirm``: ``{adjustments?: {geometry?, crs?, units?, map_pin?: {lon, lat,
  rotation_deg?, reference_point?: [x, y]}, adjacent_roads?: [RoadInput]}}`` → ``confirmed``.
- ``POST /sites/{id}/constraints``: ``{code_pack, zone?, inputs?, user_limits?, actor_user_id?}`` →
  ``constrained`` with merged ``hard_constraints`` and ``buildable_envelope``. Code rules that
  depend on the design are listed with ``depends_on_design: true`` (base-case value), and the
  envelope's default height cap gets its own constraint, so every kernel violation cites a real
  constraint id (RFC-0006). The response header
  ``X-Pingala-Missing-Inputs`` lists code inputs still needed (comma separated, empty if none).
- ``GET /codepacks``: packs that can be applied, with their inputs; always includes ``generic``.

Local city data (feature 002, RFC-0002): when ``DATAHUB_URL`` is set, confirming a site at a known
location checks the Data Hub and starts on-demand collection if needed; reads of the site report
``local_data`` and, while the site is only confirmed and the designer gave no roads, fill the
adjacent roads and neighbours from the resolved local data (see ``localdata.py``).

Extra endpoints (to be added to the M6 contract docs):

- ``GET /sites/{id}/code-check?code_pack=&zone=``: what the code pack still needs and says::

    {site_id, pack, title, version, applied, complete, inputs_used, derived_inputs,
     missing_inputs: [{name, description, rule_ids, type?, enum?, labels?, derived_from_site?}],
     unchecked_limits: [{rule_id, clause, kind, needs: [input names]}],
     advisories: [{rule_id, clause, kind, value, unit, message}],
     needs_review: [rule_id], unmatched: [rule_id], notice?}

- ``GET /sites/{id}/suggestions``: location-based suggestions the designer confirms::

    {site_id, location: {lon, lat, basis} | null, needs_map_pin,
     code_pack: {id, title, available, reason},
     inputs: {area_type?: {value, label, reason}},
     reading_notes: [str], message,
     jurisdiction?: {code_pack: <pack id> | "none", covered, region, message,
                     planned: {code_pack, title, region, status: "planned"} | null}}

  ``jurisdiction`` is the statutory coverage resolved from the location (``jurisdiction.resolve``;
  absent while the location is unknown). Outside every available pack (anywhere but Greater Mumbai
  today) it is ``"none"`` and ``code_pack`` is ``generic``: designs use generic limits and make no
  claim about local rules. UPS ``SiteContext`` is closed (``additionalProperties: false``), so the
  resolved jurisdiction is carried here, and on the site only once the designer applies a pack
  (``code_pack.id``, where ``generic`` = none); carrying it on ``SiteContext`` needs an RFC.

``RoadInput`` = ``{width_m, side?: north|south|east|west, geometry?: LineString, class?, name?,
width_estimated?}``. Storage is in memory for now (like the generator); uploads are fingerprinted
(``source_file.checksum``) but not persisted, so ``source_file.uri`` is ``memory://``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pingala_codepacks import Evaluation
from pingala_common.errors import PingalaError, not_found
from pingala_common.service import create_service_app, respond
from pingala_common.storage import sha256_bytes
from pingala_schema import iter_errors, new_id
from pingala_schema.factories import fid
from pydantic import BaseModel, Field, ValidationError
from shapely.geometry import shape

from pingala_site import catalogue, constraints, jurisdiction, zoning
from pingala_site.context import RoadInput, build_context, widest_road_m
from pingala_site.georef import MapPin
from pingala_site.localdata import LocalDataService, LocalDataState
from pingala_site.pipeline import Prepared, prepare
from pingala_site.problems import unreadable
from pingala_site.readers import RawBoundary, read_geojson_object, read_upload
from pingala_site.settings import get_site_settings

ULID = r"^[0-9A-HJKMNP-TV-Z]{26}$"
MISSING_INPUTS_HEADER = "X-Pingala-Missing-Inputs"


class SiteBody(BaseModel):
    geometry: dict[str, Any]
    project_id: str | None = Field(default=None, pattern=ULID)
    #: The project's organisation (from the gateway): Data Hub work is done on its behalf.
    org_id: str | None = Field(default=None, max_length=64)
    crs: str | None = Field(default=None, max_length=64)
    units: str | None = Field(default=None, max_length=8)
    adjacent_roads: list[RoadInput] | None = Field(default=None, max_length=20)


class PinBody(BaseModel):
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-80, le=84)
    rotation_deg: float = Field(default=0.0, ge=-360, le=360)
    reference_point: tuple[float, float] | None = None


class Adjustments(BaseModel):
    geometry: dict[str, Any] | None = None
    crs: str | None = Field(default=None, max_length=64)
    units: str | None = Field(default=None, max_length=8)
    map_pin: PinBody | None = None
    adjacent_roads: list[RoadInput] | None = Field(default=None, max_length=20)


class ConfirmBody(BaseModel):
    adjustments: Adjustments | None = None


BriefUse = Literal["residential", "commercial", "civic", "mixed", "industrial"]


class ConstraintsBody(BaseModel):
    code_pack: str = Field(max_length=40)
    zone: str | None = Field(default=None, max_length=40)
    inputs: dict[str, Any] = Field(default_factory=dict)
    user_limits: dict[str, Any] | None = None
    actor_user_id: str | None = Field(default=None, pattern=ULID)
    #: W2a: the brief's uses (rule reading, from the gateway) for the zone where no land use is
    #: mapped around the site
    brief_uses: list[BriefUse] | None = Field(default=None, max_length=5)


@dataclass
class SiteRecord:
    site: dict[str, Any]
    raw: RawBoundary
    prepared: Prepared
    crs: str | None = None
    units: str | None = None
    pin: MapPin | None = None
    roads: list[RoadInput] = field(default_factory=list)
    inputs_used: dict[str, Any] = field(default_factory=dict)
    derived: dict[str, str] = field(default_factory=dict)
    evaluation: Evaluation | None = None
    local: LocalDataState | None = None
    org_id: str | None = None


# ---------------------------------------------------------------------------------------------
# helpers


def _check(site: dict[str, Any]) -> dict[str, Any]:
    errors = [
        f"{'/'.join(map(str, e.absolute_path))}: {e.message}"
        for e in iter_errors("SiteContext", site)
    ]
    if errors:  # a service bug, never the designer's fault
        raise PingalaError(
            "INTERNAL",
            "We couldn't prepare this site. Try again, and contact support if it keeps happening.",
            detail="; ".join(errors[:3]),
        )
    return site


def _roads(raw: str | None) -> list[RoadInput]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if not isinstance(data, list):
            raise ValueError("adjacent_roads must be a list")
        return [RoadInput.model_validate(r) for r in data]
    except (ValueError, ValidationError) as exc:
        raise PingalaError(
            "VALIDATION_FAILED",
            "The adjacent roads couldn't be read. Give each road a width and a side or a line.",
            detail=str(exc)[:300],
        ) from exc


def _pin(body: PinBody | None) -> MapPin | None:
    if body is None:
        return None
    return MapPin(body.lon, body.lat, body.rotation_deg, body.reference_point)


def _source(fmt: str, name: str, data: bytes) -> dict[str, Any]:
    checksum = sha256_bytes(data)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:80] or "boundary"
    return {"format": fmt, "uri": f"memory://uploads/{checksum[7:23]}/{safe}", "checksum": checksum}


def _raw_from_geometry(geometry: dict[str, Any]) -> RawBoundary:
    if not isinstance(geometry, dict) or geometry.get("type") not in (
        "Polygon",
        "MultiPolygon",
        "Feature",
        "FeatureCollection",
        "GeometryCollection",
    ):
        raise unreadable(
            "geometry must be a Polygon or MultiPolygon",
            "Draw or upload a single closed site boundary.",
        )
    return read_geojson_object(geometry, fmt="map_pick")


def _context_roads(record: SiteRecord, new: list[RoadInput] | None, moved: bool) -> list[RoadInput]:
    if new is not None:
        return new
    if moved:  # lines drawn against the old position no longer apply; sides still do
        return [r for r in record.roads if r.geometry is None]
    return record.roads


def _suggestions(record: SiteRecord) -> dict[str, Any]:
    prepared = record.prepared
    location = prepared.lonlat
    site_id = record.site["id"]
    notes = list(prepared.notes)
    if location is None:
        return {
            "site_id": site_id,
            "location": None,
            "needs_map_pin": True,
            "code_pack": {
                "id": catalogue.GENERIC_ID,
                "title": catalogue.GENERIC["title"],
                "available": True,
                "reason": "We don't know where this drawing is yet.",
            },
            "inputs": {},
            "reading_notes": notes,
            "message": "Drop a pin on the map where the site is, so we can suggest the local "
            "building rules.",
        }
    lon, lat = location
    options = {p["id"]: p for p in catalogue.available()}
    resolved = jurisdiction.resolve(lon, lat, available=options)
    # No statutory rules here (or only planned ones): generic limits, with no claim about local
    # rules (Constitution V). A planned pack travels in ``jurisdiction.planned``.
    suggestion = (
        jurisdiction.suggest(lon, lat)
        if resolved.covered
        else jurisdiction.Suggestion(catalogue.GENERIC_ID, resolved.message)
    )
    pack = options[resolved.code_pack if resolved.covered else catalogue.GENERIC_ID]
    code_pack = {
        "id": pack["id"],
        "title": pack["title"],
        "available": True,
        "reason": resolved.message,
    }
    message = resolved.message
    inputs: dict[str, Any] = {}
    if suggestion.area_type:
        labels: dict[str, str] = next(
            (i.get("labels", {}) for i in pack["inputs"] if i["name"] == "area_type"), {}
        )
        inputs["area_type"] = {
            "value": suggestion.area_type,
            "label": labels.get(suggestion.area_type, suggestion.area_type),
            "reason": suggestion.area_type_reason,
        }
    suggested_zone = _zone_for(record, pack["id"])
    if suggested_zone is not None:  # W2a: from the mapped land use (or nothing)
        zone_labels: dict[str, str] = next(
            (i.get("labels", {}) for i in pack["inputs"] if i["name"] == "zone"), {}
        )
        value = suggested_zone.zone
        inputs["zone"] = {
            "value": value,
            "label": zone_labels.get(value, zoning.ZONE_LABELS.get(value, value)),
            "reason": suggested_zone.reason(),
            "source": suggested_zone.basis["source"],
        }
    if prepared.basis == "assumed":
        message += " The location was read from the drawing's coordinates; check it on the map."
    return {
        "site_id": site_id,
        "location": {"lon": round(lon, 6), "lat": round(lat, 6), "basis": prepared.basis},
        "needs_map_pin": prepared.basis == "assumed",
        "code_pack": code_pack,
        "inputs": inputs,
        "reading_notes": notes,
        "message": message,
        "jurisdiction": resolved.to_api(),
    }


def _zone_for(
    record: SiteRecord, pack_id: str, brief_uses: tuple[str, ...] = ()
) -> zoning.ZoneSuggestion | None:
    """The zone the pack needs, from the land use mapped around the site, else the brief's uses
    (``zoning``, W2a); None when the pack has no zone input or there is no evidence."""
    try:
        summary = catalogue.require_pack(pack_id)
    except PingalaError:
        return None
    spec = next((i for i in summary.get("inputs", []) if i.get("name") == "zone"), None)
    if spec is None or not spec.get("enum"):
        return None
    evidence = record.local.land_use if record.local is not None else None
    return zoning.suggest_zone(spec["enum"], evidence, brief_uses)


def _code_check(record: SiteRecord, pack_id: str | None, zone: str | None) -> dict[str, Any]:
    site = record.site
    applied_pack = (site.get("code_pack") or {}).get("id")
    if pack_id is None:
        pack_id = applied_pack
        if pack_id is None:
            lonlat = record.prepared.lonlat
            ids = {p["id"] for p in catalogue.available()}
            resolved = jurisdiction.resolve(*lonlat, available=ids) if lonlat else None
            pack_id = resolved.code_pack if resolved and resolved.covered else catalogue.GENERIC_ID
    summary = catalogue.require_pack(pack_id)
    applied = pack_id == applied_pack and zone is None
    if applied:
        inputs, derived, evaluation = record.inputs_used, record.derived, record.evaluation
    else:
        explicit = dict(record.inputs_used) if pack_id == applied_pack else {}
        explicit = {k: v for k, v in explicit.items() if k not in record.derived}
        if zone is None and "zone" not in explicit:  # W2a: the zone the site would get
            suggested = _zone_for(record, pack_id)
            zone = suggested.zone if suggested is not None else None
        inputs, derived = constraints.resolve_inputs(
            explicit=explicit,
            zone=zone,
            area_ha=site["area_ha"],
            widest_road_m=widest_road_m(site["context"]),
            boundary=site["boundary"],
        )
        evaluation = constraints.run_pack(pack_id, inputs, site["id"])
    specs = {i["name"]: i for i in summary["inputs"]}
    result: dict[str, Any] = {
        "site_id": site["id"],
        "pack": pack_id,
        "title": summary["title"],
        "version": summary["version"],
        "applied": applied,
        "complete": evaluation is None or evaluation.complete,
        "inputs_used": inputs,
        "derived_inputs": derived,
        "missing_inputs": [],
        "advisories": [],
        "needs_review": [],
        "unmatched": [],
        "unchecked_limits": [],
    }
    if evaluation is not None:
        result["missing_inputs"] = [
            {
                **specs.get(m.name, {"name": m.name, "description": m.name}),
                "rule_ids": list(m.rule_ids),
            }
            for m in evaluation.missing_inputs
        ]
        result["advisories"] = [
            {
                "rule_id": a.rule_id,
                "clause": a.clause,
                "kind": a.kind,
                "value": a.value,
                "unit": a.unit,
                "message": a.message,
            }
            for a in evaluation.advisories
        ]
        result["needs_review"] = list(evaluation.needs_review)
        result["unchecked_limits"] = [
            {
                "rule_id": x.rule_id,
                "clause": x.clause,
                "kind": x.kind,
                "needs": list(x.needs),
                "waiting_for": x.waiting_for,
            }
            for x in evaluation.unchecked_limits
        ]
        result["unmatched"] = list(evaluation.unmatched)
        if summary.get("disclaimer"):
            result["notice"] = summary["disclaimer"]
    else:
        result["notice"] = (
            f"{catalogue.GENERIC_LABEL}. Only the limits you enter (FSI, height, coverage, "
            "setbacks, parking) are applied."
        )
    return result


# ---------------------------------------------------------------------------------------------
# app


def create_app(local_data: LocalDataService | None = None) -> FastAPI:
    app = create_service_app(
        "site",
        mock=False,
        description="Site boundary reading, repair, georeferencing and code constraints.",
    )
    records: dict[str, SiteRecord] = {}
    local_service = local_data if local_data is not None else LocalDataService.from_settings()

    def apply_local(record: SiteRecord) -> None:
        """Copy local data into the SiteContext; fill roads only on a merely confirmed site."""
        site, local = record.site, record.local
        if local is None or local.local_data is None:
            site.pop("local_data", None)
            return
        site["local_data"] = local.local_data
        if site["status"] != "confirmed":
            return
        if not record.roads:
            prepared = record.prepared
            try:
                context = build_context(
                    prepared.geometry, prepared.crs, prepared.basis, local.roads
                )
            except PingalaError:  # a road that doesn't fit is left for the designer to add
                context = build_context(prepared.geometry, prepared.crs, prepared.basis, [])
            context["neighbours"] = local.neighbours
            site["context"] = context
        # RFC-0012: the surrounding streets (and water/rail) the kernel continues into the site,
        # whether or not the designer drew the adjacent roads themselves
        context = site["context"]
        for key, values in (("streets", local.streets), ("features", local.features)):
            if values:
                context[key] = values
            else:
                context.pop(key, None)

    async def start_local(record: SiteRecord) -> None:
        if not local_service.enabled:
            return
        prepared = record.prepared
        record.local = await local_service.start(
            prepared.geometry,
            prepared.crs,
            prepared.basis,
            record.site.get("project_id"),
            org_id=record.org_id,
            site_id=record.site["id"],
        )
        apply_local(record)

    async def refresh_local(record: SiteRecord) -> None:
        if record.local is None or not local_service.enabled:
            return
        prepared = record.prepared
        if await local_service.refresh(record.local, prepared.geometry, prepared.crs):
            apply_local(record)
        elif record.local.local_data is not None:
            record.site["local_data"] = record.local.local_data

    def get(site_id: str) -> SiteRecord:
        record = records.get(site_id)
        if record is None:
            raise not_found("site")
        return record

    def store(
        raw: RawBoundary,
        source: dict[str, Any],
        project_id: str | None,
        crs: str | None,
        units: str | None,
        roads: list[RoadInput],
        org_id: str | None = None,
    ) -> dict[str, Any]:
        prepared = prepare(raw, crs=crs, units=units)
        site_id = new_id()
        site = {
            "id": site_id,
            "project_id": project_id or fid("project:unassigned"),
            "source_file": source,
            "boundary": prepared.boundary,
            "crs": prepared.crs,
            "area_ha": prepared.area_ha,
            "repairs": prepared.repairs,
            "confirmed_by_user": False,
            "context": build_context(prepared.geometry, prepared.crs, prepared.basis, roads),
            "hard_constraints": [],
            "status": "awaiting_confirmation",
        }
        _check(site)
        records[site_id] = SiteRecord(
            site=site,
            raw=raw,
            prepared=prepared,
            crs=crs,
            units=units,
            roads=roads,
            org_id=org_id,
        )
        return site

    @app.post("/sites", status_code=201)
    async def create_site(request: Request) -> JSONResponse:
        content_type = request.headers.get("content-type", "")
        if content_type.startswith("multipart/form-data"):
            max_bytes = get_site_settings().max_upload_bytes
            form = await request.form()
            upload = form.get("file")
            if upload is None or isinstance(upload, str):
                raise unreadable(
                    "multipart request without a 'file' part", "Choose a boundary file to upload."
                )
            data = await upload.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise unreadable(
                    f"file larger than {max_bytes} bytes",
                    f"The file is larger than {max_bytes // (1024 * 1024)} MB. Export only the "
                    "site boundary layer and upload that.",
                )
            name = upload.filename or "boundary"
            raw = read_upload(name, data)

            def field_text(key: str) -> str | None:
                value = form.get(key)
                return value.strip() or None if isinstance(value, str) else None

            project_id = field_text("project_id")
            site = store(
                raw,
                _source(raw.format, name, data),
                project_id if project_id and re.match(ULID, project_id) else None,
                field_text("crs"),
                field_text("units"),
                _roads(field_text("adjacent_roads")),
                field_text("org_id"),
            )
        else:
            try:
                body = SiteBody.model_validate(await request.json())
            except (ValueError, ValidationError) as exc:
                raise PingalaError(
                    "VALIDATION_FAILED",
                    "Send a boundary file, or a JSON body with a 'geometry' polygon.",
                    detail=str(exc)[:300],
                ) from exc
            canonical = json.dumps(body.geometry, sort_keys=True).encode()
            site = store(
                _raw_from_geometry(body.geometry),
                _source("map_pick", "map-pick.geojson", canonical),
                body.project_id,
                body.crs,
                body.units,
                body.adjacent_roads or [],
                body.org_id,
            )
        return respond(request, "SiteContext", site, status_code=201)

    @app.get("/sites/{site_id}")
    async def get_site(site_id: str, request: Request) -> JSONResponse:
        record = get(site_id)
        await refresh_local(record)
        return respond(request, "SiteContext", _check(record.site))

    @app.post("/sites/{site_id}/confirm")
    async def confirm_site(
        site_id: str, request: Request, body: ConfirmBody | None = None
    ) -> JSONResponse:
        record = get(site_id)
        site = record.site
        adjustments = body.adjustments if body else None
        if adjustments is not None and adjustments.model_fields_set:
            raw = record.raw
            crs, units, pin = record.crs, record.units, record.pin
            moved = False
            if adjustments.geometry is not None:
                raw, crs, units, pin, moved = (
                    _raw_from_geometry(adjustments.geometry),
                    None,
                    None,
                    None,
                    True,
                )
            if "crs" in adjustments.model_fields_set:
                crs, moved = adjustments.crs, True
            if "units" in adjustments.model_fields_set:
                units, moved = adjustments.units, True
            if adjustments.map_pin is not None:
                pin, moved = _pin(adjustments.map_pin), True
            prepared = prepare(raw, crs=crs, units=units, pin=pin)
            roads = _context_roads(record, adjustments.adjacent_roads, moved)
            context = build_context(prepared.geometry, prepared.crs, prepared.basis, roads)
            site.update(
                boundary=prepared.boundary,
                crs=prepared.crs,
                area_ha=prepared.area_ha,
                repairs=prepared.repairs,
                context=context,
                hard_constraints=[],
                status="confirmed",
            )
            if adjustments.geometry is not None:
                canonical = json.dumps(adjustments.geometry, sort_keys=True).encode()
                site["source_file"] = _source("map_pick", "map-pick.geojson", canonical)
            for key in ("buildable_envelope", "code_pack", "user_limits"):
                site.pop(key, None)
            record.raw, record.prepared = raw, prepared
            record.crs, record.units, record.pin, record.roads = crs, units, pin, roads
            record.inputs_used, record.derived, record.evaluation = {}, {}, None
            if moved:
                record.local = None
        elif site["status"] != "constrained":
            site["status"] = "confirmed"
        site["confirmed_by_user"] = True
        if record.local is None:
            await start_local(record)
        else:
            await refresh_local(record)
            apply_local(record)
        return respond(request, "SiteContext", _check(site))

    @app.post("/sites/{site_id}/constraints")
    async def apply_constraints(
        site_id: str, body: ConstraintsBody, request: Request
    ) -> JSONResponse:
        record = get(site_id)
        await refresh_local(record)
        site = record.site
        if site["status"] not in ("confirmed", "constrained"):
            raise PingalaError(
                "CONFLICT",
                "Confirm the site boundary before applying code rules. Review the boundary and "
                "choose Confirm.",
            )
        summary = catalogue.require_pack(body.code_pack)
        if body.user_limits:
            errors = list(iter_errors("UserLimits", body.user_limits))
            if errors:
                raise PingalaError(
                    "VALIDATION_FAILED",
                    "Some of your limits don't look right. Check the values and try again.",
                    detail="; ".join(e.message for e in errors[:5]),
                )
        # W2a: the zone the code needs, with where it came from (RFC-0015): the designer's
        # choice, else the land use mapped around the site, else the brief's uses
        zone, zone_basis = body.zone, None
        if zone:
            zone_basis = zoning.user_basis(zone)
        elif body.inputs.get("zone"):
            zone_basis = zoning.user_basis(str(body.inputs["zone"]))
        else:
            suggested = _zone_for(record, body.code_pack, tuple(body.brief_uses or ()))
            if suggested is not None:
                zone, zone_basis = suggested.zone, suggested.basis
        inputs, derived = constraints.resolve_inputs(
            explicit=body.inputs,
            zone=zone,
            area_ha=site["area_ha"],
            widest_road_m=widest_road_m(site["context"]),
            boundary=site["boundary"],
        )
        constraints.check_inputs(summary, inputs)
        evaluation = constraints.run_pack(body.code_pack, inputs, site_id)
        user_id = body.actor_user_id or fid("user:site-author")
        merged = constraints.merge(
            [
                *(evaluation.hard_constraints if evaluation else []),
                *(evaluation.design_constraints if evaluation else []),
                *constraints.user_constraints(site_id, body.user_limits or {}, user_id),
            ]
        )
        envelope = constraints.buildable_envelope(shape(site["boundary"]), merged)
        merged = constraints.with_envelope_cap(site_id, merged, envelope)
        code_pack: dict[str, Any] = {
            "id": body.code_pack,
            "version": summary["version"],
            "inputs": inputs,
        }
        if zone:
            code_pack["zone"] = zone
        if zone_basis is not None:
            code_pack["zone_basis"] = zone_basis
        site.update(
            hard_constraints=merged,
            buildable_envelope=envelope,
            code_pack=code_pack,
            status="constrained",
        )
        site.pop("user_limits", None)
        if body.user_limits:
            site["user_limits"] = body.user_limits
        record.inputs_used, record.derived, record.evaluation = inputs, derived, evaluation
        if record.local is not None and local_service.enabled:
            # the designer is told later if verified data changes these limits (FR-025)
            await local_service.register_usage(
                record.local,
                record.prepared.geometry,
                record.prepared.crs,
                code_pack=body.code_pack,
                inputs=inputs,
            )
        response = respond(request, "SiteContext", _check(site))
        missing = [m.name for m in evaluation.missing_inputs] if evaluation else []
        response.headers[MISSING_INPUTS_HEADER] = ",".join(missing)
        return response

    @app.get("/sites/{site_id}/code-check")
    async def code_check(
        site_id: str,
        code_pack: str | None = Query(default=None, max_length=40),
        zone: str | None = Query(default=None, max_length=40),
    ) -> dict[str, Any]:
        record = get(site_id)
        await refresh_local(record)
        return _code_check(record, code_pack, zone)

    @app.get("/sites/{site_id}/suggestions")
    async def suggestions(site_id: str) -> dict[str, Any]:
        return _suggestions(get(site_id))

    @app.get("/codepacks")
    async def list_codepacks() -> list[dict[str, Any]]:
        return catalogue.available()

    return app
