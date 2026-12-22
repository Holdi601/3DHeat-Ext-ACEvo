"""Textures, textured courses and the textured car file: made-up textures and materials, no game data."""

from __future__ import annotations

import io
import json
import struct

import numpy as np
import pytest
from PIL import Image

from heat3d_ext_acevo import cars, cli, kspkg, materials, mesh, textures
from heat3d_ext_acevo.protobuf import f_bytes, f_float, f_str

from .fixtures import CAR, KEY, TRACK, WHEEL_AT, box, content_files, merge, win


def rgb565(r: int, g: int, b: int) -> int:
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def bc1_solid(colours: np.ndarray) -> np.ndarray:
    """BC1 blocks (eh, ew, 8), each one solid colour (eh, ew, 3) as 5:6:5."""
    eh, ew = colours.shape[:2]
    out = np.zeros((eh, ew, 8), np.uint8)
    c = (colours[..., 0].astype(np.uint32) >> 3 << 11) | (colours[..., 1].astype(np.uint32) >> 2 << 5) | (colours[..., 2].astype(np.uint32) >> 3)
    out[..., 0] = c & 255
    out[..., 1] = c >> 8
    out[..., 2] = c & 255
    out[..., 3] = c >> 8
    return out


def bc3_solid(colours: np.ndarray, alpha: int = 255) -> np.ndarray:
    """BC3 blocks (eh, ew, 16): a solid alpha block, then the BC1 colour block."""
    eh, ew = colours.shape[:2]
    out = np.zeros((eh, ew, 16), np.uint8)
    out[..., 0] = alpha
    out[..., 1] = alpha
    out[..., 8:] = bc1_solid(colours)
    return out


