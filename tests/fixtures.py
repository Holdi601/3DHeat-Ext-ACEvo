"""A made-up Assetto Corsa EVO install, laid out the way the game lays out its content: a content package with one
car (an exterior model with wheel bones, rims and a shared tyre named by a rim set, the car's data file) and one
track (a main scene placing its models, two layouts' scenes with their splines, a grid placed by a turned container,
timing gates, pit boxes), and a mod package with a track made without a scene."""

from __future__ import annotations

import numpy as np

from heat3d_ext_acevo import kspkg, mesh, scene
from heat3d_ext_acevo.protobuf import f_bytes, f_float, f_str, f_varint

KEY = bytes.fromhex("0123456789abcdef")  # made up; the game's own value is never in this repository
CAR = "content/cars/ks_testa_gt"
TRACK = "content/tracks/test_ring"
TYRE = "content/cars/common_assets/parts/tyres/meshes/test/tyre_test"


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


def translate(x, y, z):
    m = np.eye(4)
    m[3, :3] = (x, y, z)
    return m


#: The wheels' centres in the car's model: its left at +x, its front at +z.
WHEEL_AT = {"LF": (0.8, 0.33, 1.4), "RF": (-0.8, 0.33, 1.4), "LR": (0.8, 0.33, -1.4), "RR": (-0.8, 0.33, -1.4)}


def car_mesh() -> bytes:
    """A 4.4 m car's exterior: the body and four brake discs on disc bones, two levels of detail. The wheel bones
    sit under the hub bones, as the game's do."""
    body = box((-0.9, 0.15, -2.2), (0.9, 1.2, 2.2))
    discs = [box((x - 0.02, y - 0.17, z - 0.17), (x + 0.02, y + 0.17, z + 0.17)) for x, y, z in WHEEL_AT.values()]
    pos, tri = merge(body, *discs)
    bones = [("CAR_BODY", "", np.eye(4))]
    for c, (x, y, z) in WHEEL_AT.items():
        hub = (x - 0.05 * np.sign(x), y - 0.1, z)
        bones += [(f"HUB_{c}", "CAR_BODY", translate(*hub)),
                  (f"WHEEL_{c}", f"HUB_{c}", translate(x - hub[0], y - hub[1], 0.0)),
                  (f"DISC_{c}", f"WHEEL_{c}", np.eye(4))]
    names = [b[0] for b in bones]
    bone_of = np.r_[np.zeros(8), *[np.full(8, names.index(f"DISC_{c}")) for c in WHEEL_AT]]
    ranges = [("EXT_CARPAINT", 0, 36), ("EXT_BRAKE_DISC_METAL", 36, 4 * 36)]
    lod0 = {"positions": pos, "indices": tri, "bone_of": bone_of, "bones": bones, "ranges": ranges}
    lod1 = dict(lod0, distance=50.0)
    return mesh.encode([lod0, lod1])


def centred(material: str, half) -> bytes:
    """A rim or a tyre: a model centred on its axle."""
    p, t = box(tuple(-h for h in half), half)
    return mesh.encode([{"positions": p, "indices": t, "ranges": [(material, 0, t.size)]}])


def rimmesh() -> bytes:
    """A rim set: the left and right rims (5, 6), their blurred copies (7, 8), the tyre (9)."""
    win = lambda p: p.replace("/", "\\")  # noqa: E731 - the game writes its paths so
    return (f_float(2, 18.0) + f_str(5, win(f"{CAR}/meshes/test_gt_rim_lf.mesh")) + f_str(6, win(f"{CAR}/meshes/test_gt_rim_rf.mesh"))
            + f_str(7, win(f"{CAR}/meshes/test_gt_rim_blur_lf.mesh")) + f_str(8, win(f"{CAR}/meshes/test_gt_rim_blur_rf.mesh"))
            + f_str(9, win(f"{TYRE}.tyremesh")))


def cardata(name: str, mass: float) -> bytes:
    return f_bytes(1, f_float(1, mass) + f_str(2, name) + f_float(6, 120.0)) + f_bytes(2, f_float(2, 2.9))


def strip(x0, x1, z0, z1, y=0.0):
    p = np.array([[x0, y, z0], [x1, y, z0], [x1, y, z1], [x0, y, z1]], dtype=np.float32)
    return p, np.array([[0, 2, 1], [0, 3, 2]], dtype=np.uint32)


def track_mesh(material: str, *rects) -> bytes:
    pos, tri = merge(*(strip(*r) for r in rects))
    return mesh.encode([{"positions": pos, "indices": tri, "ranges": [(material, 0, tri.size)]}])


