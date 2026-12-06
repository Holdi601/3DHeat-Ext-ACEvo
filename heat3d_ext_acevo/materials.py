"""
Assetto Corsa EVO materials (`.material`) and the colour a surface is drawn in.

A material is one protobuf message, read without a schema:

    Material   1 the shader ("UberMaterial", "DynamicTrack", "Fence", ...)
               4 Param, repeated:   1 name   2 Value
               5 Slot, repeated:    1 name ("txDiffuse", "Base_BaseColorMap", ...)   2 { 2 texture path }
    Value      1 a float, or 4 { 1 r  2 g  3 b  4 a } a colour

A texture is two files: `<name>.texture`, a small header (1 width, 2 height,
3 mip levels, 4 format), and `<name>.texturemips`, the block-compressed pixels
in the GPU's 64 KiB tiled layout. The tiles' order inside the image is not
read here, so the pixels are not laid out as a picture; but a texture's
average colour does not depend on where each block lies. So every block is
decoded as it comes (BC1 for format 13, BC7 for 34), the empty padding blocks
skipped, and the mean taken: the colour the material is drawn in.

The colour of a material is that average where it has a base-colour texture
(`Base_BaseColorMap`, else `txDiffuse`; the neutral grey `albedo2` the game
puts in unused slots does not count), else its `ksBaseColor`; a material none
of this can be read for gets the part's own colour.
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass

import numpy as np

from .protobuf import Malformed, Message

#: The texture formats whose blocks are decoded: format -> (DXGI format, bytes per 4x4 block).
FORMATS = {13: (71, 8), 34: (98, 16)}
#: The slots that hold a material's base colour, the first found wins.
BASE_SLOTS = ("Base_BaseColorMap", "BaseColorMap", "txDiffuse", "ksBaseColorMap", "Red_BaseColorMap")
#: The neutral grey texture the game puts in slots a material does not use.
PLACEHOLDER = "albedo2.texture"
#: At most this many blocks are decoded for one texture's average (evenly spread).
SAMPLE_BLOCKS = 16384


@dataclass
class Material:
    shader: str
    colour: tuple[float, float, float, float] | None  # RGBA as seen (sRGB-encoded), None when nothing could be read
    texture: str | None  # the base-colour texture's path, if any
    see_through: bool = False  # alpha-tested or blended (fences, glass)


def _floats(m: Message) -> list[float]:
    out = []
    for k in (1, 2, 3, 4):
        if m.has(k):
            out.append(m.float(k))
    return out


def parse(raw: bytes) -> tuple[str, dict[str, object], dict[str, str]]:
    """(shader, params by name: float or [r, g, b, a], slots by name: texture path)."""
    m = Message.parse(raw)
    params: dict[str, object] = {}
    for p in m.msgs(4):
        name = p.str(1)
        v = p.msg(2)
        if not name or v is None:
            continue
        colour = v.msg(4)
        if colour is not None:
            params[name] = _floats(colour)
        elif v.has(1):
            params[name] = v.float(1)
    slots: dict[str, str] = {}
    for s in m.msgs(5):
        name = s.str(1)
        v = s.msg(2)
        path = v.str(2) if v is not None else ""
        if name and path:
            slots[name] = path.replace("\\", "/")
    return m.str(1), params, slots


def _dds(width: int, height: int, dxgi: int, payload: bytes) -> bytes:
    head = bytearray(128)
    head[:4] = b"DDS "
    struct.pack_into("<IIIII", head, 4, 124, 0x1007, height, width, 0)
    struct.pack_into("<II", head, 76, 32, 4)
    head[84:88] = b"DX10"
    return bytes(head) + struct.pack("<IIIII", dxgi, 3, 0, 1, 0) + payload


def linear_to_srgb(c):
    c = np.clip(np.asarray(c, dtype=np.float64), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def texture_average(header: bytes, pixels: bytes) -> tuple[float, float, float, float] | None:
    """The average colour of a texture (sRGB 0-1 and alpha), from all its blocks in any order; None if unreadable."""
    from PIL import Image

    try:
        fmt = Message.parse(header).int(4)
    except Malformed:
        return None
    if fmt not in FORMATS:
        return None
    dxgi, size = FORMATS[fmt]
    n = len(pixels) // size
    if n < 1:
        return None
    blocks = np.frombuffer(pixels, dtype=np.uint8, count=n * size).reshape(n, size)
    blocks = blocks[blocks.any(axis=1)]  # the tiles' padding is all zero
    if not len(blocks):
        return None
    if len(blocks) > SAMPLE_BLOCKS:
        blocks = blocks[np.linspace(0, len(blocks) - 1, SAMPLE_BLOCKS).astype(np.int64)]
    wide = 64
    rows = -(-len(blocks) // wide)
    grid = np.zeros((rows * wide, size), np.uint8)
    grid[: len(blocks)] = blocks
    try:
        with Image.open(io.BytesIO(_dds(wide * 4, rows * 4, dxgi, grid.tobytes()))) as im:
            rgba = np.asarray(im.convert("RGBA"), dtype=np.float64)
    except Exception:  # noqa: BLE001 - a decoder failure means "not readable"
        return None
    rgba = rgba[: (len(blocks) // wide) * 4] if len(blocks) >= wide else rgba[:4, : len(blocks) * 4]
    flat = rgba.reshape(-1, 4) / 255.0
    solid = flat[:, 3] >= 0.5
    rgb = flat[solid, :3] if solid.any() else flat[:, :3]
    return (*(float(v) for v in rgb.mean(axis=0)), float(flat[:, 3].mean()))


class Library:
    """Materials by path, read once each; `read(path)` gives a file's bytes or raises KeyError."""

    def __init__(self, read):
        self.read = read
        self._materials: dict[str, Material] = {}
        self._textures: dict[str, tuple | None] = {}

    def texture(self, path: str):
        key = path.lower()
        if key not in self._textures:
            try:
                self._textures[key] = texture_average(self.read(path), self.read(path + "mips"))
            except (KeyError, OSError, ValueError):
                self._textures[key] = None
        return self._textures[key]

    def material(self, path: str) -> Material:
        key = path.replace("\\", "/").lower()
        if key not in self._materials:
            self._materials[key] = self._read(path)
        return self._materials[key]

    def _read(self, path: str) -> Material:
        try:
            shader, params, slots = parse(self.read(path.replace("\\", "/")))
        except (KeyError, OSError, Malformed):
            return Material("", None, None)
        see = bool(params.get("HasOpacityMap")) or shader.lower() in ("fence", "glass") or (
            isinstance(params.get("blendMode"), float) and params["blendMode"] not in (0.0,) and shader.lower() == "fence")
        texture = next((slots[s] for s in BASE_SLOTS if s in slots and not slots[s].lower().endswith(PLACEHOLDER)), None)
        if texture is not None and params.get("ksHasBaseColorMap", 1.0) != 0.0:
            avg = self.texture(texture)
            if avg is not None:
                return Material(shader, (avg[0], avg[1], avg[2], 1.0), texture, see)
        base = params.get("ksBaseColor")
        if isinstance(base, list) and len(base) >= 3:
            # A shader parameter, linear as the renderer works in; written as it is seen.
            rgb = linear_to_srgb(base[:3])
            return Material(shader, (float(rgb[0]), float(rgb[1]), float(rgb[2]), 1.0), texture, see)
        return Material(shader, None, texture, see)
