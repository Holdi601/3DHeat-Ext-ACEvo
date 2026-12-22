"""
Assetto Corsa EVO textures: `<name>.texture` (a small header) and
`<name>.texturemips` (the pixels), read into pictures.

The header is one protobuf message:

    1 width   2 height   3 mip levels   4 format (see FORMATS)
    6 layers (1 for a plain picture, 6 for a cube)   13 1 when the pixels are in 64 KiB tiles

The pixels are every mip level in turn, the largest first. In the tiled
layout (all of the game's textures for tracks and cars) each level is cut into
64 KiB tiles; the tiles of a level follow each other row by row, and inside a
tile the elements (a 4x4 block of a compressed format, else a pixel) are also
plain rows. A tile holds 65,536 bytes of elements, as many across as the
standard tile shape for its element size gives:

    16-byte elements (BC3, BC5, BC6H, BC7)    64 x  64
     8-byte elements (BC1, BC4, 16-bit RGBA) 128 x  64
     4-byte elements (8-bit RGBA)            128 x 128
     2-byte elements                         256 x 128
     1-byte elements                         256 x 256

A level that does not fill its last tiles is padded with zeros to whole tiles
(across and down), and the small levels are not packed together: each takes
at least one tile. Without field 13 the levels are plain rows, one after the
other.

Only plain pictures (one layer) are read; a level is decoded by Pillow's DDS
reader (all the block formats), so no block decoder lives here.
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass

import numpy as np

from .protobuf import Malformed, Message

TILE = 65536

#: The game's format numbers: (bytes per element, pixels per element side, DXGI format, what it holds).
#: "srgb" formats hold colours as seen; the rest hold data (normals, roughness, masks) or linear colours.
FORMATS: dict[int, tuple[int, int, int, str]] = {
    2: (4, 1, 28, "rgba"),       # R8G8B8A8_UNORM
    3: (4, 1, 29, "rgba"),       # R8G8B8A8_UNORM_SRGB
    5: (4, 1, 87, "bgra"),       # B8G8R8A8_UNORM
    6: (4, 1, 91, "bgra"),       # B8G8R8A8_UNORM_SRGB
    12: (8, 4, 71, "bc1"),       # BC1_UNORM
    13: (8, 4, 71, "bc1"),       # BC1_UNORM_SRGB (decoded as BC1_UNORM: the same blocks)
    16: (16, 4, 77, "bc3"),      # BC3_UNORM
    17: (16, 4, 77, "bc3"),      # BC3_UNORM_SRGB (decoded as BC3_UNORM)
    26: (16, 4, 95, "bc6h"),     # BC6H_UF16 (normal maps, three channels)
    27: (8, 4, 80, "bc4"),       # BC4_UNORM (one channel: roughness, occlusion, masks)
    33: (16, 4, 98, "bc7"),      # BC7_UNORM
    34: (16, 4, 98, "bc7"),      # BC7_UNORM_SRGB (decoded as BC7_UNORM)
    35: (16, 4, 83, "bc5"),      # BC5_UNORM (two-channel normal maps)
}
#: Elements across one 64 KiB tile, by element size in bytes.
TILE_WIDE = {16: 64, 8: 128, 4: 128, 2: 256, 1: 256}


class Unreadable(ValueError):
    """A texture this reader cannot turn into a picture."""


@dataclass
class Header:
    width: int
    height: int
    levels: int
    format: int
    layers: int = 1
    tiled: bool = False

    @classmethod
    def parse(cls, raw: bytes) -> "Header":
        try:
            m = Message.parse(raw)
        except Malformed as e:
            raise Unreadable(f"not a texture header ({e})") from None
        return cls(m.int(1), m.int(2), max(1, m.int(3)), m.int(4), max(1, m.int(6) if m.has(6) else 1), m.int(13) == 1)

    def encode(self) -> bytes:
        """The header's bytes (for the tests' made-up textures)."""
        from .protobuf import f_varint

        out = f_varint(1, self.width) + f_varint(2, self.height) + f_varint(3, self.levels) + f_varint(4, self.format)
        out += f_varint(6, self.layers)
        if self.tiled:
            out += f_varint(13, 1)
        return out


def level_size(h: Header, level: int) -> tuple[int, int, int]:
    """(elements across, elements down, bytes the level takes in the file)."""
    if h.format not in FORMATS:
        raise Unreadable(f"texture format {h.format} is not read")
    size, block, _, _ = FORMATS[h.format]
    w = max(1, h.width >> level)
    hh = max(1, h.height >> level)
    ew, eh = -(-w // block), -(-hh // block)
    if not h.tiled:
        return ew, eh, ew * eh * size
    tw = TILE_WIDE[size]
    th = TILE // size // tw
    return ew, eh, -(-ew // tw) * -(-eh // th) * TILE


def level_bytes(h: Header, pixels: bytes | memoryview, level: int) -> bytes:
    """One level's elements as plain rows (untiled), `ew * eh * size` bytes."""
    if h.layers != 1:
        raise Unreadable(f"a texture of {h.layers} layers (a cube or an array) is not read")
    if not 0 <= level < h.levels:
        raise Unreadable(f"no level {level} in a texture of {h.levels}")
    size = FORMATS[h.format][0] if h.format in FORMATS else 0
    at = sum(level_size(h, k)[2] for k in range(level))
    ew, eh, nbytes = level_size(h, level)
    if at + nbytes > len(pixels):
        raise Unreadable(f"level {level} runs past the end ({at + nbytes} > {len(pixels)} bytes)")
    raw = np.frombuffer(pixels, dtype=np.uint8, count=nbytes, offset=at)
    if not h.tiled:
        return raw.tobytes()
    tw = TILE_WIDE[size]
    th = TILE // size // tw
    tx, ty = -(-ew // tw), -(-eh // th)
    grid = raw.reshape(ty, tx, th, tw, size).transpose(0, 2, 1, 3, 4).reshape(ty * th, tx * tw, size)
    return np.ascontiguousarray(grid[:eh, :ew]).tobytes()


def tile(h: Header, plain: list[bytes]) -> bytes:
    """The inverse of `level_bytes` for every level: plain rows of elements -> the file's layout (the tests' textures)."""
    out = bytearray()
    for level, raw in enumerate(plain):
        ew, eh, nbytes = level_size(h, level)
        size = FORMATS[h.format][0]
        if not h.tiled:
            out += raw
            continue
        tw = TILE_WIDE[size]
        th = TILE // size // tw
        tx, ty = -(-ew // tw), -(-eh // th)
        grid = np.zeros((ty * th, tx * tw, size), np.uint8)
        grid[:eh, :ew] = np.frombuffer(raw, np.uint8).reshape(eh, ew, size)
        out += grid.reshape(ty, th, tx, tw, size).transpose(0, 2, 1, 3, 4).tobytes()
        assert len(out) % TILE == 0 and nbytes
    return bytes(out)


def _dds(width: int, height: int, dxgi: int, payload: bytes) -> bytes:
    head = bytearray(128)
    head[:4] = b"DDS "
    struct.pack_into("<IIIII", head, 4, 124, 0x1007, height, width, 0)
    struct.pack_into("<II", head, 76, 32, 4)
    head[84:88] = b"DX10"
    return bytes(head) + struct.pack("<IIIII", dxgi, 3, 0, 1, 0) + payload


def pick_level(h: Header, largest: int) -> int:
    """The smallest level still at least `largest` pixels across (the finest if none is)."""
    k = 0
    while k + 1 < h.levels and max(h.width >> (k + 1), h.height >> (k + 1)) >= largest:
        k += 1
    return k


def resize_bands(im, size: tuple[int, int], resample):
    """An image resized channel by channel. Pillow weights an RGBA image's colour by its alpha when it resizes,
    so where alpha is 0 the colour came out black: wrong where alpha is data (masks, layer weights, gloss)."""
    from PIL import Image

    if im.mode != "RGBA":
        return im.resize(size, resample)
    return Image.merge("RGBA", [band.resize(size, resample) for band in im.split()])


def decode(header: bytes | Header, pixels: bytes, largest: int | None = None, level: int | None = None) -> np.ndarray:
    """A texture as RGBA uint8 (h, w, 4), from the level nearest `largest` pixels across, shrunk to at most that.
    One-channel formats come back grey (R = G = B), two-channel ones with B = 0, as stored."""
    from PIL import Image

    h = header if isinstance(header, Header) else Header.parse(header)
    if h.format not in FORMATS:
        raise Unreadable(f"texture format {h.format} is not read")
    if h.width < 1 or h.height < 1:
        raise Unreadable("a texture of no size")
    size, block, dxgi, kind = FORMATS[h.format]
    k = level if level is not None else (pick_level(h, largest) if largest else 0)
    raw = level_bytes(h, pixels, k)
    w, hh = max(1, h.width >> k), max(1, h.height >> k)
    if block == 1:
        rgba = np.frombuffer(raw, np.uint8).reshape(hh, w, 4)
        if kind == "bgra":
            rgba = rgba[:, :, [2, 1, 0, 3]]
        rgba = np.ascontiguousarray(rgba)
    else:
        ew, eh = -(-w // 4), -(-hh // 4)
        try:
            with Image.open(io.BytesIO(_dds(ew * 4, eh * 4, dxgi, raw))) as im:
                im.load()
                rgba = np.asarray(im.convert("RGBA"))[:hh, :w]
        except Exception as e:  # noqa: BLE001 - any decoder failure means "not readable"
            raise Unreadable(f"the blocks do not decode ({e})") from None
    if largest and max(w, hh) > largest:
        s = largest / max(w, hh)
        im = resize_bands(Image.fromarray(np.ascontiguousarray(rgba), "RGBA"), (max(1, round(w * s)), max(1, round(hh * s))), Image.LANCZOS)
        rgba = np.asarray(im)
    return np.ascontiguousarray(rgba)


# ----------------------------------------------------------------- images for an output file

JPEG_QUALITY = 85
NORMAL_QUALITY = 90
#: Longest sides in a course: base colour, normal and roughness/metal maps (the viewer packs a level's images
#: into one atlas).
LEVEL_BASE = 512
LEVEL_MAPS = 256
#: Longest sides on a car: body (paint, livery) colour, other parts' colour, normal and roughness/metal maps.
CAR_BASE = 1024
CAR_SMALL = 256
CAR_MAPS = 512


def encode(image: np.ndarray, *, alpha: bool, quality: int = JPEG_QUALITY) -> tuple[bytes, str]:
    """PNG where the alpha is used, else JPEG."""
    from PIL import Image

    out = io.BytesIO()
    if alpha:
        Image.fromarray(np.ascontiguousarray(image), "RGBA").save(out, format="PNG", optimize=True)
        return out.getvalue(), "image/png"
    Image.fromarray(np.ascontiguousarray(image[:, :, :3]), "RGB").save(out, format="JPEG", quality=quality)
    return out.getvalue(), "image/jpeg"


def _resized(image: np.ndarray, width: int, height: int) -> np.ndarray:
    from PIL import Image

    if image.shape[1] == width and image.shape[0] == height:
        return image
    mode = "RGBA" if image.ndim == 3 and image.shape[2] == 4 else "L"
    return np.asarray(resize_bands(Image.fromarray(np.ascontiguousarray(image), mode), (width, height), Image.BILINEAR))


def to_linear(rgb8: np.ndarray) -> np.ndarray:
    c = rgb8.astype(np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def to_srgb(lin: np.ndarray) -> np.ndarray:
    c = np.clip(lin, 0.0, 1.0)
    c = np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)
    return np.clip(np.round(c * 255.0), 0, 255).astype(np.uint8)


def _colour(params: dict, name: str):
    from .materials import colour_param

    return colour_param(params, name)


def normal_rgb(rgba: np.ndarray, two_channel: bool) -> np.ndarray:
    """A tangent-space normal map as glTF wants it (RGB, +Y green up); a two-channel map gets its Z rebuilt."""
    out = rgba[:, :, :3].copy()
    if two_channel:
        x = rgba[:, :, 0].astype(np.float64) / 127.5 - 1.0
        y = rgba[:, :, 1].astype(np.float64) / 127.5 - 1.0
        z = np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0))
        out[:, :, 2] = np.clip(np.round((z + 1.0) * 127.5), 0, 255).astype(np.uint8)
    return out


@dataclass
class Look:
    """What a material is drawn with, as image numbers into `Images.images` (None: not drawn with one)."""

    image: int | None
    alpha: str  # OPAQUE | MASK | BLEND, as the image allows
    colour: tuple[float, float, float, float]  # the image's average colour (as seen), alpha for BLEND
    normal: int | None = None
    mr: int | None = None
    occlusion: bool = False


class Images:
    """
    The images of one output file: each texture decoded once, made at most
    `base` (colour) or `maps` (normal, roughness/metal) pixels across, encoded
    (JPEG, PNG where its alpha cuts a surface out) and kept once however many
    materials use it. `read(path)` gives a file's bytes or raises KeyError.
    """

    def __init__(self, read, *, base: int = 512, maps: int = 256, extras: bool = True):
        self.read = read
        self.base_px = base
        self.maps_px = maps
        self.extras = extras  # write normal and roughness/metal maps
        self.images: list[tuple[bytes, str]] = []
        self.failed: dict[str, str] = {}
        self._pixels: dict[tuple[str, int], np.ndarray | None] = {}
        self._hash: dict[bytes, int] = {}
        self._looks: dict[tuple, Look | None] = {}

    def forget(self) -> None:
        """Let the decoded pixels go (the encoded images and the looks stay): between cars."""
        self._pixels.clear()

    @property
    def bytes(self) -> int:
        return sum(len(d) for d, _ in self.images)

    def pixels(self, path: str, largest: int) -> np.ndarray | None:
        key = (path.lower(), largest)
        if key not in self._pixels:
            try:
                h = Header.parse(self.read(path))
                self._pixels[key] = decode(h, self.read(path + "mips"), largest)
            except (KeyError, OSError, Unreadable) as e:
                self.failed[path] = str(e) if not isinstance(e, KeyError) else "not in the packages"
                self._pixels[key] = None
        return self._pixels[key]

    def fmt(self, path: str) -> int | None:
        try:
            return Header.parse(self.read(path)).format
        except (KeyError, OSError, Unreadable):
            return None

    def add(self, data: bytes, mime: str) -> int:
        import hashlib

        digest = hashlib.sha1(data).digest()
        if digest not in self._hash:
            self.images.append((data, mime))
            self._hash[digest] = len(self.images) - 1
        return self._hash[digest]

    def look(self, m, largest: int | None = None) -> Look | None:
        """A material's look (materials.Material); None when its base colour has no readable texture. A car's
        layered paint (a splat map choosing between the base and three colours) is baked into one image."""
        largest = largest or self.base_px
        key = (m.texture, m.alpha, tuple(sorted(m.maps.items())), m.roughness, m.metallic, largest,
               m.slots.get("SpatMap") if m.vehicle else None, repr(sorted((k, v) for k, v in m.params.items() if "Basecolor" in k))
               if m.vehicle else None)
        if key not in self._looks:
            rgba = self._paint(m, largest) if m.vehicle else None
            if rgba is None and m.texture:
                got = self.pixels(m.texture, largest)
                if got is not None:
                    rgba = got.copy()
                    tint = _colour(m.params, "Base_Basecolor") if m.vehicle else None
                    if tint is not None and max(tint) <= 1.0 and min(tint) < 0.999:
                        rgba[:, :, :3] = to_srgb(to_linear(rgba[:, :, :3]) * np.asarray(tint))
            self._looks[key] = self._finish(m, rgba) if rgba is not None else None
        return self._looks[key]

    def _paint(self, m, largest: int) -> np.ndarray | None:
        """Base layer x its colour, then the red, green and blue layers' colours where the splat map's channel says."""
        from .materials import real

        splat_path = m.slots.get("SpatMap")
        layers = [(k, _colour(m.params, f"{name}_Basecolor"), name) for k, name in enumerate(("Red", "Green", "Blue"))]
        layers = [(k, c, name) for k, c, name in layers if c is not None and m.params.get(f"{name}_Enable", 1.0) != 0.0]
        if not real(splat_path) or not layers:
            return None
        splat = self.pixels(splat_path, largest)
        if splat is None:
            return None
        h, w = splat.shape[:2]
        base = np.ones((h, w, 3))
        if m.texture:
            got = self.pixels(m.texture, largest)
            if got is not None:
                base = to_linear(_resized(got, w, h)[:, :, :3])
        tint = _colour(m.params, "Base_Basecolor")
        col = base * (np.asarray(tint) if tint is not None else 1.0)
        for k, c, name in layers:
            colour = np.asarray(c)
            own = m.slots.get(f"{name}_BaseColorMap")
            if real(own):
                got = self.pixels(own, 64)
                if got is not None:
                    colour = colour * to_linear(got[:, :, :3]).reshape(-1, 3).mean(axis=0)
            wt = splat[:, :, k:k + 1].astype(np.float64) / 255.0
            col = col * (1.0 - wt) + colour * wt
        out = np.full((h, w, 4), 255, np.uint8)
        out[:, :, :3] = to_srgb(col)
        return out

    def _finish(self, m, rgba: np.ndarray) -> Look:
        alpha = m.alpha
        if alpha != "OPAQUE" and "opacity" in m.maps:
            mask = self.pixels(m.maps["opacity"], max(rgba.shape[:2]))
            if mask is not None:
                rgba = rgba.copy()
                rgba[:, :, 3] = _resized(np.ascontiguousarray(mask[:, :, 0]), rgba.shape[1], rgba.shape[0])
        cut = rgba[:, :, 3] < 250
        if alpha == "MASK" and not cut.any():
            alpha = "OPAQUE"  # nothing to cut out
        solid = rgba[:, :, 3] >= 128
        rgb = rgba[solid, :3] if solid.any() else rgba.reshape(-1, 4)[:, :3]
        avg = rgb.reshape(-1, 3).mean(axis=0) / 255.0
        a = 1.0
        if alpha == "BLEND" and not cut.any():
            a = 0.35  # glass with no alpha of its own: see-through as glass
        data, mime = encode(rgba, alpha=alpha != "OPAQUE" and bool(cut.any()))
        look = Look(self.add(data, mime), alpha, (float(avg[0]), float(avg[1]), float(avg[2]), a))
        if self.extras:
            look.normal = self.normal(m.maps.get("normal"))
            look.mr, look.occlusion = self.mr(m.maps.get("roughness"), m.maps.get("metal"), m.maps.get("ao"),
                                              m.roughness, m.metallic)
        return look

    def normal(self, path: str | None) -> int | None:
        if not path:
            return None
        rgba = self.pixels(path, self.maps_px)
        if rgba is None:
            return None
        f = self.fmt(path)
        two = f is not None and FORMATS.get(f, (0, 0, 0, ""))[3] in ("bc5", "bc5s")
        data, mime = encode(normal_rgb(rgba, two), alpha=False, quality=NORMAL_QUALITY)
        return self.add(data, mime)

    def mr(self, rough: str | None, metal: str | None, ao: str | None, rough_value: float | None = None,
           metal_value: float | None = None) -> tuple[int | None, bool]:
        """glTF's metallic-roughness image: R occlusion (255 without), G roughness, B metallic, a missing map filled
        with the material's own value; (index, has occlusion)."""
        got = {k: self.pixels(p, self.maps_px) for k, p in (("r", rough), ("m", metal), ("o", ao)) if p}
        got = {k: v for k, v in got.items() if v is not None}
        if "r" not in got and "m" not in got:
            return None, False
        w = max(v.shape[1] for v in got.values())
        h = max(v.shape[0] for v in got.values())
        out = np.zeros((h, w, 4), np.uint8)
        out[:, :, 3] = 255
        out[:, :, 0] = _resized(np.ascontiguousarray(got["o"][:, :, 0]), w, h) if "o" in got else 255
        out[:, :, 1] = _resized(np.ascontiguousarray(got["r"][:, :, 0]), w, h) if "r" in got else round(255 * (0.9 if rough_value is None else rough_value))
        out[:, :, 2] = _resized(np.ascontiguousarray(got["m"][:, :, 0]), w, h) if "m" in got else round(255 * (metal_value or 0.0))
        data, mime = encode(out, alpha=False, quality=NORMAL_QUALITY)
        return self.add(data, mime), "o" in got