def loop(x0, x1, z0, z1, step=10.0):
    """A closed centre line: up one side, across, down the other (its last point short of the first)."""
    zs = np.arange(z0, z1 + 0.01, step)
    pts = [(x0, 0, z) for z in zs] + [(x1, 0, z) for z in zs[::-1]]
    return pts


def win(path: str) -> str:
    return path.replace("/", "\\")


def track_scenes() -> dict[str, bytes]:
    t = TRACK
    info = f_bytes(111, f_bytes(1, f_varint(1, 1) + f_str(2, "TEST RING") + f_bytes(4, f_float(1, 11.5) + f_float(2, 44.25))))

    def start(i):
        return f_bytes(104, f_varint(1, 3) + f_varint(2, i))

    main = scene.encode([
        {"name": "trackInfo", "type": "Track Info", "payload": info},
        {"name": "road", "type": "SMesh", "mesh": win(f"{t}/meshes/road.mesh")},
        {"name": "grass", "type": "SMesh", "mesh": win(f"{t}/meshes/grass.mesh")},
        {"name": "kerbs_t1", "type": "SMesh", "mesh": win(f"{t}/meshes/kerbs.mesh"), "position": (-6.5, 0, 0)},
        {"name": "stand", "type": "SMesh", "mesh": win(f"{t}/meshes/stand.mesh")},
        {"name": "shadow", "type": "SMesh", "mesh": win(f"{t}/meshes/shadow_road.mesh")},
        {"name": "birches", "type": "ISMesh", "mesh_path": win(f"{t}/meshes/tree_birch.mesh"), "instances": [(30, 0, 0), (30, 0, 50)]},
        {"name": "pitlane_spline", "type": "Spline", "spline": [(-15, 0, z) for z in range(-150, 151, 10)]},
        {"name": "layout_gp", "type": "Container", "contains": win(f"{t}/containers/layout_gp.scene")},
        {"name": "layout_short", "type": "Container", "contains": win(f"{t}/containers/layout_short.scene")},
        {"name": "barriers_short", "type": "Container", "contains": win(f"{t}/containers/barriers_layout_short.scene")},
        # The grid's slots lie along the container's x; turned 90 degrees about y they run down the straight.
        {"name": "SpawnPoints_Grid", "type": "Container", "contains": win(f"{t}/containers/spawnpoints_grid.scene"),
         "position": (0, 0, -150), "rotation": (0, 90, 0)},
        {"name": "pit_boxes", "type": "Container", "contains": win(f"{t}/containers/spawnpoints_pitlane.scene")},
        {"name": "timelines", "type": "Container", "contains": win(f"{t}/containers/timelines_default.scene")},
        {"name": "cameras", "type": "Container", "contains": win(f"{t}/containers/camera_sequence_race.scene")},
    ])
    gp = scene.encode([
        {"name": "track_center_spline", "type": "Spline", "spline": loop(0, 40, -200, 200)},
        {"name": "track_limits_left", "type": "Spline", "spline": [(x + 6, y, z) for x, y, z in loop(0, 40, -200, 200)]},
        {"name": "track_limits_right", "type": "Spline", "spline": [(x - 6, y, z) for x, y, z in loop(0, 40, -200, 200)]},
        {"name": "ideal_line", "type": "Spline", "spline": [(x + 1, y, z) for x, y, z in loop(0, 40, -200, 200)]},
    ])
    short = scene.encode([
        {"name": "short_track_center_spline", "type": "Spline", "spline": loop(0, 20, -100, 100)},
    ])
    barriers_short = scene.encode([
        {"name": "chicane", "type": "SMesh", "mesh": win(f"{t}/meshes/chicane.mesh")},
    ])
    grid = scene.encode([{"name": f"grid_{i + 1}", "type": "Start Pos", "position": (8 * i, 0.5, 0), "payload": start(i)}
                         for i in (2, 0, 1)])
    pits = scene.encode([{"name": f"pit_{i}", "type": "Start Pos", "position": (-15, 0.5, -50 + 12 * i), "payload": start(i)}
                         for i in range(3)])
    gates = [[(-10, 0, -195), (10, 0, -195), (10, 0, -194), (-10, 0, -194)],
             [(-10, 0, 0), (10, 0, 0), (10, 0, 1), (-10, 0, 1)]]
    timelines = scene.encode([{"name": "timelines_default", "type": "Zone", "gates": gates[::-1]}])
    cams = scene.encode([{"name": "cam_1", "type": "SMesh", "mesh": win(f"{t}/meshes/road.mesh"), "position": (500, 0, 0)}])
    return {
        f"{t}/test_ring.scene": main,
        f"{t}/containers/layout_gp.scene": gp,
        f"{t}/containers/layout_short.scene": short,
        f"{t}/containers/barriers_layout_short.scene": barriers_short,
        f"{t}/containers/spawnpoints_grid.scene": grid,
        f"{t}/containers/spawnpoints_pitlane.scene": pits,
        f"{t}/containers/timelines_default.scene": timelines,
        f"{t}/containers/camera_sequence_race.scene": cams,
    }