def pattern(ew: int, eh: int) -> np.ndarray:
    """A colour per element that tells where it lies: red by x, green by y."""
    y, x = np.mgrid[0:eh, 0:ew]
    out = np.zeros((eh, ew, 3), np.uint8)
    out[..., 0] = (x * 255 // max(1, ew - 1)) & 0xF8
    out[..., 1] = (y * 255 // max(1, eh - 1)) & 0xFC
    out[..., 2] = 64
    return out


def texture(width: int, height: int, fmt: int, levels: int = 1, *, tiled: bool = True, alpha: int = 255,
            colour=None) -> tuple[bytes, bytes, list[np.ndarray]]:
    """A made-up texture in the game's layout: (header, pixels, each level's expected colours per element)."""
    h = textures.Header(width, height, levels, fmt, 1, tiled)
    plain, expect = [], []
    for k in range(levels):
        w, hh = max(1, width >> k), max(1, height >> k)
        size, block = textures.FORMATS[fmt][:2]
        ew, eh = -(-w // block), -(-hh // block)
        cols = pattern(ew, eh) if colour is None else np.tile(np.asarray(colour, np.uint8), (eh, ew, 1))
        expect.append(cols)
        if fmt in (12, 13):
            plain.append(bc1_solid(cols).tobytes())
        elif fmt in (16, 17):
            plain.append(bc3_solid(cols, alpha).tobytes())
        else:
            px = np.full((eh, ew, 4), alpha, np.uint8)
            px[..., :3] = cols
            plain.append(px.tobytes())
    return h.encode(), textures.tile(h, plain), expect


def block_colours(rgba: np.ndarray, block: int) -> np.ndarray:
    return rgba[::block, ::block, :3]


@pytest.mark.parametrize("fmt,width,height", [(13, 1024, 256), (13, 200, 72), (17, 512, 512), (17, 300, 40), (3, 300, 130)])
def test_tiled_levels_come_out_as_pictures(fmt, width, height):
    head, pixels, expect = texture(width, height, fmt, levels=3)
    size, block = textures.FORMATS[fmt][:2]
    # Every level fills whole 64 KiB tiles: the file is as long as the tiles of all levels.
    assert len(pixels) % textures.TILE == 0
    assert len(pixels) == sum(textures.level_size(textures.Header.parse(head), k)[2] for k in range(3))
    for k in range(3):
        rgba = textures.decode(head, pixels, level=k)
        assert rgba.shape[:2] == (max(1, height >> k), max(1, width >> k))
        got = block_colours(rgba, block).astype(int)
        want = expect[k].astype(int)
        # 5:6:5 rounding for the block formats.
        assert np.abs(got - want).max() <= (8 if block == 4 else 0)


def test_tile_shapes_by_element_size():
    # 16-byte blocks: 64 x 64 a tile; 8-byte: 128 x 64; 4-byte pixels: 128 x 128.
    for fmt, across, down in ((17, 64, 64), (13, 128, 64), (3, 128, 128)):
        size, block = textures.FORMATS[fmt][:2]
        h = textures.Header(across * block * 2, down * block, 1, fmt, 1, True)
        assert textures.level_size(h, 0)[2] == 2 * textures.TILE
        h = textures.Header(across * block + block, down * block, 1, fmt, 1, True)  # one element over: a second tile
        assert textures.level_size(h, 0)[2] == 2 * textures.TILE


def test_plain_rows_without_the_tiled_flag_and_unreadable_cases():
    head, pixels, expect = texture(64, 32, 13, levels=2, tiled=False)
    assert len(pixels) == 16 * 8 * 8 + 8 * 4 * 8
    rgba = textures.decode(head, pixels, level=1)
    assert np.abs(block_colours(rgba, 4).astype(int) - expect[1].astype(int)).max() <= 8
    with pytest.raises(textures.Unreadable):
        textures.decode(head, pixels[:100])  # shorter than its levels
    with pytest.raises(textures.Unreadable):
        textures.decode(textures.Header(4, 4, 1, 99).encode(), bytes(64))  # a format not read
    with pytest.raises(textures.Unreadable):
        textures.decode(textures.Header(4, 4, 1, 13, layers=6).encode(), bytes(65536 * 6))  # a cube


def test_level_picked_for_a_size_and_shrunk():
    head, pixels, _ = texture(1024, 256, 13, levels=4)
    h = textures.Header.parse(head)
    assert textures.pick_level(h, 512) == 1 and textures.pick_level(h, 300) == 1 and textures.pick_level(h, 64) == 3
    assert textures.decode(head, pixels, 300).shape[:2] == (75, 300)


def test_two_channel_normals_get_their_z_back():
    flat = np.zeros((2, 2, 4), np.uint8)
    flat[..., :2] = 128
    n = textures.normal_rgb(flat, two_channel=True)
    assert n[0, 0, 2] == 255
    tilted = flat.copy()
    tilted[..., 0] = 255  # x = 1: z = 0
    assert textures.normal_rgb(tilted, two_channel=True)[0, 0, 2] == 128


# ----------------------------------------------------------------- materials


def value(v) -> bytes:
    if isinstance(v, tuple) and len(v) == 2:
        return f_bytes(2, f_float(1, v[0]) + f_float(2, v[1]))
    if isinstance(v, tuple):
        return f_bytes(4, b"".join(f_float(k + 1, c) for k, c in enumerate(v)))
    return f_float(1, v)


def material(shader: str, params: dict, slots: dict) -> bytes:
    out = f_str(1, shader)
    for name, v in params.items():
        out += f_bytes(4, f_str(1, name) + f_bytes(2, value(v)))
    for name, path in slots.items():
        out += f_bytes(5, f_str(1, name) + f_bytes(2, f_str(2, win(path))))
    return out


def test_materials_say_which_maps_alpha_sides_and_coordinates():
    shader, params, slots = materials.parse(material("UberMaterial", {
        "blendMode": 2.0, "cullMode": 2.0, "a2cCutoff": 0.3, "Base_UVscale": (4.0, 2.0), "Base_UVpan": (0.5, 0.0),
        "Base_HasNormalMap": 1.0, "Base_HasRoughnessMap": 0.0, "Base_Roughness": 0.7},
        {"Base_BaseColorMap": "content/t/a.texture", "txDiffuse": "content/t/old.texture", "Base_NormalMap": "content/t/a_nm.texture",
         "Base_RoughnessMap": "content/t/a_r.texture", "Base_MetalnessMap": "editor/textures/default_material/metal.texture"}))
    m = materials.describe(shader, params, slots, "fence_a")
    assert m.texture == "content/t/a.texture" and m.alpha == "MASK" and m.cutoff == pytest.approx(0.3) and m.double_sided
    assert m.uv_scale == pytest.approx((4.0, 2.0)) and m.uv_offset == pytest.approx((0.5, 0.0))
    assert m.maps == {"normal": "content/t/a_nm.texture"}  # roughness switched off, the editor's default metal map no map
    assert m.roughness == pytest.approx(0.7)
    # A plain shader reads txDiffuse first; a blended glass material is BLEND.
    m = materials.describe(*materials.parse(material("Subsurface", {"blendMode": 0.0}, {
        "Base_BaseColorMap": "content/t/b.texture", "txDiffuse": "content/t/c.texture"})))
    assert m.texture == "content/t/c.texture" and m.alpha == "OPAQUE" and not m.double_sided
    m = materials.describe(*materials.parse(material("UberMaterial", {"blendMode": 1.0}, {})), "pit_glass")
    assert m.alpha == "BLEND" and m.glass
    m = materials.describe(*materials.parse(material("UberMaterial", {"blendMode": 1.0}, {})), "whiteline")
    assert m.alpha == "MASK" and not m.glass


# ----------------------------------------------------------------- a textured install


def tex_files(path: str, *args, **kw) -> dict[str, bytes]:
    head, pixels, _ = texture(*args, **kw)
    return {path: head, path + "mips": pixels}


def uv_strip(material: str, path: str, rect) -> bytes:
    x0, x1, z0, z1 = rect
    p = np.array([[x0, 0, z0], [x1, 0, z0], [x1, 0, z1], [x0, 0, z1]], dtype=np.float32)
    t = np.array([[0, 2, 1], [0, 3, 2]], dtype=np.uint32)
    uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32)
    return mesh.encode([{"positions": p, "indices": t, "uvs": [uv], "ranges": [(material, 0, t.size, win(path))]}])


def textured_install(tmp):
    files = content_files()
    t = f"{TRACK}/textures"
    files.update(tex_files(f"{t}/asphalt.texture", 256, 256, 13, levels=2, colour=(60, 60, 64)))
    files.update(tex_files(f"{t}/asphalt_nm.texture", 64, 64, 12, colour=(128, 128, 255)))
    files.update(tex_files(f"{t}/fence.texture", 128, 128, 17, alpha=0, colour=(200, 200, 200)))
    files[f"{TRACK}/materials/asphalt.material"] = material("DynamicTrack", {"Base_UVscale": (8.0, 8.0)}, {
        "Base_BaseColorMap": f"{t}/asphalt.texture", "Base_NormalMap": f"{t}/asphalt_nm.texture"})
    files[f"{TRACK}/materials/fence.material"] = material("Fence", {"blendMode": 1.0, "cullMode": 2.0}, {
        "Base_BaseColorMap": f"{t}/fence.texture"})
    files[f"{TRACK}/meshes/road.mesh"] = uv_strip("TRACK_ASPHALT", f"{TRACK}/materials/asphalt.material", (-6, 6, -200, 200))
    files[f"{TRACK}/meshes/stand.mesh"] = uv_strip("FENCE_NET", f"{TRACK}/materials/fence.material", (50, 60, 0, 30))
    # The car: a layered paint (a splat map: red where its red channel is) and a decal sheet.
    c = f"{CAR}/textures"
    splat = np.zeros((64, 64, 3), np.uint8)
    splat[:, :32, 0] = 255
    head = textures.Header(64, 64, 1, 13, 1, True)
    files[f"{c}/EXT_Skin_D.texture"] = head.encode()
    files[f"{c}/EXT_Skin_D.texturemips"] = textures.tile(head, [bc1_solid(splat[::4, ::4]).tobytes()])
    files.update(tex_files(f"{c}/EXT_Decals_C.texture", 128, 128, 17, alpha=0, colour=(250, 250, 250)))
    files[f"{CAR}/materials/EXT_CARPAINT.material"] = material("UberVehicleMaterial", {
        "Base_Basecolor": (0.02, 0.02, 0.02), "Red_Basecolor": (0.8, 0.0, 0.0), "Red_Enable": 1.0, "Base_Roughness": 0.3},
        {"SpatMap": f"{c}/EXT_Skin_D.texture"})
    files[f"{CAR}/materials/EXT_DECALS.material"] = material("UberVehicleMaterial", {"blendMode": 2.0}, {
        "Base_BaseColorMap": f"{c}/EXT_Decals_C.texture"})
    files[f"{CAR}/materials/EXT_BRAKE_DISC_METAL.material"] = material("UberVehicleMaterial", {
        "Base_Basecolor": (0.2, 0.2, 0.2)}, {})
    body = box((-0.9, 0.15, -2.2), (0.9, 1.2, 2.2))
    decal = box((-0.91, 0.5, -0.5), (0.91, 0.8, 0.5))
    discs = [box((x - 0.02, y - 0.17, z - 0.17), (x + 0.02, y + 0.17, z + 0.17)) for x, y, z in WHEEL_AT.values()]
    pos, tri = merge(body, decal, *discs)
    uv = np.c_[(pos[:, 0] + 1) / 2, (pos[:, 2] + 2.2) / 4.4].astype(np.float32)
    bones = [("CAR_BODY", "", np.eye(4))]
    for k, (x, y, z) in WHEEL_AT.items():
        m = np.eye(4)
        m[3, :3] = (x, y, z)
        bones += [(f"WHEEL_{k}", "CAR_BODY", m), (f"DISC_{k}", f"WHEEL_{k}", np.eye(4))]
    names = [b[0] for b in bones]
    bone_of = np.r_[np.zeros(16), *[np.full(8, names.index(f"DISC_{k}")) for k in WHEEL_AT]]
    ranges = [("EXT_CARPAINT", 0, 36, win(f"{CAR}/materials/EXT_CARPAINT.material")),
              ("EXT_DECALS", 36, 36, win(f"{CAR}/materials/EXT_DECALS.material")),
              ("EXT_BRAKE_DISC_METAL", 72, 4 * 36, win(f"{CAR}/materials/EXT_BRAKE_DISC_METAL.material"))]
    files[f"{CAR}/meshes/test_gt_exterior.mesh"] = mesh.encode([{"positions": pos, "indices": tri, "bone_of": bone_of,
                                                                  "bones": bones, "ranges": ranges, "uvs": [uv]}])
    install = tmp / "Assetto Corsa EVO"
    install.mkdir(parents=True, exist_ok=True)
    kspkg.write_package(install / "content.kspkg", files, KEY, folders=("content", "content/cars", "content/tracks"))
    return install


def read_glb(path):
    raw = path.read_bytes()
    n = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:20 + n])
    return doc, raw[28 + n:]


