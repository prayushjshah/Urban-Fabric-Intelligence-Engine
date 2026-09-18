"""Shared plumbing for the heavy and registry stages (US5): polite HTTP, disk cache, checksums,
raster window reads and result assembly.

Kept private (``_``) so the public stage contract stays ``stages.base``. Nothing here performs
estimation or interpretation; it only moves bytes politely and reproducibly.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from pingala_common.storage import LocalStorage

from pingala_datahub.cells import METRES_PER_DEG_LAT, Cell
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

DEFAULT_USER_AGENT = "Pingala-datahub/0.1 (+internal urban data collection)"


class SourceUnavailable(RuntimeError):
    """The source could not be reached or refused the request (not the same as 'no data')."""


class MissingDependency(RuntimeError):
    """An optional heavy dependency is not installed."""


def require(module: str, extra: str = "heavy") -> Any:
    """Import an optional dependency lazily with a plain-language error."""
    import importlib

    try:
        return importlib.import_module(module)
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise MissingDependency(
            f"This data layer needs the optional package '{module}'. Install the Data Hub heavy "
            f"extras with: uv sync --all-packages --extra {extra}"
        ) from exc


def settings_value(name: str, default: Any = None) -> Any:
    """Read one setting without making stages depend on a fully configured environment."""
    try:
        from pingala_common.config import get_settings

        value = getattr(get_settings(), name, default)
    except Exception:
        value = default
    if value is None:
        return default
    if hasattr(value, "get_secret_value"):
        value = value.get_secret_value()
    return value


def user_agent() -> str:
    ua = str(settings_value("ingest_user_agent", DEFAULT_USER_AGENT))
    if "@" in ua:  # never send a personal e-mail address to a provider
        return DEFAULT_USER_AGENT
    return ua


# --------------------------------------------------------------------------------------- checksums


def canonical_bytes(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def checksum_of(payload: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(payload)).hexdigest()


def rnd(value: float | None, digits: int = 3) -> float | None:
    """Round for stable checksums; NaN/inf become None."""
    if value is None:
        return None
    v = float(value)
    if math.isnan(v) or math.isinf(v):
        return None
    out = round(v, digits)
    return 0.0 if out == 0 else out


def round_coords(obj: Any, digits: int = 7) -> Any:
    if isinstance(obj, float):
        return round(obj, digits)
    if isinstance(obj, list | tuple):
        return [round_coords(v, digits) for v in obj]
    return obj


# ------------------------------------------------------------------------------------------- cache


def cell_dir(cache_dir: str | os.PathLike[str], source_id: str, cell: Cell) -> Path:
    path = Path(cache_dir) / source_id / cell.key.replace(":", "_")
    path.mkdir(parents=True, exist_ok=True)
    return path


def shared_dir(cache_dir: str | os.PathLike[str], source_id: str) -> Path:
    path = Path(cache_dir) / source_id / "_shared"
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_name(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(canonical_bytes(payload))
    tmp.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_bytes())


# -------------------------------------------------------------------------------------------- HTTP

_THROTTLE_LOCK = threading.Lock()
_LAST_CALL: dict[str, float] = {}


class PoliteHttp:
    """One-at-a-time HTTP with a per-source minimum interval and exponential backoff on 429/5xx.

    ``transport`` lets tests serve recorded fixtures (``httpx.MockTransport``) without network.
    """

    def __init__(
        self,
        source_id: str,
        rate_limit: RateLimit,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 120.0,
        max_retries: int = 4,
        backoff_base_s: float = 5.0,
        sleep: Callable[[float], None] = time.sleep,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.source_id = source_id
        self.min_interval_s = 60.0 / max(rate_limit.requests_per_minute, 1e-6)
        if transport is not None:  # recorded fixtures: no need to wait
            self.min_interval_s = 0.0
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s
        self.sleep = sleep
        self.requests_made = 0
        self.bytes_downloaded = 0
        base_headers = {"User-Agent": user_agent()}
        base_headers.update(headers or {})
        self.client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(timeout_s, connect=30.0),
            follow_redirects=True,
            headers=base_headers,
        )

    def wait_turn(self) -> None:
        with _THROTTLE_LOCK:
            last = _LAST_CALL.get(self.source_id, 0.0)
            delay = last + self.min_interval_s - time.monotonic()
            if delay > 0:
                self.sleep(delay)
            _LAST_CALL[self.source_id] = time.monotonic()

    def _retry_delay(self, attempt: int, response: httpx.Response | None) -> float:
        if response is not None:
            ra = response.headers.get("Retry-After", "")
            if ra.isdigit():
                return min(float(ra), 300.0)
        return self.backoff_base_s * (2**attempt)

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        """GET with retries. 404 is returned to the caller (it usually means 'not published')."""
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self.wait_turn()
            try:
                response = self.client.get(url, **kwargs)
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < self.max_retries:
                    self.sleep(self._retry_delay(attempt, None))
                    continue
                break
            self.requests_made += 1
            if response.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                self.sleep(self._retry_delay(attempt, response))
                continue
            self.bytes_downloaded += len(response.content)
            if response.status_code >= 400 and response.status_code != 404:
                raise SourceUnavailable(
                    f"{self.source_id}: the source answered {response.status_code} for {url}"
                )
            return response
        raise SourceUnavailable(f"{self.source_id}: could not reach {url} ({last_error})")

    def exists(self, url: str) -> bool:
        """True when the file is published (HEAD 2xx), False on 404; errors raise."""
        for attempt in range(self.max_retries + 1):
            self.wait_turn()
            try:
                response = self.client.head(url)
            except httpx.HTTPError as exc:
                if attempt < self.max_retries:
                    self.sleep(self._retry_delay(attempt, None))
                    continue
                raise SourceUnavailable(f"{self.source_id}: could not reach {url} ({exc})") from exc
            self.requests_made += 1
            if response.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                self.sleep(self._retry_delay(attempt, response))
                continue
            if response.status_code in (403, 404):  # S3 answers 403 for absent public keys
                return False
            if response.status_code >= 400:
                raise SourceUnavailable(
                    f"{self.source_id}: the source answered {response.status_code} for {url}"
                )
            return True
        raise SourceUnavailable(f"{self.source_id}: gave up on {url}")  # pragma: no cover

    def get_json(self, url: str, **kwargs: Any) -> Any:
        response = self.get(url, **kwargs)
        if response.status_code == 404:
            raise SourceUnavailable(f"{self.source_id}: {url} was not found")
        return response.json()

    def post_json(self, url: str, body: Any) -> Any:
        for attempt in range(self.max_retries + 1):
            self.wait_turn()
            try:
                response = self.client.post(url, json=body)
            except httpx.HTTPError as exc:
                if attempt < self.max_retries:
                    self.sleep(self._retry_delay(attempt, None))
                    continue
                raise SourceUnavailable(f"{self.source_id}: could not reach {url} ({exc})") from exc
            self.requests_made += 1
            if response.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                self.sleep(self._retry_delay(attempt, response))
                continue
            if response.status_code >= 400:
                raise SourceUnavailable(
                    f"{self.source_id}: the source answered {response.status_code} for {url}"
                )
            self.bytes_downloaded += len(response.content)
            return response.json()
        raise SourceUnavailable(f"{self.source_id}: gave up on {url}")  # pragma: no cover

    def download(self, url: str, dest: Path) -> bool:
        """Stream ``url`` to ``dest`` atomically. False when the file is not published (404)."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        for attempt in range(self.max_retries + 1):
            self.wait_turn()
            try:
                with self.client.stream("GET", url) as response:
                    self.requests_made += 1
                    if response.status_code == 404:
                        return False
                    status = response.status_code
                    if status in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                        self.sleep(self._retry_delay(attempt, response))
                        continue
                    if status >= 400:
                        raise SourceUnavailable(
                            f"{self.source_id}: the source answered {status} for {url}"
                        )
                    with tmp.open("wb") as fh:
                        for chunk in response.iter_bytes(1 << 20):
                            fh.write(chunk)
                            self.bytes_downloaded += len(chunk)
                tmp.replace(dest)
                return True
            except httpx.HTTPError as exc:
                if attempt < self.max_retries:
                    self.sleep(self._retry_delay(attempt, None))
                    continue
                raise SourceUnavailable(
                    f"{self.source_id}: could not download {url} ({exc})"
                ) from exc
        raise SourceUnavailable(f"{self.source_id}: gave up on {url}")  # pragma: no cover

    @contextmanager
    def stream_lines(self, url: str) -> Iterator[Iterator[bytes] | None]:
        """Stream a (possibly gzip-compressed) remote file line by line; yields None on 404.

        Content is never written to disk here: callers filter and cache only what they keep.
        """
        import zlib

        self.wait_turn()
        try:
            with self.client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as resp:
                self.requests_made += 1
                if resp.status_code == 404:
                    yield None
                    return
                if resp.status_code >= 400:
                    raise SourceUnavailable(
                        f"{self.source_id}: the source answered {resp.status_code} for {url}"
                    )

                def lines() -> Iterator[bytes]:
                    gz = url.split("?")[0].endswith(".gz")
                    dec = zlib.decompressobj(zlib.MAX_WBITS | 32) if gz else None
                    buf = b""
                    for chunk in resp.iter_raw(1 << 20):
                        self.bytes_downloaded += len(chunk)
                        data = chunk
                        if dec is not None:
                            data = dec.decompress(chunk)
                            # Concatenated gzip members: restart on each member boundary.
                            while dec.unused_data:
                                rest = dec.unused_data
                                dec = zlib.decompressobj(zlib.MAX_WBITS | 32)
                                data += dec.decompress(rest)
                        buf += data
                        *complete, buf = buf.split(b"\n")
                        yield from complete
                    if dec is not None:
                        buf += dec.flush()
                    if buf.strip():
                        yield buf

                yield lines()
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"{self.source_id}: stream failed for {url} ({exc})") from exc

    def close(self) -> None:
        self.client.close()


