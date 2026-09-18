"""Climate stages (T061): Climate.OneBuilding TMYx weather files and Open-Meteo historical wind.

``ClimateOneBuildingStage`` (bulk download)
    Finds the nearest TMYx station in the Climate.OneBuilding regional KML index (cached once per
    region, ~14 MB for Asia), prefers the most recent 15-year TMYx (e.g. ``TMYx.2011-2025``),
    downloads that station's zip (~400 KB, cached and shared by all cells near the station) and
    summarises the EPW: monthly dry-bulb temperatures, monthly global horizontal irradiation,
    annual solar totals, a 16-sector wind rose with calm share, and hourly percentile design
    temperatures (computed from the typical year — *not* ASHRAE design conditions; flagged as
    estimated).
    Licence: the site states "Copyright © Climate.OneBuilding. All Rights Reserved" and no explicit
    open licence; TMYx files derive from NOAA ISD (US public domain) and ERA5 (Copernicus licence).
    Recorded as **VERIFY at legal review**; internal use only, files are never redistributed.

``OpenMeteoWindStage`` (official API)
    Open-Meteo Historical Weather API (ERA5-based reanalysis, no key) for whole calendar years,
    hourly 10 m wind speed and direction → wind rose, mean speed, calm share, strong-wind share.
    Data are CC BY 4.0, but the **free API is for non-commercial use only** (< 10 000 calls/day,
    5 000/hour, 600/minute). A production (commercial) deployment must set ``api_key`` for the
    paid customer endpoint. One call per cell; cached per (rounded location, years).
"""

from __future__ import annotations

import math
import re
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    build_result,
    cell_dir,
    read_json,
    rnd,
    safe_name,
    shared_dir,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

PAYLOAD_VERSION = "1"
ONEBUILDING_SOURCES = "https://climate.onebuilding.org/sources"
# WMO region KML indexes with a coarse lon/lat envelope used to pick which index to read.
REGION_INDEXES: list[tuple[str, tuple[float, float, float, float]]] = [
    ("Region2_Asia_TMYx_EPW_Processing_locations.kml", (25.0, -12.0, 180.0, 82.0)),
    ("Region6_Europe_TMYx_EPW_Processing_locations.kml", (-32.0, 27.0, 70.0, 82.0)),
    ("Region1_Africa_TMYx_EPW_Processing_locations.kml", (-26.0, -47.0, 64.0, 38.0)),
    ("Region5_Southwest_Pacific_TMYx_EPW_Processing_locations.kml", (90.0, -56.0, 180.0, 25.0)),
    ("Region3_South_America_TMYx_EPW_Processing_locations.kml", (-93.0, -60.0, -30.0, 16.0)),
    ("Region4_USA_TMYx_EPW_Processing_locations.kml", (-180.0, 15.0, -60.0, 72.0)),
    ("Region4_Canada_TMYx_EPW_Processing_locations.kml", (-142.0, 41.0, -50.0, 84.0)),
    ("Region4_NA_CA_Caribbean_TMYx_EPW_Processing_locations.kml", (-120.0, 5.0, -58.0, 33.0)),
]
SECTORS = 16
CALM_MS = 0.5

# ---------------------------------------------------------------------------------- pure: stations

_PLACEMARK = re.compile(r"<Placemark>(.*?)</Placemark>", re.S)
_URL = re.compile(r"URL\s+(https?://\S+?\.zip)")
_COORDS = re.compile(r"<coordinates>\s*([-0-9.]+)\s*,\s*([-0-9.]+)")
_PERIOD = re.compile(r"TMYx\.(\d{4})-(\d{4})\.zip$")


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


def parse_station_index(kml: str) -> list[dict[str, Any]]:
    """TMYx files listed in a Climate.OneBuilding KML: url, lon, lat, period end year."""
    out = []
    for body in _PLACEMARK.findall(kml):
        url_m, coord_m = _URL.search(body), _COORDS.search(body)
        if not url_m or not coord_m or "TMYx" not in url_m.group(1):
            continue
        url = url_m.group(1)
        period = _PERIOD.search(url)
        out.append(
            {
                "url": url,
                "lon": float(coord_m.group(1)),
                "lat": float(coord_m.group(2)),
                "station": url.rsplit("/", 1)[-1].split("_TMYx")[0],
                "period_end": int(period.group(2)) if period else None,
            }
        )
    return out