def test_course_draws_each_surface_with_its_texture(tmp_path):
    install = textured_install(tmp_path)
    out = tmp_path / "courses"
    assert cli.main(["course", "test_ring@layout_gp", "--install", str(install), "-o", str(out), "--no-trees"]) == 0
    doc, binary = read_glb(out / "test_ring__layout_gp.glb")
    mats = {m["name"]: m for m in doc["materials"]}
    road = mats["asphalt"]
    assert "baseColorTexture" in road["pbrMetallicRoughness"] and "normalTexture" in road
    fence = mats["fence"]
    assert fence["alphaMode"] == "MASK" and fence["doubleSided"] is True
    # Every image decodes; the fence's (alpha used) is a PNG, the road's a JPEG.
    for k, im in enumerate(doc["images"]):
        v = doc["bufferViews"][im["bufferView"]]
        Image.open(io.BytesIO(binary[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]])).load()
    tex = doc["textures"][fence["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
    assert doc["images"][tex["source"]]["mimeType"] == "image/png"
    tex = doc["textures"][road["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
    assert doc["images"][tex["source"]]["mimeType"] == "image/jpeg"
    # The road's texture coordinates carry the material's scale; every primitive keeps its colour as COLOR_0.
    node = next(m for m in doc["meshes"] if m["name"] == "ground:road")
    prim = node["primitives"][0]
    assert {"TEXCOORD_0", "COLOR_0"} <= set(prim["attributes"])
    acc = doc["accessors"][prim["attributes"]["TEXCOORD_0"]]
    v = doc["bufferViews"][acc["bufferView"]]
    uv = np.frombuffer(binary, "<f4", acc["count"] * 2, v["byteOffset"]).reshape(-1, 2)
    assert uv.max() == pytest.approx(8.0)
    # Without textures: colours only, as 0.2.0 wrote.
    assert cli.main(["course", "test_ring@layout_gp", "--install", str(install), "-o", str(out), "--no-textures"]) == 0
    doc, _ = read_glb(out / "test_ring__layout_gp.glb")
    assert "images" not in doc


def test_car_file_carries_the_paint_decals_and_texture_coordinates(tmp_path):
    install = textured_install(tmp_path)
    out = tmp_path / "cars.h3dcars"
    assert cli.main(["cars", "--install", str(install), "-o", str(out), "--only", "ks_testa_gt"]) == 0
    raw = out.read_bytes()
    assert raw[:8] == b"H3DCARS3"
    header, blobs = cars.read_pack(out)
    assert header["version"] == 3
    car = header["cars"][0]
    mats = {m["name"]: m for m in car["materials"]}
    paint, decal, disc = mats["EXT_CARPAINT"], mats["EXT_DECALS"], mats["EXT_BRAKE_DISC_METAL"]
    assert paint["kind"] == "paint" and "texture" in paint and paint["alphaMode"] == "OPAQUE" and paint["roughness"] == 0.3
    assert decal["kind"] == "decal" and decal["alphaMode"] == "MASK" and decal["doubleSided"] is True
    assert "texture" not in disc and disc["colour"][0] == pytest.approx(0.4845, abs=0.01)  # its own colour, as seen
    # The images sit in the file outside the cars' data, each decodable where its entry says.
    for im in car["images"]:
        assert im["at"] % 4 == 0
        data = raw[im["at"]:im["at"] + im["bytes"]]
        with Image.open(io.BytesIO(data)) as pic:
            assert pic.size == (im["width"], im["height"])
            assert pic.format == ("PNG" if im["mime"] == "image/png" else "JPEG")
    paint_image = car["images"][paint["texture"]]
    with Image.open(io.BytesIO(raw[paint_image["at"]:paint_image["at"] + paint_image["bytes"]])) as pic:
        rgb = np.asarray(pic.convert("RGB")).astype(int)
    # The splat map's red half is the red paint, the rest the base layer's near-black.
    assert rgb[32, 8, 0] > 200 and rgb[32, 8, 1] < 40 and rgb[32, 56].max() < 60
    assert paint["colour"][0] > 0.3
    # The body's pieces carry texture coordinates (4-byte aligned in the car's data); wheels without a textured
    # material none.
    data = blobs[0]
    lod0 = car["lods"][0]
    body = next(p for p in lod0["parts"] if p["role"] == "body")["pieces"][0]
    assert body["uvAt"] >= 0 and body["uvAt"] % 4 == 0 and body["uv2At"] == -1
    uv = np.frombuffer(data, "<f4", body["vertices"] * 2, body["uvAt"]).reshape(-1, 2)
    assert 0 <= uv.min() and uv.max() <= 1
    wheel = next(p for p in lod0["parts"] if p["role"] == "wheel")["pieces"][0]
    assert wheel["uvAt"] == -1
    # Without textures the file stays version 2.
    assert cli.main(["cars", "--install", str(install), "-o", str(out), "--no-textures"]) == 0
    assert out.read_bytes()[:8] == b"H3DCARS2"


def test_shrinking_keeps_colour_where_alpha_is_zero():
    # Alpha here is data (a mask or layer weight), not opacity: Pillow alone would weight the colour by it.
    rgba = np.zeros((64, 64, 4), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 200, 120, 40
    head = textures.Header(64, 64, 1, 2).encode()
    got = textures.decode(head, rgba.tobytes(), 16)
    assert got.shape == (16, 16, 4)
    assert np.abs(got[..., :3].astype(int) - [200, 120, 40]).max() <= 1 and got[..., 3].max() == 0
    small = textures._resized(rgba, 8, 8)
    assert np.abs(small[..., :3].astype(int) - [200, 120, 40]).max() <= 1