def local_or_http_lines(http: PoliteHttp, location: str) -> Any:
    """Line streamer that also accepts local paths (tests / operator mirrors)."""
    if location.startswith(("http://", "https://")):
        return http.stream_lines(location)

    @contextmanager
    def _local() -> Iterator[Iterator[bytes] | None]:
        import gzip

        path = Path(location)
        if not path.exists():
            yield None
            return
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as fh:
            yield (line.rstrip(b"\r\n") for line in fh)

    return _local()


# ------------------------------------------------------------------------------------------ result


def build_result(
    stage: Stage,
    cell: Cell,
    *,
    payload: Any,
    payload_path: Path,
    cache_dir: str | Path,
    items: list[StageItem],
    source_version: str,
    missing: bool = False,
    message: str = "",
    licence: str | None = None,
) -> StageResult:
    return StageResult(
        source_id=stage.source_id,
        layer=stage.layer,
        cell_key=cell.key,
        source_version=source_version,
        licence=licence or stage.licence,
        terms_url=stage.terms_url,
        attribution=stage.attribution,
        access_mode=stage.access_mode,
        derived_only=stage.derived_only,
        checksum=checksum_of(payload),
        # UPS 1.3.0 StorageUri (RFC-0005): a store:// key under the stage cache, never a path.
        raw_uri=LocalStorage(cache_dir).uri_for_path(payload_path),
        items=items,
        missing=missing,
        message=message,
    )