def content_files() -> dict[str, bytes]:
    files = {
        f"{CAR}/meshes/test_gt_exterior.mesh": car_mesh(),
        f"{CAR}/meshes/test_gt_interior.mesh": car_mesh(),
        f"{CAR}/meshes/test_gt_rim_lf.mesh": centred("EXT_RIM", (0.12, 0.25, 0.25)),
        f"{CAR}/meshes/test_gt_rim_rf.mesh": centred("EXT_RIM", (0.12, 0.25, 0.25)),
        f"{CAR}/meshes/test_gt_rim_blur_lf.mesh": centred("EXT_RIM_BLUR", (0.12, 0.25, 0.25)),
        f"{CAR}/meshes/test_gt_rim_blur_rf.mesh": centred("EXT_RIM_BLUR", (0.12, 0.25, 0.25)),
        f"{CAR}/skins/rim_test_9jx18.rimmesh": rimmesh(),
        f"{CAR}/data/cardata.car": cardata("Testa GT 2024", 1300.0),
        # A car that takes its rims from the first one's folder, by a compatible-rim file its actor names.
        f"{CAR}/skins/rim_test.compatiblerim": f_str(1, win(f"{CAR}/skins/rim_test_9jx18.rimmesh")),
        f"{CAR}r/meshes/test_gtr_exterior.mesh": car_mesh(),
        f"{CAR}r/ks_testa_gtr.actor": f_str(2, win(f"{CAR}/skins/rim_test.compatiblerim")) + f_str(3, "xy"),
        f"{CAR}r/data/cardata.car": cardata("Testa GTR", 1250.0),
        f"{TYRE}.tyremesh": b"\x08\x01",
        f"{TYRE}.mesh": centred("TYRE_RUBBER", (0.13, 0.33, 0.33)),
        "content/cars/common_phsx/data/x.car": cardata("not a car", 1.0),
        "uiresources/localization/en.cars.release.loc": "brand_testa=Testa\nbrand_test=Wrong\nks_testa_gt_RIM=Wheel Colour\n".encode(),
        f"{TRACK}/meshes/road.mesh": track_mesh("TRACK_ASPHALT", (-6, 6, -200, 200)),
        f"{TRACK}/meshes/grass.mesh": track_mesh("GRASS_01", (-40, -6, -200, 200), (6, 40, -200, 200)),
        f"{TRACK}/meshes/kerbs.mesh": track_mesh("KERB_RED", (-0.5, 0.5, -20, 20)),
        f"{TRACK}/meshes/stand.mesh": track_mesh("BUILDING_FACADE", (50, 60, 0, 30)),
        f"{TRACK}/meshes/shadow_road.mesh": track_mesh("TRACK_ASPHALT", (-6, 6, -200, 200)),
        f"{TRACK}/meshes/tree_birch.mesh": track_mesh("LEAVES", (-2, 2, -2, 2)),
        f"{TRACK}/meshes/chicane.mesh": track_mesh("KERB_CHICANE", (-3, 3, 0, 5)),
    }
    files.update(track_scenes())
    return files


def make_install(tmp, *, mods: bool = True):
    install = tmp / "Assetto Corsa EVO"
    install.mkdir(parents=True, exist_ok=True)
    kspkg.write_package(install / "content.kspkg", content_files(), KEY,
                        folders=("content", "content/cars", "content/tracks"))
    if mods:
        user = tmp / "user" / "ACE"
        (user / "mods").mkdir(parents=True, exist_ok=True)
        kspkg.write_package(user / "mods" / "mod_oval.kspkg", {
            "content/tracks/mod_oval/models/road.mesh": track_mesh("ROAD_TARMAC", (-8, 8, -100, 100)),
            "content/tracks/mod_oval/ui/track.json": b'{"name": "Mod Oval", "length": "0.4 km"}',
        }, bytes.fromhex("fedcba9876543210"), entries=0x20000)  # an early build's table size
    return install