def choose_station(
    stations: Sequence[dict[str, Any]], lon: float, lat: float
) -> dict[str, Any] | None:
    """Nearest station; for that station prefer the most recent 15-year TMYx, then the full TMYx."""
    if not stations:
        return None
    nearest = min(
        stations, key=lambda s: (round(haversine_km(lon, lat, s["lon"], s["lat"]), 3), s["station"])
    )
    same = [s for s in stations if s["station"] == nearest["station"]]
    best = max(same, key=lambda s: (s["period_end"] or 0, s["url"]))
    return {**best, "distance_km": rnd(haversine_km(lon, lat, best["lon"], best["lat"]), 2)}


def region_indexes_for(lon: float, lat: float) -> list[str]:
    return [
        name for name, (x0, y0, x1, y1) in REGION_INDEXES if x0 <= lon <= x1 and y0 <= lat <= y1
    ]


# -------------------------------------------------------------------------------------- pure: EPW


def wind_rose(pairs: Sequence[tuple[float, float]], sectors: int = SECTORS) -> dict[str, Any]:
    """(direction°, speed m/s) pairs → sector frequencies (non-calm), calm share, mean speed."""
    width = 360.0 / sectors
    counts = [0] * sectors
    speeds = [0.0] * sectors
    calm = 0
    valid = [
        (d, s) for d, s in pairs if d is not None and s is not None and 0 <= d <= 360 and s >= 0
    ]
    for d, s in valid:
        if s < CALM_MS:
            calm += 1
            continue
        k = int(((d % 360) + width / 2) // width) % sectors
        counts[k] += 1
        speeds[k] += s
    n = len(valid)
    if n == 0:
        return {}
    labels = (
        [
            "N",
            "NNE",
            "NE",
            "ENE",
            "E",
            "ESE",
            "SE",
            "SSE",
            "S",
            "SSW",
            "SW",
            "WSW",
            "W",
            "WNW",
            "NW",
            "NNW",
        ]
        if sectors == 16
        else [f"{i * width:g}" for i in range(sectors)]
    )
    prevailing = max(range(sectors), key=lambda k: (counts[k], -k))
    return {
        "sectors": [
            {
                "from": labels[k],
                "share": rnd(counts[k] / n, 4),
                "mean_speed_ms": rnd(speeds[k] / counts[k], 2) if counts[k] else None,
            }
            for k in range(sectors)
        ],
        "calm_share": rnd(calm / n, 4),
        "mean_speed_ms": rnd(sum(s for _, s in valid) / n, 2),
        "prevailing_from": labels[prevailing] if counts[prevailing] else None,
        "share_over_8ms": rnd(sum(1 for _, s in valid if s > 8.0) / n, 4),
        "hours": n,
    }


def percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    pos = (len(v) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def summarise_epw(text: str) -> dict[str, Any]:
    """Design-relevant summary of an EPW file (EnergyPlus weather format)."""
    lines = text.splitlines()
    loc = lines[0].split(",")
    location = {
        "city": loc[1].strip(),
        "region": loc[2].strip(),
        "country": loc[3].strip(),
        "source": loc[4].strip(),
        "wmo": loc[5].strip(),
        "lat": float(loc[6]),
        "lon": float(loc[7]),
        "tz_hours": float(loc[8]),
        "elevation_m": float(loc[9]),
    }
    comments = [
        ln.split(",", 1)[1].strip()
        for ln in lines[:8]
        if ln.upper().startswith(("COMMENTS 1", "COMMENTS 2"))
    ]
    months: dict[int, dict[str, list[float]]] = {
        m: {"t": [], "ghi": [], "rh": []} for m in range(1, 13)
    }
    temps: list[float] = []
    wind: list[tuple[float, float]] = []
    for ln in lines[8:]:
        f = ln.split(",")
        if len(f) < 22:
            continue
        month = int(f[1])
        t, rh, ghi = float(f[6]), float(f[8]), float(f[13])
        wd, ws = float(f[20]), float(f[21])
        if t < 99:
            months[month]["t"].append(t)
            temps.append(t)
        if 0 <= rh <= 100:
            months[month]["rh"].append(rh)
        if 0 <= ghi < 9999:
            months[month]["ghi"].append(ghi)
        if wd < 999 and ws < 999:
            wind.append((wd, ws))
    monthly = []
    for m in range(1, 13):
        d = months[m]
        monthly.append(
            {
                "month": m,
                "dry_bulb_mean_c": rnd(sum(d["t"]) / len(d["t"]), 1) if d["t"] else None,
                "dry_bulb_max_c": rnd(max(d["t"]), 1) if d["t"] else None,
                "dry_bulb_min_c": rnd(min(d["t"]), 1) if d["t"] else None,
                "rh_mean_pct": rnd(sum(d["rh"]) / len(d["rh"]), 0) if d["rh"] else None,
                "ghi_kwh_m2": rnd(sum(d["ghi"]) / 1000.0, 1) if d["ghi"] else None,
            }
        )
    annual_ghi = sum(m["ghi_kwh_m2"] or 0 for m in monthly)
    return {
        "location": location,
        "comments": comments,
        "monthly": monthly,
        "annual_ghi_kwh_m2": rnd(annual_ghi, 0),
        "dry_bulb_p99_6_c": rnd(percentile(temps, 0.996), 1),
        "dry_bulb_p0_4_c": rnd(percentile(temps, 0.004), 1),
        "wind_rose": wind_rose(wind),
        "hours": len(temps),
    }


def epw_from_zip(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        name = next((n for n in sorted(zf.namelist()) if n.lower().endswith(".epw")), None)
        if name is None:
            raise ValueError(f"No EPW file inside {path.name}")
        return zf.read(name).decode("latin-1")


# --------------------------------------------------------------------------------------- stages


class ClimateOneBuildingStage(Stage):
    source_id = "climate_onebuilding"
    layer = "climate"
    speed = "heavy"
    licence = (
        "No open licence stated (site: 'Copyright Climate.OneBuilding, All Rights Reserved'); "
        "TMYx derived from NOAA ISD (public domain) and ERA5 — VERIFY at legal review"
    )
    terms_url = "https://climate.onebuilding.org/"
    attribution = (
        "Climate.OneBuilding.Org TMYx (Lawrie & Crawley 2022), from NOAA ISD and "
        "Copernicus ERA5 data"
    )
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=10)

    def __init__(
        self,
        *,
        sources_url: str = ONEBUILDING_SOURCES,
        http: PoliteHttp | None = None,
        max_distance_km: float = 150.0,
    ) -> None:
        self.sources_url = sources_url.rstrip("/")
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)
        self.max_distance_km = max_distance_km

    def source_version(self) -> str:
        return "climate.onebuilding.org TMYx (latest 15-year period)"

    def _stations(
        self, cache_dir: str, lon: float, lat: float, refresh: bool
    ) -> list[dict[str, Any]]:
        stations: list[dict[str, Any]] = []
        for name in region_indexes_for(lon, lat):
            path = shared_dir(cache_dir, self.source_id) / name
            if refresh or not path.exists():
                url = f"{self.sources_url}/{name}"
                if url.startswith(("http://", "https://")):
                    if not self.http.download(url, path):
                        continue
                else:
                    src = Path(url)
                    if not src.exists():
                        continue
                    path.write_bytes(src.read_bytes())
            stations.extend(parse_station_index(path.read_text(encoding="utf-8", errors="replace")))
        return stations

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        path = cell_dir(cache_dir, self.source_id, cell) / f"payload-v{PAYLOAD_VERSION}.json"
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            lon = (cell.bbox[0] + cell.bbox[2]) / 2
            lat = (cell.bbox[1] + cell.bbox[3]) / 2
            station = choose_station(self._stations(cache_dir, lon, lat, refresh), lon, lat)
            summary: dict[str, Any] = {}
            if station and station["distance_km"] <= self.max_distance_km:
                zpath = (
                    shared_dir(cache_dir, self.source_id) / "stations" / (Path(station["url"]).name)
                )
                ok = zpath.exists() and not refresh
                if not ok:
                    if station["url"].startswith(("http://", "https://")):
                        ok = self.http.download(station["url"], zpath)
                    else:
                        zpath.parent.mkdir(parents=True, exist_ok=True)
                        zpath.write_bytes(Path(station["url"]).read_bytes())
                        ok = True
                if ok:
                    summary = summarise_epw(epw_from_zip(zpath))
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "station": station,
                "summary": summary,
            }
            write_json(path, payload)
        station, summary = payload["station"], payload["summary"]
        items: list[StageItem] = []
        if summary:
            attrs = dict(summary)
            attrs.update(
                {
                    "station_file": Path(station["url"]).name,
                    "station_distance_km": station["distance_km"],
                    "design_temperatures_estimated": True,
                }
            )
            items.append(
                StageItem(
                    external_ref=f"tmyx:{station['station']}",
                    geometry={"type": "Point", "coordinates": [station["lon"], station["lat"]]},
                    attributes=attrs,
                    estimation={
                        "method": "Typical meteorological year (TMYx, ISO 15927-4) at nearest "
                        "station; percentiles from hourly TMY values",
                        "inputs": {"distance_km": station["distance_km"]},
                        "confidence": None,
                    },
                )
            )
        missing = not items
        if missing:
            msg = (
                f"No TMYx weather station within {self.max_distance_km:g} km of this cell."
                if not station or station["distance_km"] > self.max_distance_km
                else "The nearest station's weather file could not be downloaded."
            )
        else:
            msg = (
                f"Typical-year weather from {station['station']} ({station['distance_km']} km "
                f"away); annual solar {summary['annual_ghi_kwh_m2']} kWh/m²."
            )
        return build_result(
            self,
            cell,
            payload=payload,
            payload_path=path,
            cache_dir=cache_dir,
            items=items,
            source_version=(
                f"tmyx:{Path(station['url']).name}" if station else self.source_version()
            ),
            missing=missing,
            message=msg,
        )