# ----------------------------------------------------------------------------------------- rasters


def is_remote(target: str) -> bool:
    return target.startswith(("http://", "https://"))


def target_exists(http: PoliteHttp, target: str) -> bool:
    """Existence check for a remote URL (HEAD) or a local file."""
    return http.exists(target) if is_remote(target) else Path(target).exists()


def gdal_path(target: str, inner: str | None = None) -> str:
    """GDAL virtual path for a remote/local raster, optionally a member of a zip archive."""
    base = f"/vsicurl/{target}" if is_remote(target) else str(Path(target).as_posix())
    if inner is None:
        return base
    return f"/vsizip/{base.lstrip('/') if is_remote(target) else base}/{inner}"


def gdal_env(**extra: Any) -> dict[str, Any]:
    env: dict[str, Any] = {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "CPL_VSIL_CURL_USE_HEAD": "NO",
        "GDAL_HTTP_MAX_RETRY": "3",
        "GDAL_HTTP_RETRY_DELAY": "2",
        "GDAL_HTTP_USERAGENT": user_agent(),
        "VSI_CACHE": "TRUE",
    }
    env.update(extra)
    return env


@dataclass
class WindowRead:
    """A raster window around a cell with per-pixel overlap weights (0..1 of each pixel's area)."""

    data: Any  # numpy float64 array, NaN where nodata
    weights: Any  # numpy float64 array, share of each pixel inside the cell
    crs: str
    res: tuple[float, float]
    transform: Any


def cell_polygon_in(crs: Any, cell: Cell, densify: int = 8) -> Any:
    """Cell polygon transformed to a raster CRS (edges densified for curved projections)."""
    from pyproj import Transformer
    from shapely.geometry import Polygon

    x0, y0, x1, y1 = cell.bbox
    pts: list[tuple[float, float]] = []
    for (ax, ay), (bx, by) in [
        ((x0, y0), (x1, y0)),
        ((x1, y0), (x1, y1)),
        ((x1, y1), (x0, y1)),
        ((x0, y1), (x0, y0)),
    ]:
        for k in range(densify):
            t = k / densify
            pts.append((ax + (bx - ax) * t, ay + (by - ay) * t))
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xs, ys = tr.transform([p[0] for p in pts], [p[1] for p in pts])
    return Polygon(zip(xs, ys, strict=True))


