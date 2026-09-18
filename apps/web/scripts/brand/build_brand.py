"""Build the UrbanLM brand assets (logos, favicons, app icons) from the owner's source PNGs.

Dev-only. Tracing uses vtracer (MIT); nothing here is a runtime dependency of the web app.

    uv run --no-project --with pillow --with numpy --with scipy --with vtracer \
        python apps/web/scripts/brand/build_brand.py MONOGRAM.png WORDMARK.png

MONOGRAM.png  "ULM" skyline letters, black ink (transparent or white background).
WORDMARK.png  "UrbanLM" skyline letters, black ink on a transparent background.

Outputs (paths relative to apps/web):
    src/assets/brand/ulm-monogram.svg         detailed monogram, fill="currentColor"
    src/assets/brand/urbanlm-wordmark.svg     detailed wordmark, fill="currentColor"
    src/assets/brand/ulm-monogram-solid.svg   simplified monogram (windows filled), for small sizes
    public/favicon.svg                        simplified monogram tile, light/dark aware
    public/favicon.ico                        16/32/48
    public/apple-touch-icon.png               180
    public/icon-192.png, public/icon-512.png  maskable (content inside the 80 % safe zone)
    public/brand/urbanlm-wordmark.png         1x/2x transparent PNG fallbacks (black ink)
    public/brand/ulm-monogram.png
"""

from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path

import numpy as np
import vtracer
from PIL import Image
from scipy import ndimage

WEB = Path(__file__).resolve().parents[2]
ASSETS = WEB / "src" / "assets" / "brand"
PUBLIC = WEB / "public"

AMALFI = (0x2E, 0x5A, 0xA7)
CREAM = (0xF8, 0xE6, 0xA0)
INK_DARK = "#1B2A44"  # deep navy used as the dark-mode tile (see BRAND.md)


def ink_mask(path: Path) -> np.ndarray:
    """True where the logo ink is (opaque and dark). Windows and background are False."""
    rgba = np.asarray(Image.open(path).convert("RGBA")).astype(np.int32)
    lum = rgba[..., :3].mean(axis=2)
    mask = (rgba[..., 3] >= 128) & (lum < 128)
    # Drop specks (JPEG-ish noise from the generator) smaller than a few pixels.
    labels, n = ndimage.label(mask)
    sizes = ndimage.sum(mask, labels, range(1, n + 1))
    keep = np.zeros(n + 1, bool)
    keep[1:] = sizes >= 40
    mask = keep[labels]
    ys, xs = np.nonzero(mask)
    return mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


def solid(mask: np.ndarray, max_hole: int) -> np.ndarray:
    """Fill window holes (but keep letter counters, which are larger than `max_hole` px) so the
    letters read as clean silhouettes at small sizes."""
    padded = np.pad(mask, 1)
    holes, n = ndimage.label(~padded)
    sizes = ndimage.sum(~padded, holes, range(1, n + 1))
    outside = holes[0, 0]
    fill = np.zeros(n + 1, bool)
    fill[1:] = sizes <= max_hole
    fill[outside] = False
    out = padded | fill[holes]
    # Close the hairline slits between window columns so edges don't look ragged.
    out = ndimage.binary_closing(out, structure=np.ones((3, 3)), iterations=1, border_value=0)
    return out[1:-1, 1:-1]


def downscale(mask: np.ndarray, width: int) -> np.ndarray:
    h, w = mask.shape
    if w <= width:
        return mask
    img = Image.fromarray((mask * 255).astype(np.uint8), "L")
    img = img.resize((width, round(h * width / w)), Image.Resampling.LANCZOS)
    return np.asarray(img) >= 128


def to_png_bytes(mask: np.ndarray) -> bytes:
    img = Image.fromarray(np.where(mask, 0, 255).astype(np.uint8), "L").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def trace(mask: np.ndarray, speckle: int) -> tuple[str, int, int]:
    """Trace a binary mask to one compound path; returns (d, width, height)."""
    pad = 4
    padded = np.pad(mask, pad)
    svg = vtracer.convert_raw_image_to_svg(
        to_png_bytes(padded),
        img_format="png",
        colormode="binary",
        mode="polygon",  # the letters are rectilinear skylines — straight segments are exact and small
        filter_speckle=speckle,
        corner_threshold=60,
        length_threshold=4.0,
        path_precision=1,
    )
    parts: list[str] = []
    for d, tx, ty in re.findall(
        r'<path d="([^"]+)"[^>]*transform="translate\(([-\d.]+),([-\d.]+)\)"', svg
    ):
        parts.append(offset_path(d, float(tx) - pad, float(ty) - pad))
    h, w = mask.shape
    return " ".join(parts), w, h


def offset_path(d: str, dx: float, dy: float) -> str:
    """Bake a translate into an absolute M/L/Z polygon path and round to integers."""
    tokens = re.findall(r"[MLZ]|-?\d+(?:\.\d+)?", d)
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in "MLZ":
            out.append(t)
            i += 1
            continue
        x = round(float(tokens[i]) + dx)
        y = round(float(tokens[i + 1]) + dy)
        out.append(f"{x} {y}")
        i += 2
    s = " ".join(out)
    return re.sub(r" ?([MLZ]) ?", r"\1", s)


