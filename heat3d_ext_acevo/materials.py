"""
Assetto Corsa EVO materials (`.material`): which textures a surface is drawn
with, how they lie on it, and the colour it is drawn in from afar.

A material is one protobuf message, read without a schema:

    Material   1 the shader ("UberMaterial", "DynamicTrack", "Fence", ...)
               4 Param, repeated:   1 name   2 Value
               5 Slot, repeated:    1 name ("txDiffuse", "Base_BaseColorMap", ...)   2 { 2 texture path }
    Value      1 a float, or 2 { 1 u  2 v } a pair, or 4 { 1 r  2 g  3 b  4 a } a colour

A material keeps every parameter and slot it was ever given; the switches
say which are used. A track's own material is often a copy of a shared one
that changes only a few values:

    Material   20 the parent material's path
               21 Override, repeated: 1 parameter name   2 1 when this file's value is used, 0 for the parent's
               22 Override, repeated: 1 slot name        2 the same for a slot

Everything not marked 1 comes from the parent (itself perhaps a copy), so a
copy whose slots all hold the editor's placeholders still draws the parent's
textures. The layered shaders (`Uber*`, `DynamicTrack*`, `Fence`,
...) draw their base layer from the `Base_` slots (`Base_BaseColorMap`,
`Base_NormalMap`, `Base_RoughnessMap`, `Base_MetalnessMap`,
`Base_AmbientOcclusionMap`, `Base_OpacityMap`) when `Base_Has...Map` is on;
the plain ones (`Subsurface`, `Grass`, `CrossImpostor`, `TerrainNew`, ...)
from `txDiffuse`/`BaseColorMap`, `NormalMap`, `RoughnessMap`, ... with
`Has...Map`. The base layer's texture coordinates are the mesh's set
`Base_UVchannel` (0 when not given), times `Base_UVscale` (u, v), plus
`Base_UVpan`. The red/green/blue detail layers a splat map blends over the
base are not drawn here (the base layer alone).

`blendMode` 0 draws a surface solid, 1 blended (glass, plexi; a fence or a
painted line of this mode is cut out at half its alpha instead), 2 and 4 cut
out by its alpha (foliage, nets, decals; `a2cCutoff` the threshold when
set); `cullMode` 2 draws both sides. The game's neutral grey `albedo2` and the
editor's default maps (`editor/textures/default_material/...`) stand in for
"no texture" and do not count.

Textures are read by textures.py. The colour of a material is its base-colour
texture's average, else its `ksBaseColor`; a material none of this can be
read for gets the part's own colour.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import textures
from .protobuf import Malformed, Message

#: The neutral grey texture the game puts in slots a material does not use.
PLACEHOLDER = "albedo2.texture"
#: The editor's default maps: no texture of the material's own.
DEFAULTS = "editor/textures/default_material/"
#: Shaders that read the plain (unprefixed) slots first.
PLAIN = ("subsurface", "grass", "crossimpostor", "impostor", "terrainnew", "defaultmaterial", "particle", "glass",
         "vehicleglass", "trafficvehicleglass", "defaulttranslucent", "interiormapping")
GLASS_SHADERS = ("glass", "vehicleglass", "trafficvehicleglass", "defaulttranslucent")
GLASS_WORDS = ("glass", "plexi", "window", "windscreen", "windshield", "vetro", "screen_transp", "transparent")
#: Shaders the game cuts out by their alpha whatever their blend mode says.
CUTOUT_SHADERS = ("fence", "grass", "crossimpostor", "impostor")

SLOTS = {
    "base": (("Base_BaseColorMap", "Base_HasBaseColorMap"), ("BaseColorMap", "HasBaseColorMap"),
             ("txDiffuse", "HasBaseColorMap"), ("ksBaseColorMap", "ksHasBaseColorMap")),
    "opacity": (("Base_OpacityMap", "Base_HasOpacityMap"), ("OpacityMap", "HasOpacityMap")),
    "normal": (("Base_NormalMap", "Base_HasNormalMap"), ("NormalMap", "HasNormalMap"), ("txNormal", "ksHasNormalMap")),
    "roughness": (("Base_RoughnessMap", "Base_HasRoughnessMap"), ("RoughnessMap", "HasRoughnessMap"),
                  ("txRoughness", "ksHasRoughnessMap")),
    "metal": (("Base_MetalnessMap", "Base_HasMetalnessMap"), ("MetalnessMap", "HasMetalnessMap"), ("txMetalness", "")),
    "ao": (("Base_AmbientOcclusionMap", "Base_HasAmbientOcclusionMap"), ("AmbientOcclusionMap", "HasAmbientOcclusionMap"),
           ("txAO", "")),
}


@dataclass
class Material:
    shader: str
    colour: tuple[float, float, float, float] | None  # RGBA as seen (sRGB-encoded), None when nothing could be read
    texture: str | None  # the base-colour texture's path, if any
    see_through: bool = False  # drawn half see-through without its texture (nets, fences, glass)
    alpha: str = "OPAQUE"  # OPAQUE | MASK | BLEND
    cutoff: float = 0.5
    double_sided: bool = False
    glass: bool = False
    uv_set: int = 0  # the mesh's texture-coordinate set the base layer uses
    uv_scale: tuple[float, float] = (1.0, 1.0)
    uv_offset: tuple[float, float] = (0.0, 0.0)
    maps: dict[str, str] = field(default_factory=dict)  # opacity / normal / roughness / metal / ao -> texture path
    roughness: float | None = None
    metallic: float | None = None
    params: dict = field(default_factory=dict, repr=False)  # as parse() gives them
    slots: dict = field(default_factory=dict, repr=False)

    @property
    def vehicle(self) -> bool:
        """A car's shader (`UberVehicleMaterial`, `VehicleGlass`, ...)."""
        return self.shader.lower().startswith(("ubervehicle", "vehicle"))