def pixel_weights(transform: Any, shape: tuple[int, int], polygon: Any) -> Any:
    """Share of each pixel's area inside ``polygon`` (same CRS as the raster)."""
    import numpy as np
    import shapely

    rows, cols = shape
    if rows == 0 or cols == 0:
        return np.zeros(shape)
    c, r = np.meshgrid(np.arange(cols), np.arange(rows))
    xa, ya = transform @ (c, r)
    xb, yb = transform @ (c + 1, r + 1)
    boxes = shapely.box(
        np.minimum(xa, xb), np.minimum(ya, yb), np.maximum(xa, xb), np.maximum(ya, yb)
    )
    areas = shapely.area(boxes)
    inter = shapely.area(shapely.intersection(boxes, polygon))
    return np.where(areas > 0, inter / np.where(areas > 0, areas, 1), 0.0)


def read_cell_window(
    path: str,
    cell: Cell,
    *,
    band: int = 1,
    margin_px: int = 0,
    out_shape: tuple[int, int] | None = None,
    like: WindowRead | None = None,
) -> WindowRead | None:
    """Read the pixels covering ``cell`` from a raster (local path, /vsicurl/, /vsizip/...).

    Returns None when the raster does not overlap the cell. ``like`` resamples onto another read's
    grid (e.g. 20 m Sentinel-2 bands onto the 10 m grid).
    """
    import numpy as np

    rasterio = require("rasterio")
    from rasterio.windows import Window, from_bounds

    with rasterio.Env(**gdal_env()), rasterio.open(path) as ds:
        if like is not None:
            poly_bounds = _bounds_of(like)
            window = from_bounds(*poly_bounds, transform=ds.transform)
            shape = like.data.shape
        else:
            poly = cell_polygon_in(ds.crs, cell)
            window = from_bounds(*poly.bounds, transform=ds.transform)
            col0 = math.floor(window.col_off + 1e-9) - margin_px
            row0 = math.floor(window.row_off + 1e-9) - margin_px
            col1 = math.ceil(window.col_off + window.width - 1e-9) + margin_px
            row1 = math.ceil(window.row_off + window.height - 1e-9) + margin_px
            window = Window(col0, row0, col1 - col0, row1 - row0)
            shape = out_shape or (row1 - row0, col1 - col0)
        full = Window(0, 0, ds.width, ds.height)
        try:
            window.intersection(full)
        except Exception:
            return None
        arr = ds.read(
            band,
            window=window,
            out_shape=shape,
            boundless=True,
            masked=True,
            fill_value=ds.nodata if ds.nodata is not None else 0,
            resampling=rasterio.enums.Resampling.nearest,
        )
        transform = ds.window_transform(window)
        if shape != (int(window.height), int(window.width)):
            transform = transform @ transform.scale(
                window.width / shape[1], window.height / shape[0]
            )
        data = np.asarray(arr.astype("float64").filled(np.nan))
        if ds.nodata is not None and not math.isnan(ds.nodata):
            data[data == ds.nodata] = np.nan
        if like is not None:
            weights = like.weights
        else:
            weights = pixel_weights(transform, data.shape, cell_polygon_in(ds.crs, cell))
        return WindowRead(
            data=data, weights=weights, crs=str(ds.crs), res=ds.res, transform=transform
        )


def _bounds_of(read: WindowRead) -> tuple[float, float, float, float]:
    rows, cols = read.data.shape
    x0, y0 = read.transform @ (0, 0)
    x1, y1 = read.transform @ (cols, rows)
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def weighted_stats(values: Any, weights: Any) -> dict[str, float | None]:
    """Area-weighted summary of valid (non-NaN) pixels."""
    import numpy as np

    valid = ~np.isnan(values) & (weights > 0)
    w = weights[valid]
    v = values[valid]
    covered = float(weights.sum())
    if w.size == 0 or w.sum() <= 0:
        return {"mean": None, "min": None, "max": None, "valid_share": 0.0}
    return {
        "mean": float((v * w).sum() / w.sum()),
        "min": float(v.min()),
        "max": float(v.max()),
        "valid_share": float(w.sum() / covered) if covered > 0 else 0.0,
    }


def metres_per_degree(lat: float) -> tuple[float, float]:
    """(metres per degree longitude, metres per degree latitude) at ``lat``."""
    return (METRES_PER_DEG_LAT * math.cos(math.radians(lat)), METRES_PER_DEG_LAT)


# -------------------------------------------------------------------------------------- registries

REGISTRY_SOURCE_FIELDS = ("title", "publisher", "published", "url", "retrieved")


