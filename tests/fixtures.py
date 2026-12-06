"""A made-up Assetto Corsa EVO install: a content package with one car and one track of two layouts, and a mod package."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from heat3d_ext_acevo import kspkg, mesh

KEY = bytes.fromhex("0123456789abcdef")  # made up; the game's own value is never in this repository


def box(lo, hi):
    """A box's 8 corners and 12 triangles."""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    p = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], dtype=np.float32)
    t = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]], dtype=np.uint32)
    return p, t


def merge(*items):
    pos, tri, base = [], [], 0
    for p, t in items:
        pos.append(p)
        tri.append(t + base)
        base += len(p)
    return np.concatenate(pos), np.concatenate(tri)


def car_mesh() -> bytes:
    """A 4.4 m car: a body and four wheels hanging from wheel bones, two levels of detail."""
    body = box((-0.9, 0.15, -2.2), (0.9, 1.2, 2.2))
    wheels = [box((x - 0.12, 0.0, z - 0.33), (x + 0.12, 0.66, z + 0.33)) for x, z in ((0.8, 1.4), (-0.8, 1.4), (0.8, -1.4), (-0.8, -1.4))]
    # The car's left is +x (the wheels named LF/LR sit at +x).
    pos, tri = merge(body, *wheels)
    bone_of = np.r_[np.zeros(8), np.full(8, 1), np.full(8, 2), np.full(8, 3), np.full(8, 4)]
    bones = [("ROOT", "", np.eye(4)), ("WHEEL_LF", "ROOT", np.eye(4)), ("WHEEL_RF", "ROOT", np.eye(4)),
             ("WHEEL_LR", "ROOT", np.eye(4)), ("WHEEL_RR", "ROOT", np.eye(4))]
    ranges = [("EXT_CARPAINT", 0, 36), ("EXT_TYRE", 36, 4 * 36)]
    lod0 = {"positions": pos, "indices": tri, "bone_of": bone_of, "bones": bones, "ranges": ranges}
    lod1 = dict(lod0, distance=50.0)
    return mesh.encode([lod0, lod1])


def strip(x0, x1, z0, z1, y=0.0):
    p = np.array([[x0, y, z0], [x1, y, z0], [x1, y, z1], [x0, y, z1]], dtype=np.float32)
    return p, np.array([[0, 2, 1], [0, 3, 2]], dtype=np.uint32)


def track_mesh(material: str, *rects) -> bytes:
    pos, tri = merge(*(strip(*r) for r in rects))
    return mesh.encode([{"positions": pos, "indices": tri, "ranges": [(material, 0, tri.size)]}])


def content_files() -> dict[str, bytes]:
    files = {
        "content/cars/ks_test_gt/models/test_gt_ext.mesh": car_mesh(),
        "content/cars/ks_test_gt/models/test_gt_cockpit.mesh": car_mesh(),
        "content/cars/ks_test_gt/ui/car.json": json.dumps({"name": "Testa GT 2024", "brand": "Testa", "class": "GT3",
                                                         "year": 2024, "specs": {"bhp": "550bhp", "weight": "1300kg"}}).encode(),
        "content/cars/common_assets/parts/tyres/tyre.mesh": car_mesh(),
        "content/tracks/test_ring/models/road.mesh": track_mesh("TRACK_ASPHALT", (-6, 6, -200, 200)),
        "content/tracks/test_ring/models/grass.mesh": track_mesh("GRASS_01", (-40, -6, -200, 200), (6, 40, -200, 200)),
        "content/tracks/test_ring/models/kerbs.mesh": track_mesh("KERB_RED", (-7, -6, -20, 20)),
        "content/tracks/test_ring/models/stand.mesh": track_mesh("BUILDING_FACADE", (50, 60, 0, 30)),
        "content/tracks/test_ring/models/shadow_road.mesh": track_mesh("TRACK_ASPHALT", (-6, 6, -200, 200)),
        "content/tracks/test_ring/layout_gp/track.json": json.dumps({"name": "Test Ring GP", "length": "4.2 km"}).encode(),
        "content/tracks/test_ring/layout_short/track.json": json.dumps({"name": "Test Ring Short", "length": 2100}).encode(),
        "content/tracks/test_ring/layout_short/models/chicane.mesh": track_mesh("KERB_CHICANE", (-3, 3, 0, 5)),
    }
    return files


def make_install(tmp: Path, *, mods: bool = True) -> Path:
    install = tmp / "Assetto Corsa EVO"
    install.mkdir(parents=True, exist_ok=True)
    kspkg.write_package(install / "content.kspkg", content_files(), KEY,
                        folders=("content", "content/cars", "content/tracks"))
    if mods:
        user = tmp / "user" / "ACE"
        (user / "mods").mkdir(parents=True, exist_ok=True)
        kspkg.write_package(user / "mods" / "mod_oval.kspkg", {
            "content/tracks/mod_oval/models/road.mesh": track_mesh("ROAD_TARMAC", (-8, 8, -100, 100)),
        }, bytes.fromhex("fedcba9876543210"))
    return install
