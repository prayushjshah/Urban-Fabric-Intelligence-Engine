"""Population stages (T062): GHS-POP (JRC) window read and WorldPop from an operator mirror.

``GhslPopulationStage`` (default)
    GHS-POP R2023A, 100 m, Mollweide, epoch 2025 (modelled from census + built-up surface). Same
    tile grid and range-readable zip tiles as GHS-BUILT-H, so only the cell's pixels are fetched.
    The cell estimate is the overlap-weighted sum of pixel counts (people per 100 m pixel x share
    of the pixel inside the cell). Licence CC BY 4.0 (JRC copyright notice).

``WorldPopStage``
    WorldPop 100 m constrained population (Global 2015-2030 R2025A, or the 2020 constrained
    release).
    WorldPop's server (``data.worldpop.org``) ignores HTTP range requests and national files are
    very large (India 2025 constrained: 742 MB), so this stage does **not** download by default. An
    operator places the national GeoTIFF under ``<data_root>/mirrors/worldpop/`` (or passes
    ``raster_path``); the stage then window-reads it locally. With no file it returns
    ``missing=True`` with a plain message. Licence CC BY 4.0.

Both are modelled estimates and are flagged as such.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    WindowRead,
    build_result,
    cell_dir,
    gdal_path,
    metres_per_degree,
    read_cell_window,
    read_json,
    rnd,
    settings_value,
    target_exists,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult
from pingala_datahub.stages.ghsl_height import GHSL_BASE, cell_ghsl_tiles, merge_reads

PAYLOAD_VERSION = "1"
GHS_POP_PRODUCT = "GHS_POP_E{epoch}_GLOBE_R2023A_54009_100"
GHS_POP_URL = (
    GHSL_BASE + "/GHS_POP_GLOBE_R2023A/{product}/V1-0/tiles/{product}_V1_0_R{row}_C{col}.zip"
)


def population_summary(read: WindowRead, cell: Cell) -> dict[str, Any]:
    import numpy as np

    inside = read.weights > 0
    valid = inside & ~np.isnan(read.data)
    if not valid.any():
        return {}
    people = float((read.data[valid] * read.weights[valid]).sum())
    mx, my = metres_per_degree((cell.bbox[1] + cell.bbox[3]) / 2)
    area_ha = (cell.bbox[2] - cell.bbox[0]) * mx * (cell.bbox[3] - cell.bbox[1]) * my / 10_000
    return {
        "population_estimate": rnd(people, 0),
        "density_per_ha": rnd(people / area_ha, 1) if area_ha else None,
        "cell_area_ha": rnd(area_ha, 2),
        "pixel_max_people": rnd(float(np.nanmax(read.data[valid])), 1),
        "valid_share": rnd(float(read.weights[valid].sum() / read.weights[inside].sum()), 4),
        "population_estimated": True,
    }


def _item(payload: dict[str, Any], prefix: str, method: str) -> list[StageItem]:
    if not payload.get("summary"):
        return []
    return [
        StageItem(
            external_ref=f"{prefix}:{payload['cell']}",
            geometry=None,
            attributes=dict(payload["summary"]),
            estimation={
                "method": method,
                "inputs": {"source": payload.get("inputs")},
                "confidence": None,
            },
        )
    ]


class GhslPopulationStage(Stage):
    source_id = "ghsl"
    layer = "population"
    speed = "heavy"
    licence = "CC BY 4.0 (European Commission JRC, GHSL open data)"
    terms_url = (
        "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_POP_GLOBE_R2023A/copyright.txt"
    )
    attribution = (
        "European Commission, Joint Research Centre (JRC): GHS-POP R2023A "
        "(Schiavina et al. 2023), CC BY 4.0"
    )
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=30)

    def __init__(
        self, *, epoch: int = 2025, url_template: str = GHS_POP_URL, http: PoliteHttp | None = None
    ) -> None:
        self.epoch = epoch
        self.product = GHS_POP_PRODUCT.format(epoch=epoch)
        self.url_template = url_template
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)

    def source_version(self) -> str:
        return f"GHS-POP R2023A E{self.epoch} V1-0"

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        path = (
            cell_dir(cache_dir, self.source_id, cell)
            / f"payload-v{PAYLOAD_VERSION}-e{self.epoch}.json"
        )
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            reads, used = [], []
            for row, col in cell_ghsl_tiles(cell):
                target = self.url_template.format(product=self.product, row=row, col=col)
                if not target_exists(self.http, target):
                    continue
                inner = (
                    f"{self.product}_V1_0_R{row}_C{col}.tif" if target.endswith(".zip") else None
                )
                self.http.wait_turn()
                read = read_cell_window(gdal_path(target, inner), cell)
                if read is not None:
                    reads.append(read)
                    used.append(f"R{row}_C{col}")
            merged = merge_reads(reads)
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "inputs": {"product": self.product, "tiles": used},
                "summary": population_summary(merged, cell) if merged else {},
            }
            write_json(path, payload)
        items = _item(
            payload,
            "ghsl",
            f"GHS-POP R2023A epoch {self.epoch} (100 m, modelled), overlap-weighted pixel sum",
        )
        missing = not items
        s = payload["summary"]
        msg = (
            "GHS-POP has no population grid for this cell."
            if missing
            else f"About {int(s['population_estimate'])} residents (modelled {self.epoch}, "
            f"{s['density_per_ha']} per ha)."
        )
        return build_result(
            self,
            cell,
            payload=payload,
            payload_path=path,
            cache_dir=cache_dir,
            items=items,
            source_version=self.source_version(),
            missing=missing,
            message=msg,
        )


class WorldPopStage(Stage):
    source_id = "worldpop"
    layer = "population"
    speed = "heavy"
    licence = "CC BY 4.0 (WorldPop)"
    terms_url = "https://www.worldpop.org/sdi/introduction/"
    attribution = (
        "WorldPop (www.worldpop.org), University of Southampton — Global 100 m "
        "constrained population, CC BY 4.0"
    )
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=5)

    def __init__(
        self,
        *,
        raster_path: str | None = None,
        release: str = "R2025A 2025 constrained",
        mirror_dir: str | None = None,
        http: PoliteHttp | None = None,
    ) -> None:
        self.raster_path = raster_path
        self.release = release
        root = settings_value("data_root", "data")
        self.mirror_dir = Path(mirror_dir) if mirror_dir else Path(root) / "mirrors" / "worldpop"
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)

    def source_version(self) -> str:
        return f"WorldPop {self.release}"

    def _rasters(self) -> list[str]:
        if self.raster_path:
            return [self.raster_path]
        if self.mirror_dir.is_dir():
            return [str(p) for p in sorted(self.mirror_dir.glob("*.tif"))]
        return []

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        rasters = self._rasters()
        raster = rasters[0] if rasters else None
        path = cell_dir(cache_dir, self.source_id, cell) / f"payload-v{PAYLOAD_VERSION}.json"
        if rasters and path.exists() and not refresh:
            payload = read_json(path)
        else:
            summary: dict[str, Any] = {}
            name = None
            for candidate in rasters:  # national files: use the first one covering the cell
                read = read_cell_window(gdal_path(candidate), cell)
                summary = population_summary(read, cell) if read is not None else {}
                if summary:
                    name = Path(candidate).name
                    break
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "inputs": {"file": name, "release": self.release},
                "summary": summary,
            }
            if not rasters:
                path = path.with_name("payload-none.json")
            write_json(path, payload)
        items = _item(
            payload,
            "worldpop",
            f"WorldPop {self.release} (100 m, modelled), overlap-weighted pixel sum",
        )
        missing = not items
        if raster is None:
            msg = (
                "WorldPop file not available: WorldPop does not allow partial downloads and the "
                "national file is very large. Ask a data admin to place it in "
                f"{self.mirror_dir.as_posix()}."
            )
        elif missing:
            msg = "The WorldPop file does not cover this cell."
        else:
            people = int(payload["summary"]["population_estimate"])
            msg = f"About {people} residents (WorldPop, modelled)."
        return build_result(
            self,
            cell,
            payload=payload,
            payload_path=path,
            cache_dir=cache_dir,
            items=items,
            source_version=self.source_version(),
            missing=missing,
            message=msg,
        )
