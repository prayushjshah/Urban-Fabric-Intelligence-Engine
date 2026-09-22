"""Pingala / UrbanLM branding for exported files (apps/web/src/design-system/BRAND.md).

Naming: **Pingala** is the product, **UrbanLM** (monogram ULM) the company, shown quietly as
"by UrbanLM", and **Pingala 1** the model, shown in version stamps. The UrbanLM marks are copies
of the web app's traced SVGs (``apps/web/src/assets/brand/*-solid.svg``) in ``book/brand/``, so
the service never reaches into the web app at runtime. Each is one ``fill="currentColor"`` path of
straight segments (``M``/``L``/``Z``) with the windows as even-odd holes, drawn here as a PDF
vector path in one colour. Nothing is dated, so output stays byte-identical.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from importlib.resources import files

PRODUCT = "Pingala"
COMPANY = "UrbanLM"
MODEL = "Pingala 1"
BY_LINE = f"by {COMPANY}"
MODEL_LINE = f"Model: {MODEL}"

RGB = tuple[float, float, float]


def _hex(value: str) -> RGB:
    value = value.lstrip("#")
    red, green, blue = (int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return (red, green, blue)


# Owner palette and the light-theme text tokens (apps/web/src/design-system/tokens.ts).
AMALFI_TILE = "#2E5AA7"  # primary on white: 6.70:1
SEA_BREEZE = "#86C5FF"
CITRUS_ZEST = "#FFA62B"  # accent fill only; never on white, never status
CREAM_GELATO = "#F8E6A0"
INK = "#1B2330"  # text
MUTED = "#545D6B"  # textMuted, 7.5:1 on white

AMALFI_RGB = _hex(AMALFI_TILE)
INK_RGB = _hex(INK)
MUTED_RGB = _hex(MUTED)


@dataclass(frozen=True)
class Mark:
    """A traced mark: its SVG viewBox size and its sub-paths as integer points."""

    width: float
    height: float
    rings: tuple[tuple[tuple[float, float], ...], ...]


_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


@cache
def load_mark(name: str) -> Mark:
    """``name`` is ``"monogram"`` (ULM) or ``"wordmark"`` (UrbanLM)."""
    file = {"monogram": "ulm-monogram-solid.svg", "wordmark": "urbanlm-wordmark-solid.svg"}[name]
    svg = files("pingala_gateway.book").joinpath("brand", file).read_text(encoding="utf-8")
    box = re.search(r'viewBox="([^"]+)"', svg)
    path = re.search(r'\sd="([^"]+)"', svg)
    if box is None or path is None:
        raise ValueError(f"{file}: no viewBox or path")
    _, _, width, height = (float(n) for n in box.group(1).split())
    rings: list[tuple[tuple[float, float], ...]] = []
    current: list[tuple[float, float]] = []
    for command, args in re.findall(r"([MLZmlz])([^MLZmlz]*)", path.group(1)):
        if command in "ml":
            raise ValueError(f"{file}: relative path commands are not supported")
        if command in "Zz":
            if current:
                rings.append(tuple(current))
            current = []
            continue
        numbers = [float(n) for n in _NUMBER.findall(args)]
        points = list(zip(numbers[::2], numbers[1::2], strict=True))
        if command == "M" and current:
            rings.append(tuple(current))
            current = []
        current.extend(points)
    if current:
        rings.append(tuple(current))
    return Mark(width, height, tuple(rings))


def _num(value: float) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def mark_ops(name: str, x: float, y: float, height: float, colour: RGB) -> tuple[str, float]:
    """PDF content-stream operators that fill the mark in one colour with its bottom-left corner
    at ``(x, y)`` and the given height in points; returns ``(ops, width)``. SVG y runs down, so
    the transform flips it; the windows are holes by the even-odd rule (``f*``)."""
    mark = load_mark(name)
    scale = height / mark.height
    path = " ".join(
        " ".join(
            f"{int(px) if px.is_integer() else px:g} {int(py) if py.is_integer() else py:g} "
            + ("m" if i == 0 else "l")
            for i, (px, py) in enumerate(ring)
        )
        + " h"
        for ring in mark.rings
    )
    r, g, b = colour
    ops = (
        f"q {_num(r)} {_num(g)} {_num(b)} rg {_num(scale)} 0 0 {_num(-scale)} {_num(x)} "
        f"{_num(y + height)} cm {path} f* Q"
    )
    return ops, mark.width * scale
