"""M6 Site contract (module-interfaces.md)."""

from __future__ import annotations

import json
from typing import Any, ClassVar

from pingala_common.testing.contract import ContractClient, ContractSuite
from shapely.geometry import shape

X0, Y0 = 373_000.0, 2_046_000.0


def rect(w: float, h: float, *, closed: bool = True) -> dict[str, Any]:
    ring = [[X0, Y0], [X0 + w, Y0], [X0 + w, Y0 + h], [X0, Y0 + h]]
    if closed:
        ring.append([X0, Y0])
    return {"type": "Polygon", "coordinates": [ring]}


class SiteContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_site.mock:create_app",
        "real": "pingala_site.app:create_app",
    }

    async def upload(self, client: ContractClient, geometry: dict[str, Any]) -> dict[str, Any]:
        site: dict[str, Any] = await client.call(
            "POST", "/sites", expect=201, ups="SiteContext", json={"geometry": geometry}
        )
        assert site["status"] == "awaiting_confirmation" and not site["confirmed_by_user"]
        return site

    async def test_geometry_upload_repairs_open_ring(self, client: ContractClient) -> None:
        site = await self.upload(client, rect(400, 300, closed=False))
        assert site["area_ha"] == 12.0
        assert "closed_ring" in {r["type"] for r in site["repairs"]}

    async def test_self_intersecting_boundary_is_made_valid(self, client: ContractClient) -> None:
        bowtie = {
            "type": "Polygon",
            "coordinates": [
                [[X0, Y0], [X0 + 400, Y0 + 400], [X0 + 400, Y0], [X0, Y0 + 400], [X0, Y0]]
            ],
        }
        site = await self.upload(client, bowtie)
        assert "made_valid" in {r["type"] for r in site["repairs"]}
        assert shape(site["boundary"]).is_valid

    async def test_geojson_file_upload(self, client: ContractClient) -> None:
        feature = {"type": "Feature", "properties": {}, "geometry": rect(250, 200)}
        files = {"file": ("site.geojson", json.dumps(feature).encode(), "application/geo+json")}
        site = await client.call("POST", "/sites", expect=201, ups="SiteContext", files=files)
        assert site["source_file"]["format"] == "geojson"
        assert site["source_file"]["checksum"].startswith("sha256:")

    async def test_kml_file_upload(self, client: ContractClient) -> None:
        kml = (
            "<kml><Placemark><Polygon><outerBoundaryIs><LinearRing><coordinates>"
            "73.8550,18.5190 73.8580,18.5190 73.8580,18.5215 73.8550,18.5215 73.8550,18.5190"
            "</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></kml>"
        )
        files = {"file": ("site.kml", kml.encode(), "application/vnd.google-earth.kml+xml")}
        site = await client.call("POST", "/sites", expect=201, ups="SiteContext", files=files)
        assert site["crs"] == "EPSG:4326" and 5 < site["area_ha"] < 10

    async def test_out_of_range_area(self, client: ContractClient) -> None:
        for w, h in ((50, 50), (1000, 1000)):  # 0.25 ha, 100 ha
            problem = await client.problem(
                "POST",
                "/sites",
                expect=422,
                code="SITE_OUT_OF_RANGE",
                json={"geometry": rect(w, h)},
            )
            assert "0.5 and 50 ha" in problem["message"]

    async def test_unreadable_files(self, client: ContractClient) -> None:
        for name, data in (("site.txt", b"hello"), ("site.geojson", b"{not json"), ("a.dxf", b"")):
            await client.problem(
                "POST",
                "/sites",
                expect=422,
                code="BOUNDARY_UNREADABLE",
                files={"file": (name, data, "application/octet-stream")},
            )

    async def test_confirm_then_constrain(self, client: ContractClient) -> None:
        site = await self.upload(client, rect(400, 300))
        await client.problem(
            "POST",
            f"/sites/{site['id']}/constraints",
            expect=409,
            code="CONFLICT",
            json={"code_pack": "udcpr"},
        )
        confirmed = await client.call(
            "POST", f"/sites/{site['id']}/confirm", expect=200, ups="SiteContext", json={}
        )
        assert confirmed["status"] == "confirmed" and confirmed["confirmed_by_user"]
        constrained = await client.call(
            "POST",
            f"/sites/{site['id']}/constraints",
            expect=200,
            ups="SiteContext",
            json={"code_pack": "udcpr", "zone": "residential", "user_limits": {"height_max_m": 24}},
        )
        assert constrained["status"] == "constrained"
        by_kind = {c["kind"]: c for c in constrained["hard_constraints"]}
        height = by_kind["height_max"]
        assert height["value"] == 24 and height["provenance"]["source"] == "user"
        assert height["strictest_of"], "merged constraints record what they replaced"
        assert by_kind["fsi_max"]["provenance"]["source"] == "code"
        envelope = constrained["buildable_envelope"]
        assert envelope["height_cap_m"] == 24
        assert shape(envelope["footprint"]).within(shape(constrained["boundary"]))

    async def test_invalid_code_pack(self, client: ContractClient) -> None:
        site = await self.upload(client, rect(400, 300))
        await client.call("POST", f"/sites/{site['id']}/confirm", expect=200)
        await client.problem(
            "POST",
            f"/sites/{site['id']}/constraints",
            expect=422,
            code="VALIDATION_FAILED",
            json={"code_pack": "nyc-zoning"},
        )

    async def test_codepacks(self, client: ContractClient) -> None:
        packs = await client.call("GET", "/codepacks", expect=200)
        assert {p["id"] for p in packs} == {"udcpr", "gdcr", "generic"}

    async def test_unknown_site(self, client: ContractClient) -> None:
        await client.problem(
            "GET", "/sites/01ARZ3NDEKTSV4RRFFQ69G5FAV", expect=404, code="NOT_FOUND"
        )


class TestSiteContract(SiteContract):
    pass