def write_svg(path: Path, d: str, w: int, h: int, title: str) -> None:
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img">'
        f"<title>{title}</title>"
        f'<path fill="currentColor" fill-rule="evenodd" d="{d}"/></svg>\n',
        encoding="utf-8",
        newline="\n",
    )


def render(mask: np.ndarray, size: tuple[int, int], fill=(0, 0, 0)) -> Image.Image:
    """Area-resample a mask into an RGBA image of the given size (anti-aliased)."""
    alpha = Image.fromarray((mask * 255).astype(np.uint8), "L").resize(size, Image.Resampling.LANCZOS)
    img = Image.new("RGBA", size, fill + (0,))
    img.putalpha(alpha)
    return img


def icon(mask: np.ndarray, size: int, content: float, radius: float) -> Image.Image:
    """Amalfi Tile tile with the cream monogram centred; `content` = fraction of width used."""
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bg = Image.new("RGBA", (size, size), AMALFI + (255,))
    rmask = Image.new("L", (size * 4, size * 4), 0)
    from PIL import ImageDraw

    ImageDraw.Draw(rmask).rounded_rectangle(
        (0, 0, size * 4 - 1, size * 4 - 1), radius=int(radius * size * 4), fill=255
    )
    tile.paste(bg, (0, 0), rmask.resize((size, size), Image.Resampling.LANCZOS))
    h, w = mask.shape
    tw = max(1, round(size * content))
    th = max(1, round(tw * h / w))
    glyph = render(mask, (tw, th), CREAM)
    tile.alpha_composite(glyph, ((size - tw) // 2, (size - th) // 2 + round(size * 0.02)))
    return tile


def main(mono_src: Path, word_src: Path) -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    (PUBLIC / "brand").mkdir(parents=True, exist_ok=True)

    mono = ink_mask(mono_src)
    word = ink_mask(word_src)
    # Windows are ~6x10 px in the sources; letter counters (b, a) are thousands of px.
    mono_solid = solid(mono, max_hole=600)
    word_solid = solid(word, max_hole=600)

    for name, mask, speckle, title in (
        ("ulm-monogram.svg", mono, 4, "ULM"),
        ("urbanlm-wordmark.svg", downscale(word, 1400), 3, "UrbanLM"),
        ("ulm-monogram-solid.svg", mono_solid, 8, "ULM"),
        ("urbanlm-wordmark-solid.svg", word_solid, 8, "UrbanLM"),
    ):
        d, w, h = trace(mask, speckle)
        write_svg(ASSETS / name, d, w, h, title)
        print(f"{name}: {w}x{h}, {(ASSETS / name).stat().st_size / 1024:.1f} KiB")

    preview = os.environ.get("BRAND_PREVIEW_DIR")
    if preview:
        for base, mask in (("word_solid", word_solid), ("mono_solid", mono_solid)):
            h, w = mask.shape
            for hh in (18, 28, 120):
                bg = Image.new("RGBA", (round(w * hh / h) + 8, hh + 8), (255, 255, 255, 255))
                bg.alpha_composite(render(mask, (round(w * hh / h), hh)), (4, 4))
                bg.save(Path(preview) / f"{base}_{hh}.png")

    # PNG fallbacks (black ink, transparent) at 1x/2x for places that can't take SVG (e-mail, OG).
    for base, mask, height in (("urbanlm-wordmark", word, 64), ("ulm-monogram", mono, 64)):
        h, w = mask.shape
        for scale in (1, 2):
            hh = height * scale
            img = render(mask, (round(w * hh / h), hh))
            suffix = "" if scale == 1 else "@2x"
            img.save(PUBLIC / "brand" / f"{base}{suffix}.png", optimize=True)

    # Favicon SVG: simplified monogram on an Amalfi tile; dark mode swaps to a navy tile.
    d, w, h = trace(mono_solid, 8)
    s = 32 / (w * 1.18)  # letters span ~85 % of the tile
    ox = (32 - w * s) / 2
    oy = (32 - h * s) / 2 + 0.6
    (PUBLIC / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        "<style>.t{fill:#2E5AA7}.g{fill:#F8E6A0}"
        f"@media (prefers-color-scheme:dark){{.t{{fill:{INK_DARK}}}.g{{fill:#86C5FF}}}}</style>"
        '<rect class="t" width="32" height="32" rx="7"/>'
        f'<path class="g" transform="translate({ox:.2f} {oy:.2f}) scale({s:.5f})" d="{d}"/></svg>\n',
        encoding="utf-8",
        newline="\n",
    )

    # Raster icons. Small sizes use the solid silhouette; large ones keep the window detail.
    ico_frames = [icon(mono_solid, n, 0.86, 0.22) for n in (16, 32, 48)]
    ico_frames[2].save(PUBLIC / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)], append_images=ico_frames[:2])
    # Apple touch icon: iOS applies its own rounding, so a full-bleed square tile.
    icon(mono, 180, 0.72, 0.0).convert("RGB").save(PUBLIC / "apple-touch-icon.png", optimize=True)
    # Maskable icons: full-bleed tile, glyph inside the central 80 % safe zone (diameter).
    for n in (192, 512):
        icon(mono, n, 0.66, 0.0).convert("RGB").save(PUBLIC / f"icon-{n}.png", optimize=True)
    for p in sorted(PUBLIC.glob("*.png")) + [PUBLIC / "favicon.ico", PUBLIC / "favicon.svg"]:
        print(f"{p.name}: {p.stat().st_size / 1024:.1f} KiB")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
