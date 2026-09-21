"""M6 Site mock (T032).

Endpoints (contracts/module-interfaces.md, M6):

- ``POST /sites``: multipart ``file`` (DXF/DWG/3DM/KML/GeoJSON) or JSON ``{geometry}`` →
  ``SiteContext`` (``awaiting_confirmation``) with the repairs that were applied.
  Areas outside 0.5-50 ha → ``422 SITE_OUT_OF_RANGE``; unreadable files →
  ``422 BOUNDARY_UNREADABLE``.
- ``GET /sites/{id}``: the stored ``SiteContext``.
- ``POST /sites/{id}/confirm``: ``{adjustments?: {geometry}}`` → ``confirmed``.
- ``POST /sites/{id}/constraints``: ``{code_pack, zone?, user_limits?}`` → ``constrained`` with
  ``hard_constraints`` (strictest of code and user limits) and ``buildable_envelope``.
- ``GET /codepacks``: available packs and their required inputs.

GeoJSON and KML boundaries are really read and repaired (close rings, make valid). CAD formats
(DXF, DWG, 3DM) are *not* parsed by the mock: it substitutes the GS-01 fixture boundary and says
so in the ``X-Pingala-Mock-Note`` response header. Real readers arrive with T061-T063.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import PurePath
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_common.geometry import area_ha, is_geographic, to_geojson
from pingala_common.service import create_service_app, respond
from pingala_common.storage import sha256_bytes
from pingala_schema import iter_errors, new_id
from pingala_schema.factories import fid, prov_code, site_context
from pydantic import BaseModel, Field, ValidationError
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.validation import make_valid

from pingala_site import zoning

MIN_HA, MAX_HA = 0.5, 50.0
PROJECTED_CRS = "EPSG:32643"
M_PER_DEG = 111_320.0
ULID = r"^[0-9A-HJKMNP-TV-Z]{26}$"
BriefUse = Literal["residential", "commercial", "civic", "mixed", "industrial"]

CAD_FORMATS = {".dxf": "dxf", ".dwg": "dwg", ".3dm": "3dm"}

CODEPACKS: list[dict[str, Any]] = [
    {
        "id": "dcpr",
        "version": "2034.2026-05",
        "title": "Greater Mumbai DCPR 2034",
        "required_inputs": ["area_type", "zone", "road_width_m"],
        "zones": ["residential", "commercial", "industrial"],
    },
    {
        "id": "udcpr",
        "version": "2020.1",
        "title": "Maharashtra UDCPR 2020",
        "required_inputs": ["zone", "road_width_m"],
        "zones": ["residential", "commercial", "mixed"],
    },
    {
        "id": "gdcr",
        "version": "2017.1",
        "title": "Gujarat GDCR 2017",
        "required_inputs": ["zone", "road_width_m"],
        "zones": ["residential", "commercial", "mixed"],
    },
    {
        "id": "generic",
        "version": "0.1.0",
        "title": "Generic limits (no local code)",
        "required_inputs": [],
        "zones": [],
    },
]

#: Mock rule tables: kind -> (value, unit, clause). Real packs live in libs/codepacks (T0xx).
CODE_TABLES: dict[str, dict[str, tuple[float, str, str]]] = {
    "dcpr": {
        "fsi_max": (2.4, "ratio", "Reg. 30(A), Table 12, column 7"),
        "setback_front": (3.0, "m", "Mock value"),
    },
    "udcpr": {
        "fsi_max": (2.5, "ratio", "Table 6-G (road width 18-24 m)"),
        "height_max": (70.0, "m", "Reg. 9.2"),
        "coverage_max": (0.5, "share", "Reg. 6.3"),
        "setback_front": (3.0, "m", "Reg. 6.4.1"),
        "parking_min": (1.0, "spaces_per_100m2", "Table 8-A"),
    },
    "gdcr": {
        "fsi_max": (1.8, "ratio", "Table 6.1"),
        "height_max": (45.0, "m", "Reg. 13.1"),
        "coverage_max": (0.6, "share", "Reg. 13.4"),
        "setback_front": (4.5, "m", "Reg. 13.2"),
        "parking_min": (1.2, "spaces_per_100m2", "Reg. 14.1"),
    },
    "generic": {
        "fsi_max": (2.0, "ratio", "Generic default"),
        "height_max": (30.0, "m", "Generic default"),
        "setback_front": (3.0, "m", "Generic default"),
    },
}

#: user limit field -> (constraint kind, unit, "max" if lower is stricter else "min")
USER_LIMIT_KINDS: dict[str, tuple[str, str, str]] = {
    "fsi_max": ("fsi_max", "ratio", "max"),
    "height_max_m": ("height_max", "m", "max"),
    "ground_coverage_max": ("coverage_max", "share", "max"),
    "setback_front_m": ("setback_front", "m", "min"),
    "setback_side_m": ("setback_side", "m", "min"),
    "setback_rear_m": ("setback_rear", "m", "min"),
    "parking_min_per_100m2": ("parking_min", "spaces_per_100m2", "min"),
}


class GeometryBody(BaseModel):
    geometry: dict[str, Any]
    project_id: str | None = Field(default=None, pattern=ULID)


class Adjustments(BaseModel):
    geometry: dict[str, Any] | None = None


class ConfirmBody(BaseModel):
    adjustments: Adjustments | None = None


class ConstraintsBody(BaseModel):
    code_pack: Literal["dcpr", "udcpr", "gdcr", "generic"]
    zone: str | None = None
    user_limits: dict[str, Any] | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    actor_user_id: str | None = Field(default=None, pattern=ULID)
    #: W2a: the brief's uses, for the zone where no land use is known
    brief_uses: list[BriefUse] | None = Field(default=None, max_length=5)


# ---------------------------------------------------------------------------------------------
# Boundary reading and repair


def unreadable(detail: str, hint: str = "") -> PingalaError:
    return PingalaError(
        "BOUNDARY_UNREADABLE",
        "We couldn't read a site boundary from this file. "
        + (
            hint
            or "Export the boundary as a single closed polygon in DXF or GeoJSON and try again."
        ),
        detail=detail,
    )


def geometry_from_geojson(data: Any) -> dict[str, Any]:
    if isinstance(data, dict) and data.get("type") == "FeatureCollection":
        for feature in data.get("features") or []:
            geometry = (feature or {}).get("geometry") or {}
            if geometry.get("type") in ("Polygon", "MultiPolygon"):
                return dict(geometry)
        raise unreadable("no Polygon feature in FeatureCollection")
    if isinstance(data, dict) and data.get("type") == "Feature":
        return geometry_from_geojson(data.get("geometry"))
    if isinstance(data, dict) and data.get("type") in ("Polygon", "MultiPolygon"):
        return dict(data)
    raise unreadable("GeoJSON has no Polygon or MultiPolygon")


def geometry_from_kml(text: str) -> dict[str, Any]:
    match = re.search(r"<coordinates>(.*?)</coordinates>", text, flags=re.S | re.I)
    if not match:
        raise unreadable("no <coordinates> in KML")
    ring = []
    for token in match.group(1).split():
        parts = token.split(",")
        try:
            ring.append([float(parts[0]), float(parts[1])])
        except (IndexError, ValueError) as exc:
            raise unreadable(f"bad KML coordinate {token!r}") from exc
    return {"type": "Polygon", "coordinates": [ring]}


def _close_rings(geometry: dict[str, Any], repairs: list[dict[str, str]]) -> dict[str, Any]:
    polygons = (
        geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    )
    closed_any = False
    for polygon in polygons:
        for ring in polygon:
            if len(ring) >= 3 and list(ring[0]) != list(ring[-1]):
                ring.append(list(ring[0]))
                closed_any = True
    if closed_any:
        repairs.append(
            {
                "type": "closed_ring",
                "description": "Closed an open boundary so it forms a complete shape.",
            }
        )
    return geometry


def prepare_boundary(
    raw: dict[str, Any],
) -> tuple[dict[str, Any], str, float, list[dict[str, str]]]:
    """Close, make valid and measure a boundary. Returns ``(geometry, crs, area_ha, repairs)``."""
    if not isinstance(raw, dict) or raw.get("type") not in ("Polygon", "MultiPolygon"):
        raise unreadable(
            "geometry must be a Polygon or MultiPolygon",
            "Draw or upload a single closed site boundary.",
        )
    repairs: list[dict[str, str]] = []
    try:
        geometry = _close_rings(copy.deepcopy(raw), repairs)
        geom = shape(geometry)
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise unreadable(
            f"invalid coordinates: {exc}", "Check that the boundary is a closed polygon."
        ) from exc
    if not geom.is_valid:
        fixed = make_valid(geom)
        parts = [
            g for g in getattr(fixed, "geoms", [fixed]) if isinstance(g, Polygon | MultiPolygon)
        ]
        polys = [p for g in parts for p in (g.geoms if isinstance(g, MultiPolygon) else [g])]
        if not polys:
            raise unreadable("boundary has no area after repair")
        geom = polys[0] if len(polys) == 1 else MultiPolygon(polys)
        repairs.append(
            {
                "type": "made_valid",
                "description": "Fixed edges that crossed each other so the boundary is valid.",
            }
        )
    if isinstance(geom, MultiPolygon) and len(geom.geoms) == 1:
        geom = geom.geoms[0]
    geographic = is_geographic(geometry)
    out = to_geojson(geom, ndigits=7 if geographic else 3)
    size = round(area_ha(out), 3)
    if not MIN_HA <= size <= MAX_HA:
        raise PingalaError(
            "SITE_OUT_OF_RANGE",
            f"This site is {size:,.2f} ha. Pingala works with sites between 0.5 and 50 ha. "
            + (
                "Draw a larger boundary, or check the drawing units."
                if size < MIN_HA
                else "Split the site into smaller parts, or check the drawing units."
            ),
            detail=f"area_ha={size}",
        )
    return out, ("EPSG:4326" if geographic else PROJECTED_CRS), size, repairs


def synth_context(geometry: dict[str, Any]) -> dict[str, Any]:
    """Mock surroundings: one road along the southern edge with an access point."""
    minx, miny, maxx, _ = shape(geometry).bounds
    geographic = is_geographic(geometry)
    offset = 9 / M_PER_DEG if geographic else 9.0
    nd = 7 if geographic else 3
    return {
        "adjacent_roads": [
            {
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [round(minx, nd), round(miny - offset, nd)],
                        [round(maxx, nd), round(miny - offset, nd)],
                    ],
                },
                "width_m": 18.0,
                "width_estimated": True,
                "class": "arterial",
            }
        ],
        "access_points": [
            {"type": "Point", "coordinates": [round((minx + maxx) / 2, nd), round(miny, nd)]}
        ],
        "neighbours": [],
        "trees": [],
        "easements": [],
    }


# ---------------------------------------------------------------------------------------------
# Constraints


def build_constraints(
    site: dict[str, Any], body: ConstraintsBody
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    site_id = site["id"]
    user_id = body.actor_user_id or fid("user:site-author")
    code: dict[str, dict[str, Any]] = {}
    for kind, (value, unit, clause) in CODE_TABLES[body.code_pack].items():
        code[kind] = {
            "id": fid(f"hc:{site_id}:{kind}:code"),
            "kind": kind,
            "value": value,
            "unit": unit,
            "applies_to": {"scope": "site"},
            "provenance": prov_code(body.code_pack, clause),
        }
    limits = body.user_limits or {}
    for field, raw in limits.items():
        if field not in USER_LIMIT_KINDS or not isinstance(raw, int | float):
            continue
        kind, unit, direction = USER_LIMIT_KINDS[field]
        user = {
            "id": fid(f"hc:{site_id}:{kind}:user"),
            "kind": kind,
            "value": float(raw),
            "unit": unit,
            "applies_to": {"scope": "site"},
            "provenance": {"source": "user", "user_ref": {"user_id": user_id}},
        }
        existing = code.get(kind)
        if existing is None:
            code[kind] = user
            continue
        user_stricter = (
            (raw < existing["value"]) if direction == "max" else (raw > existing["value"])
        )
        winner, loser = (user, existing) if user_stricter else (existing, user)
        winner["strictest_of"] = [loser["id"]]
        code[kind] = winner
    constraints = [code[k] for k in sorted(code)]

    setback = max((c["value"] for c in constraints if c["kind"].startswith("setback")), default=0.0)
    geographic = site["crs"] == "EPSG:4326"
    distance = setback / M_PER_DEG if geographic else setback
    inner = (
        shape(site["boundary"]).buffer(-distance, join_style="mitre")
        if distance
        else shape(site["boundary"])
    )
    if inner.is_empty:
        raise PingalaError(
            "VALIDATION_FAILED",
            f"A {setback:g} m setback leaves no buildable area on this site. Reduce the setback "
            "or check the site boundary.",
        )
    polygons = list(inner.geoms) if isinstance(inner, MultiPolygon) else [inner]
    footprint = to_geojson(MultiPolygon(polygons), ndigits=7 if geographic else 3)
    height = next((c["value"] for c in constraints if c["kind"] == "height_max"), 300.0)
    return constraints, {"footprint": footprint, "height_cap_m": height}


# ---------------------------------------------------------------------------------------------
# App


def _check(site: dict[str, Any]) -> dict[str, Any]:
    errors = [
        f"{'/'.join(map(str, e.absolute_path))}: {e.message}"
        for e in iter_errors("SiteContext", site)
    ]
    if errors:  # a mock bug, never user error
        raise PingalaError(
            "INTERNAL", "We couldn't prepare this site. Try again.", detail="; ".join(errors[:3])
        )
    return site


def create_app() -> FastAPI:
    app = create_service_app("site", mock=True)
    sites: dict[str, dict[str, Any]] = {}

    def get(site_id: str) -> dict[str, Any]:
        site = sites.get(site_id)
        if site is None:
            raise not_found("site")
        return site

    def new_site(
        geometry: dict[str, Any],
        project_id: str | None,
        source: dict[str, Any],
        repairs_extra: list[Any],
    ) -> dict[str, Any]:
        boundary, crs, size, repairs = prepare_boundary(geometry)
        site_id = new_id()
        site = {
            "id": site_id,
            "project_id": project_id or fid("project:demo"),
            "source_file": source,
            "boundary": boundary,
            "crs": crs,
            "area_ha": size,
            "repairs": repairs_extra + repairs,
            "confirmed_by_user": False,
            "context": synth_context(boundary),
            "hard_constraints": [],
            "status": "awaiting_confirmation",
        }
        sites[site_id] = _check(site)
        return site

    @app.post("/sites", status_code=201)
    async def create_site(request: Request) -> JSONResponse:
        content_type = request.headers.get("content-type", "")
        headers: dict[str, str] = {}
        if content_type.startswith("multipart/form-data"):
            form = await request.form()
            upload = form.get("file")
            project_id = form.get("project_id")
            if upload is None or isinstance(upload, str):
                raise unreadable(
                    "multipart request without a 'file' part", "Choose a boundary file to upload."
                )
            data = await upload.read()
            name = upload.filename or "boundary"
            if not data:
                raise unreadable("empty file", "The file is empty. Export the boundary again.")
            suffix = PurePath(name).suffix.lower()
            source = {
                "format": "geojson",
                "uri": f"mock://uploads/{name}",
                "checksum": sha256_bytes(data),
            }
            extra: list[dict[str, str]] = []
            if suffix in (".geojson", ".json"):
                try:
                    geometry = geometry_from_geojson(json.loads(data))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise unreadable(f"invalid JSON: {exc}") from exc
            elif suffix == ".kml":
                source["format"] = "kml"
                geometry = geometry_from_kml(data.decode("utf-8", errors="replace"))
            elif suffix in CAD_FORMATS:
                source["format"] = CAD_FORMATS[suffix]
                fixture = site_context("GS-01", status="awaiting_confirmation")
                geometry = fixture["boundary"]
                extra = fixture["repairs"]
                headers["X-Pingala-Mock-Note"] = (
                    f"{suffix} files are not parsed by the site mock; "
                    "the GS-01 sample boundary was used."
                )
            else:
                raise unreadable(
                    f"unsupported extension {suffix!r}",
                    f"We can't read '{suffix or name}' files. "
                    "Upload DXF, DWG, 3DM, KML or GeoJSON.",
                )
            pid = project_id if isinstance(project_id, str) and re.match(ULID, project_id) else None
            site = new_site(geometry, pid, source, extra)
        else:
            try:
                body = GeometryBody.model_validate(await request.json())
            except (ValueError, ValidationError) as exc:
                raise PingalaError(
                    "VALIDATION_FAILED",
                    "Send a boundary file, or a JSON body with a 'geometry' polygon.",
                    detail=str(exc)[:300],
                ) from exc
            canonical = json.dumps(body.geometry, sort_keys=True).encode()
            source = {
                "format": "map_pick",
                "uri": "mock://map-pick",
                "checksum": sha256_bytes(canonical),
            }
            site = new_site(body.geometry, body.project_id, source, [])
        response = respond(request, "SiteContext", site, status_code=201)
        response.headers.update(headers)
        return response

    @app.get("/sites/{site_id}")
    async def get_site(site_id: str, request: Request) -> JSONResponse:
        return respond(request, "SiteContext", get(site_id))

    @app.post("/sites/{site_id}/confirm")
    async def confirm_site(
        site_id: str, request: Request, body: ConfirmBody | None = None
    ) -> JSONResponse:
        site = get(site_id)
        adjustments = body.adjustments if body else None
        if adjustments and adjustments.geometry is not None:
            boundary, crs, size, repairs = prepare_boundary(adjustments.geometry)
            site.update(
                boundary=boundary,
                crs=crs,
                area_ha=size,
                context=synth_context(boundary),
                hard_constraints=[],
                repairs=[*site["repairs"], *repairs],
            )
            site.pop("buildable_envelope", None)
            site["status"] = "confirmed"
        elif site["status"] != "constrained":
            site["status"] = "confirmed"
        site["confirmed_by_user"] = True
        return respond(request, "SiteContext", _check(site))

    @app.post("/sites/{site_id}/constraints")
    async def apply_constraints(
        site_id: str, body: ConstraintsBody, request: Request
    ) -> JSONResponse:
        site = get(site_id)
        if site["status"] not in ("confirmed", "constrained"):
            raise PingalaError(
                "CONFLICT",
                "Confirm the site boundary before applying code rules. Review the boundary and "
                "choose Confirm.",
            )
        if body.user_limits:
            errors = list(iter_errors("UserLimits", body.user_limits))
            if errors:
                raise PingalaError(
                    "VALIDATION_FAILED",
                    "Some of your limits don't look right. Check the values and try again.",
                    detail="; ".join(e.message for e in errors[:5]),
                )
        constraints, envelope = build_constraints(site, body)
        pack = next(p for p in CODEPACKS if p["id"] == body.code_pack)
        code_pack: dict[str, Any] = {
            "id": body.code_pack,
            "version": pack["version"],
            "inputs": body.inputs,
        }
        if body.zone:
            code_pack["zone"] = body.zone
            code_pack["zone_basis"] = zoning.user_basis(body.zone)
        elif "zone" in pack.get("required_inputs", []) and body.brief_uses:
            # W2a (RFC-0015): the mock has no land-use data, so the brief's uses set the zone
            suggested = zoning.suggest_zone(pack.get("zones", []), None, body.brief_uses)
            if suggested is not None:
                code_pack["zone"], code_pack["zone_basis"] = suggested.zone, suggested.basis
        site.update(
            hard_constraints=constraints,
            buildable_envelope=envelope,
            code_pack=code_pack,
            status="constrained",
        )
        if body.user_limits:
            site["user_limits"] = body.user_limits
        return respond(request, "SiteContext", _check(site))

    @app.get("/codepacks")
    async def list_codepacks() -> list[dict[str, Any]]:
        return CODEPACKS

    return app
