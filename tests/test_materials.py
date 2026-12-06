"""Material colours: made-up materials and textures, no game data."""

from __future__ import annotations

import struct

from heat3d_ext_acevo import materials
from heat3d_ext_acevo.protobuf import f_bytes, f_float, f_str, f_varint


def colour_value(r, g, b, a=1.0) -> bytes:
    return f_bytes(4, f_float(1, r) + f_float(2, g) + f_float(3, b) + f_float(4, a))


def material(shader: str, params: dict, slots: dict) -> bytes:
    out = f_str(1, shader)
    for name, value in params.items():
        v = colour_value(*value) if isinstance(value, tuple) else f_float(1, value)
        out += f_bytes(4, f_str(1, name) + f_bytes(2, v))
    for name, path in slots.items():
        out += f_bytes(5, f_str(1, name) + f_bytes(2, f_str(2, path.replace("/", "\\"))))
    return out


def bc1_texture(rgb565: int, blocks: int = 64) -> tuple[bytes, bytes]:
    head = f_varint(1, 32) + f_varint(2, 8) + f_varint(3, 1) + f_varint(4, 13)
    # The blocks, then the tile's zero padding (left out of the average).
    return head, struct.pack("<HHI", rgb565, rgb565, 0) * blocks + bytes(4096)


def test_a_material_takes_its_textures_average_or_its_own_colour():
    red = bc1_texture(0xF800)
    files = {
        "content/t/a.material": material("UberMaterial", {"ksBaseColor": (0.5, 0.5, 0.5)},
                                         {"txDiffuse": "content/common/albedo2.texture", "Base_BaseColorMap": "content/t/red.texture"}),
        "content/t/b.material": material("UberMaterial", {"ksBaseColor": (0.0, 0.2, 0.9)}, {"txDiffuse": "content/common/albedo2.texture"}),
        "content/t/c.material": material("Fence", {"HasOpacityMap": 1.0}, {"Base_BaseColorMap": "content/t/missing.texture"}),
        "content/t/red.texture": red[0],
        "content/t/red.texturemips": red[1],
    }
    lib = materials.Library(lambda p: files[p])
    a = lib.material("content/t/a.material".replace("/", chr(92)))  # the game writes its paths so
    assert a.colour[0] > 0.95 and a.colour[1] < 0.05 and a.texture.endswith("red.texture")
    b = lib.material("content/t/b.material")
    assert b.colour[0] == 0.0 and abs(b.colour[1] - 0.4845) < 0.01 and abs(b.colour[2] - 0.9547) < 0.01  # sRGB of the linear value
    c = lib.material("content/t/c.material")
    assert c.colour is None and c.see_through
    assert lib.material("content/t/nothing.material").colour is None


def test_an_unknown_texture_format_is_not_guessed():
    head = f_varint(1, 4) + f_varint(2, 4) + f_varint(4, 99)
    assert materials.texture_average(head, b"\x01" * 64) is None
    assert materials.texture_average(bc1_texture(0x07E0)[0], bytes(64)) is None  # only padding