def colour_param(params: dict, name: str) -> tuple[float, float, float] | None:
    """A colour parameter (linear, as the renderer works in), zeros the file left out filled in; None if not given."""
    v = params.get(name)
    if not isinstance(v, list) or len(v) == 2:
        return None
    v = (list(v) + [0.0, 0.0, 0.0])[:3]
    return (float(v[0]), float(v[1]), float(v[2]))


def _floats(m: Message) -> list[float]:
    return [m.float(k) for k in (1, 2, 3, 4) if m.has(k)]


def parse(raw: bytes) -> tuple[str, dict[str, object], dict[str, str]]:
    """(shader, params by name: float, [u, v] or [r, g, b, a], slots by name: texture path)."""
    m = Message.parse(raw)
    params: dict[str, object] = {}
    for p in m.msgs(4):
        name = p.str(1)
        v = p.msg(2)
        if not name or v is None:
            continue
        colour = v.msg(4)
        pair = v.msg(2)
        if colour is not None:
            params[name] = _floats(colour)
        elif pair is not None:
            params[name] = [pair.float(1), pair.float(2)]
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


@dataclass
class Inherit:
    """A material's parent and which of its own values it keeps (`parse_inherit`)."""

    parent: str = ""
    params: dict[str, bool] = field(default_factory=dict)  # name -> this file's value is used
    slots: dict[str, bool] = field(default_factory=dict)


def parse_inherit(raw: bytes) -> Inherit:
    """Field 20 (the parent) and the override switches of fields 21 (parameters) and 22 (slots)."""
    m = Message.parse(raw)
    out = Inherit(m.str(20).replace("\\", "/"))
    for num, into in ((21, out.params), (22, out.slots)):
        for o in m.msgs(num):
            name = o.str(1)
            if name:
                into[name] = o.int(2) == 1
    return out


def merge(parent: tuple[dict, dict], own: tuple[dict, dict], inherit: Inherit) -> tuple[dict, dict]:
    """A copy's parameters and slots over its parent's: its own value where it is marked as used (or the parent
    has none), the parent's everywhere else."""
    out = []
    for theirs, mine, keep in ((parent[0], own[0], inherit.params), (parent[1], own[1], inherit.slots)):
        got = dict(theirs)
        for name, v in mine.items():
            if keep.get(name, False) or name not in theirs:
                got[name] = v
        out.append(got)
    return out[0], out[1]


