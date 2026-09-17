"""DWG via the ODA File Converter (research R8): DWG → DXF, then the DXF reader.

DWG has no permissively licensed reader, so the converter is an external executable configured with
``ODA_CONVERTER_PATH``. Without it the designer is told to export DXF instead.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from pingala_site.problems import unreadable
from pingala_site.readers.base import RawBoundary
from pingala_site.readers.dxf import read_dxf
from pingala_site.settings import SiteSettings, get_site_settings

DWG_MAGIC = b"AC10"
NO_CONVERTER_HINT = (
    "DWG files need the ODA File Converter, which isn't set up on this server. In your CAD tool "
    "use "
    "Save As > DXF and upload the DXF instead."
)


def read_dwg(data: bytes, settings: SiteSettings | None = None) -> RawBoundary:
    if not data.startswith(DWG_MAGIC):
        raise unreadable(
            "missing DWG signature",
            "This file isn't a DWG drawing. Save it again from your CAD tool, or export DXF.",
        )
    settings = settings or get_site_settings()
    converter = settings.oda_converter_path
    if converter is None or not Path(converter).exists():
        raise unreadable(f"ODA converter not configured ({converter})", NO_CONVERTER_HINT)
    with tempfile.TemporaryDirectory(prefix="pingala-dwg-") as tmp:
        source, target = Path(tmp, "in"), Path(tmp, "out")
        source.mkdir()
        target.mkdir()
        (source / "upload.dwg").write_bytes(data)
        # ODAFileConverter <in dir> <out dir> <version> <type> <recurse> <audit> [filter]
        command = [str(converter), str(source), str(target), "ACAD2018", "DXF", "0", "1", "*.DWG"]
        try:
            subprocess.run(
                command, capture_output=True, timeout=settings.oda_timeout_s, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise unreadable(
                f"ODA converter failed: {type(exc).__name__}: {exc}",
                "We couldn't convert this DWG. Save it as DXF in your CAD tool and upload that.",
            ) from exc
        produced = sorted(target.glob("*.dxf")) + sorted(target.glob("*.DXF"))
        if not produced:
            raise unreadable(
                "ODA converter produced no DXF",
                "We couldn't convert this DWG (it may be damaged or from a very new CAD version). "
                "Save it as DXF in your CAD tool and upload that.",
            )
        return read_dxf(produced[0].read_bytes(), fmt="dwg")