OPEN_METEO_FREE = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_CUSTOMER = "https://customer-archive-api.open-meteo.com/v1/archive"


class OpenMeteoWindStage(Stage):
    source_id = "open_meteo_archive"
    layer = "climate"
    speed = "heavy"
    licence = (
        "Data CC BY 4.0; free API restricted to non-commercial use (commercial use needs an "
        "Open-Meteo subscription) — VERIFY at legal review"
    )
    terms_url = "https://open-meteo.com/en/terms"
    attribution = (
        "Weather data by Open-Meteo.com (CC BY 4.0), based on ERA5 reanalysis (Copernicus)"
    )
    access_mode = "official_api"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=10)

    def __init__(
        self,
        *,
        years: Sequence[int] | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        http: PoliteHttp | None = None,
    ) -> None:
        last = datetime.now(UTC).year - 1
        self.years = sorted(years) if years else [last - 2, last - 1, last]
        self.api_key = api_key
        self.base_url = base_url or (OPEN_METEO_CUSTOMER if api_key else OPEN_METEO_FREE)
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)

    def source_version(self) -> str:
        return f"open-meteo-archive/era5/{self.years[0]}-{self.years[-1]}"

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        # Reanalysis grid is ~25 km: nearby cells share one request (location rounded to 0.1°).
        lon = round((cell.bbox[0] + cell.bbox[2]) / 2, 1)
        lat = round((cell.bbox[1] + cell.bbox[3]) / 2, 1)
        key = safe_name(f"{lon}:{lat}:{self.years[0]}:{self.years[-1]}")
        shared = shared_dir(cache_dir, self.source_id) / f"wind-{key}.json"
        path = cell_dir(cache_dir, self.source_id, cell) / f"payload-v{PAYLOAD_VERSION}.json"
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            if shared.exists() and not refresh:
                summary = read_json(shared)
            else:
                params: dict[str, Any] = {
                    "latitude": lat,
                    "longitude": lon,
                    "start_date": f"{self.years[0]}-01-01",
                    "end_date": f"{self.years[-1]}-12-31",
                    "hourly": "wind_speed_10m,wind_direction_10m",
                    "wind_speed_unit": "ms",
                    "timezone": "GMT",
                }
                if self.api_key:
                    params["apikey"] = self.api_key
                response = self.http.get(self.base_url, params=params)
                data = response.json() if response.status_code == 200 else {}
                hourly = data.get("hourly") or {}
                pairs = list(
                    zip(
                        hourly.get("wind_direction_10m") or [],
                        hourly.get("wind_speed_10m") or [],
                        strict=False,
                    )
                )
                summary = {
                    "grid_lat": data.get("latitude"),
                    "grid_lon": data.get("longitude"),
                    "grid_elevation_m": data.get("elevation"),
                    "wind_rose": wind_rose(pairs),
                }
                write_json(shared, summary)
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "query": {"lat": lat, "lon": lon, "years": self.years},
                "summary": summary,
            }
            write_json(path, payload)
        summary = payload["summary"]
        items: list[StageItem] = []
        if summary.get("wind_rose"):
            attrs = dict(summary)
            attrs["years"] = payload["query"]["years"]
            items.append(
                StageItem(
                    external_ref=f"open_meteo:{payload['query']['lat']}:{payload['query']['lon']}",
                    geometry=None,
                    attributes=attrs,
                    estimation={
                        "method": "ERA5-based reanalysis (Open-Meteo archive), hourly 10 m wind",
                        "inputs": payload["query"],
                        "confidence": None,
                    },
                )
            )
        missing = not items
        rose = summary.get("wind_rose") or {}
        msg = (
            "Open-Meteo returned no wind data for this location."
            if missing
            else f"Wind mostly from {rose.get('prevailing_from')}, mean "
            f"{rose.get('mean_speed_ms')} m/s ({self.years[0]} to {self.years[-1]}, reanalysis)."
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