def linear_to_srgb(c):
    c = np.clip(np.asarray(c, dtype=np.float64), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def real(path: str | None) -> bool:
    low = (path or "").lower()
    return bool(low) and not low.endswith(PLACEHOLDER) and DEFAULTS not in low


def slot(kind: str, shader: str, params: dict, slots: dict) -> str | None:
    """The texture a material reads for `kind`: the first used slot (its switch on, or no switch) with a real map."""
    order = list(SLOTS[kind])
    if shader.lower() in PLAIN:
        order = order[1:] + order[:1]
    for name, switch in order:
        path = slots.get(name)
        if not real(path):
            continue
        on = params.get(switch, 1.0) if switch else 1.0
        if isinstance(on, float) and on == 0.0:
            continue
        return path
    return None


def texture_average(header: bytes, pixels: bytes) -> tuple[float, float, float, float] | None:
    """The average colour of a texture (sRGB 0-1 and alpha) from a small level; None if unreadable."""
    try:
        rgba = textures.decode(header, pixels, 64).reshape(-1, 4).astype(np.float64) / 255.0
    except (textures.Unreadable, ValueError):
        return None
    solid = rgba[:, 3] >= 0.5
    rgb = rgba[solid, :3] if solid.any() else rgba[:, :3]
    return (*(float(v) for v in rgb.mean(axis=0)), float(rgba[:, 3].mean()))


def _pair(v, default: float) -> tuple[float, float]:
    if not isinstance(v, list) or len(v) < 2:
        return (default, default)
    # A pair left at zero is one never set (the file leaves zeros out): the default.
    return tuple(float(x) if x != 0.0 or default == 0.0 else default for x in v[:2])  # type: ignore[return-value]


#: Where a material whose base layer has no texture of its own shows its look instead, in this order: its first
#: splat layer (a quarry rock, a fence's net: the base only the placeholder under it), its glow (a screen, a lit
#: sign), the room behind a window. (slot, switch, the prefix of its UV parameters)
STAND_INS = (("Red_BaseColorMap", "Red_HasBaseColorMap", "Red_"), ("Base_EmissiveMap", "Base_HasEmissiveMap", "Base_"),
             ("EmissiveMap", "HasEmissiveMap", ""), ("InteriorMapping_Texture", "", ""))


def stand_in(params: dict, slots: dict) -> tuple[str, str] | None:
    """(texture, UV prefix) a material with no base texture is drawn with; None when it has none of STAND_INS."""
    for name, switch, prefix in STAND_INS:
        path = slots.get(name)
        if not real(path):
            continue
        if prefix == "Red_" and params.get("Red_Enable", 1.0) == 0.0:
            continue
        if switch and params.get(switch, 1.0) == 0.0:
            continue
        return path, prefix
    return None


def describe(shader: str, params: dict, slots: dict, name: str = "") -> Material:
    """Everything but the colour: textures, alpha, sides, texture coordinates."""
    low = shader.lower()
    base = slot("base", shader, params, slots)
    uv_prefix = "" if low in PLAIN else "Base_"
    if base is None and (got := stand_in(params, slots)) is not None:
        base, uv_prefix = got
    maps = {k: p for k in ("opacity", "normal", "roughness", "metal", "ao") if (p := slot(k, shader, params, slots))}
    blend = params.get("blendMode")
    blend = int(blend) if isinstance(blend, float) else 0
    glass = low in GLASS_SHADERS or (blend == 1 and any(w in name.lower() for w in GLASS_WORDS))
    if glass:
        alpha = "BLEND"
    elif blend in (1, 2, 4) or low in CUTOUT_SHADERS or (low in ("subsurface",) and "opacity" in maps):
        alpha = "MASK"
    else:
        alpha = "OPAQUE"
    cut = params.get("a2cCutoff")
    cutoff = float(cut) if isinstance(cut, float) and 0.05 <= cut <= 0.95 else 0.5
    prefix = uv_prefix
    channel = params.get(prefix + "UVchannel", params.get("UVchannel"))
    uv_set = int(channel) if isinstance(channel, float) and 0 <= channel <= 3 else 0
    rough = params.get("Base_Roughness", params.get("Roughness"))
    metal = params.get("Base_Metalness", params.get("ksMetalness"))
    # Without its texture a surface can only be half see-through where its holes matter most: nets, fences, glass.
    see = glass or low in ("fence", "glass") or bool(params.get("HasOpacityMap"))
    return Material(
        shader, None, base, see, alpha, cutoff,
        double_sided=params.get("cullMode") == 2.0 or alpha != "OPAQUE", glass=glass, uv_set=uv_set,
        uv_scale=_pair(params.get(prefix + "UVscale"), 1.0), uv_offset=_pair(params.get(prefix + "UVpan"), 0.0),
        maps=maps,
        roughness=float(np.clip(rough, 0.0, 1.0)) if isinstance(rough, float) else None,
        metallic=float(np.clip(metal, 0.0, 1.0)) if isinstance(metal, float) else None,
        params=params, slots=slots,
    )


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

    def resolved(self, path: str, depth: int = 0) -> tuple[str, dict, dict] | None:
        """(shader, params, slots) of a material with its parents' values filled in; None if it cannot be read."""
        try:
            raw = self.read(path.replace("\\", "/"))
            shader, params, slots = parse(raw)
            inherit = parse_inherit(raw)
        except (KeyError, OSError, Malformed):
            return None
        if inherit.parent and depth < 8 and inherit.parent.lower() != path.replace("\\", "/").lower():
            up = self.resolved(inherit.parent, depth + 1)
            if up is not None:
                params, slots = merge((up[1], up[2]), (params, slots), inherit)
                shader = shader or up[0]
        return shader, params, slots

    def _read(self, path: str) -> Material:
        got = self.resolved(path)
        if got is None:
            return Material("", None, None)
        shader, params, slots = got
        stem = path.replace("\\", "/").rsplit("/", 1)[-1]
        out = describe(shader, params, slots, stem)
        if out.texture is not None:
            avg = self.texture(out.texture)
            if avg is not None:
                out.colour = (avg[0], avg[1], avg[2], 1.0)
                return out
        # A shader parameter, linear as the renderer works in; written as it is seen. A car's materials give
        # their colour as the base layer's (`Base_Basecolor`), the rest as `ksBaseColor`.
        base = colour_param(params, "Base_Basecolor") if out.vehicle else None
        if base is None:
            base = colour_param(params, "ksBaseColor")
        if base is not None:
            rgb = linear_to_srgb(base)
            out.colour = (float(rgb[0]), float(rgb[1]), float(rgb[2]), 1.0)
        return out