def registry_dir(base: str | os.PathLike[str] | None, name: str) -> Path:
    root = Path(base) if base else Path(settings_value("data_root", "data")) / "registry"
    return root / name


def registry_fingerprint(folder: Path) -> str:
    """Hash of every input file (name + bytes) so a replaced document re-imports automatically."""
    h = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(path.relative_to(folder).as_posix().encode())
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()[:16]


def read_registry_source(folder: Path) -> tuple[dict[str, Any] | None, str]:
    """``source.json`` describing the official document; returns (record, problem)."""
    path = folder / "source.json"
    if not path.exists():
        return None, "source.json is missing (title, publisher, published, url, retrieved)"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None, "source.json is not valid JSON"
    absent = [k for k in REGISTRY_SOURCE_FIELDS if not str(record.get(k, "")).strip()]
    if absent:
        return None, f"source.json lacks: {', '.join(absent)}"
    return record, ""


def _transformer(crs: str | None) -> Callable[[Any], Any] | None:
    if not crs or str(crs).upper() in ("EPSG:4326", "OGC:CRS84", "WGS84"):
        return None
    from pyproj import CRS, Transformer
    from shapely.ops import transform

    tr = Transformer.from_crs(CRS.from_user_input(crs), "EPSG:4326", always_xy=True)
    return lambda geom: transform(tr.transform, geom)


def load_registry_features(
    folder: Path, default_crs: str | None = None
) -> list[tuple[str, int, Any, dict[str, Any]]]:
    """Features from GeoJSON / CSV (``wkt`` or ``lon``+``lat``) / Shapefile files in ``folder``.

    Returns (file name, row number, shapely geometry in WGS84 or None, raw properties).
    """
    import csv as _csv

    from shapely import wkt as _wkt
    from shapely.geometry import Point, shape

    out: list[tuple[str, int, Any, dict[str, Any]]] = []
    for path in sorted(folder.iterdir()):
        suffix = path.suffix.lower()
        if suffix in (".geojson", ".json") and path.name != "source.json":
            doc = json.loads(path.read_text(encoding="utf-8"))
            crs = ((doc.get("crs") or {}).get("properties") or {}).get("name") or default_crs
            tr = _transformer(crs)
            for i, feat in enumerate(doc.get("features", []), start=1):
                geom = shape(feat["geometry"]) if feat.get("geometry") else None
                if geom is not None and tr:
                    geom = tr(geom)
                out.append((path.name, i, geom, dict(feat.get("properties") or {})))
        elif suffix == ".csv":
            tr = _transformer(default_crs)
            with path.open(encoding="utf-8-sig", newline="") as fh:
                for i, row in enumerate(_csv.DictReader(fh), start=2):
                    props = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                    geom = None
                    if props.get("wkt"):
                        geom = _wkt.loads(props.pop("wkt"))
                    elif props.get("lon") and props.get("lat"):
                        geom = Point(float(props.pop("lon")), float(props.pop("lat")))
                    if geom is not None and tr:
                        geom = tr(geom)
                    out.append((path.name, i, geom, props))
        elif suffix == ".shp":
            shapefile = require("shapefile")
            prj = path.with_suffix(".prj")
            crs = prj.read_text(encoding="utf-8", errors="replace") if prj.exists() else default_crs
            tr = _transformer(crs)
            with shapefile.Reader(str(path)) as reader:
                names = [f[0] for f in reader.fields[1:]]
                for i, rec in enumerate(reader.iterShapeRecords(), start=1):
                    geo = rec.shape.__geo_interface__
                    geom = shape(geo) if geo.get("coordinates") else None
                    if geom is not None and tr:
                        geom = tr(geom)
                    out.append(
                        (path.name, i, geom, dict(zip(names, list(rec.record), strict=False)))
                    )
    return out


def clip_to_cell(geom: Any, cell: Cell) -> tuple[dict[str, Any] | None, float]:
    """Geometry clipped to the cell (GeoJSON, rounded) and the share of the cell it covers."""
    from shapely.geometry import mapping

    if geom is None or geom.is_empty:
        return None, 0.0
    if not geom.is_valid:
        geom = geom.buffer(0)
    poly = cell.polygon
    if not geom.intersects(poly):
        return None, 0.0
    part = geom.intersection(poly)
    if part.is_empty:
        return None, 0.0
    gj = mapping(part)
    share = part.area / poly.area if part.area > 0 else 0.0
    return {
        "type": gj["type"],
        "coordinates": round_coords(json.loads(json.dumps(gj["coordinates"]))),
    }, share
