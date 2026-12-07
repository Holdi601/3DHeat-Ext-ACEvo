"""The readers and commands on a made-up install (no game files)."""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest

from heat3d_ext_acevo import cars, cli, kspkg, mesh, protobuf, scene, track
from heat3d_ext_acevo.content import Game
from tests.fixtures import KEY, car_mesh, content_files, make_install


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("HEAT3D_ACEVO_USER", str(tmp_path / "user" / "ACE"))
    monkeypatch.setenv("HEAT3D_NO_UPDATE", "1")
    monkeypatch.delenv("HEAT3D_LEVELS", raising=False)


def test_package_key_comes_from_the_table_and_files_read_back(tmp_path):
    install = make_install(tmp_path, mods=False)
    pkg = kspkg.Package(install / "content.kspkg")
    assert pkg.key == KEY
    files = content_files()
    assert set(pkg.files) == {p.lower() for p in files}
    for p, body in files.items():
        assert pkg.read(p) == body
    folders = [e for e in pkg.entries if e.is_folder]
    assert {e.path for e in folders} == {"content", "content/cars", "content/tracks"}
    e = pkg.entry("content\\cars\\ks_testa_gt\\data\\cardata.car")
    assert e is not None and e.hash == kspkg.fnv1_64("content/cars/ks_testa_gt/data/cardata.car") and e.xored


def test_table_is_xored_on_disk(tmp_path):
    install = make_install(tmp_path, mods=False)
    raw = (install / "content.kspkg").read_bytes()
    table = raw[-kspkg.TABLE:]
    assert b"content" not in table[:0x1000]  # the paths are not plain on disk
    assert table[-8:] == KEY


def test_not_a_package(tmp_path):
    f = tmp_path / "x.kspkg"
    f.write_bytes(b"\0" * 64)
    with pytest.raises(kspkg.Unreadable):
        kspkg.Package(f)
    assert not kspkg.is_package(f)


def test_xor_phase():
    data = bytes(range(20))
    once = kspkg.xor(data, KEY)
    assert kspkg.xor(once, KEY) == data
    assert kspkg.xor(data[3:], KEY, 3) == once[3:]


def test_protobuf_wire():
    msg = protobuf.f_varint(1, 300) + protobuf.f_str(2, "hi") + protobuf.f_float(3, 1.5) + protobuf.f_bytes(4, protobuf.f_varint(1, 7))
    m = protobuf.Message.parse(msg)
    assert m.int(1) == 300 and m.str(2) == "hi" and m.float(3) == 1.5 and m.msg(4).int(1) == 7
    with pytest.raises(protobuf.Malformed):
        protobuf.fields(b"\x0a\x05ab")


def test_mesh_reads_levels_ranges_and_bones():
    m = mesh.read(car_mesh())
    assert len(m.lods) == 2 and m.version == 1
    lod = m.lods[0]
    assert lod.positions.shape == (40, 3) and lod.indices.shape == (60, 3)
    assert [r.material for r in lod.ranges] == ["EXT_CARPAINT", "EXT_BRAKE_DISC_METAL"]
    assert [b.name for b in lod.bones][:2] == ["CAR_BODY", "HUB_LF"] and lod.bones[1].parent == "CAR_BODY"
    assert lod.bone_of is not None and set(np.unique(lod.bone_of)) == {0, 3, 6, 9, 12}
    world = cars.bone_world(lod.bones)
    assert world["WHEEL_LF"][3, :3] == pytest.approx((0.8, 0.33, 1.4), abs=1e-6)  # the hub's place, then the wheel's
    assert m.lods[1].distance == 50.0
    assert m.lo == pytest.approx((-0.9, 0.15, -2.2), abs=1e-6)
    with pytest.raises(mesh.Unreadable):
        mesh.read(b"\x07\x07\x07")


def test_scene_transforms_and_payloads():
    files = {
        "a.scene": scene.encode([
            {"name": "box", "type": "SMesh", "mesh": "m.mesh", "position": (1, 2, 3), "scale": (2, 2, 2)},
            {"name": "inner", "type": "Container", "contains": "b.scene", "position": (10, 0, 0), "rotation": (0, 90, 0)},
            {"name": "again", "type": "Container", "contains": "b.scene", "position": (20, 0, 0)},
            {"name": "loop", "type": "Container", "contains": "a.scene"},
        ]),
        "b.scene": scene.encode([{"name": "line", "type": "Spline", "spline": [(0, 0, 0), (5, 0, 0)]}]),
    }
    w = scene.walk(lambda p: files[p], "a.scene")
    assert [n.name for n in w.nodes] == ["box", "inner", "line", "again", "line", "loop"]  # placed twice, not into itself
    box = w.nodes[0]
    assert box.mesh == "m.mesh" and scene.apply(box.world, np.array([[1.0, 0, 0]]))[0] == pytest.approx((3, 2, 3))
    turned, plain = w.nodes[2].spline(), w.nodes[4].spline()
    assert turned[1] == pytest.approx((10, 0, -5), abs=1e-6)  # +x turned 90 degrees about y points to -z
    assert plain[1] == pytest.approx((25, 0, 0))
    assert w.nodes[2].chain == ("a.scene", "b.scene")
    # The order the game turns by: x, then y, then z.
    r = scene.rotation(np.array([90.0, 90.0, 0.0]))
    assert np.array([0.0, 1.0, 0.0]) @ r == pytest.approx((1, 0, 0), abs=1e-9)
    assert scene.walk(lambda p: files[p], "missing.scene").missing == ["missing.scene"]


def test_game_lists_cars_and_tracks_with_mods(tmp_path):
    install = make_install(tmp_path)
    g = Game(install)
    assert list(g.cars) == ["ks_testa_gt", "ks_testa_gtr"]  # common_assets and common_phsx are no cars
    assert list(g.tracks) == ["mod_oval", "test_ring"]
    assert g.origin("content/tracks/mod_oval/models/road.mesh") == "mod:mod_oval"
    assert g.origin("content/tracks/test_ring/meshes/road.mesh") == "game"


def test_cars_file_has_the_car_at_true_size(tmp_path):
    install = make_install(tmp_path)
    out = tmp_path / "cars.h3dcars"
    assert cli.main(["cars", "--install", str(install), "-o", str(out)]) == 0
    header, blobs = cars.read_pack(out)
    assert header["format"] == "heat3d-cars" and header["version"] == 3 and header["game"] == "assetto-corsa-evo"
    c, other = header["cars"]
    # The second car's rims come from the first car's folder: its wheels are as big.
    assert other["key"] == "ks_testa_gtr" and other["wheels"][0][3] == pytest.approx(0.33, abs=0.01)
    assert c["key"] == "ks_testa_gt" and c["make"] == "Testa" and c["model"] == "GT 2024" and c["year"] == 2024
    assert c["length"] == pytest.approx(4.4, abs=0.01) and c["height"] == pytest.approx(1.2, abs=0.01)
    assert len(c["lods"]) == 2
    parts = c["lods"][0]["parts"]
    assert [p["role"] for p in parts].count("wheel") == 4 and [p["role"] for p in parts].count("body") == 1
    # Each wheel: its disc from the exterior, the rim and the tyre placed at the wheel bone.
    assert all(sum(pc["faces"] for pc in p["pieces"]) == 36 for p in parts if p["role"] == "wheel")
    assert sum(pc["faces"] for pc in parts[0]["pieces"]) == 12  # the body alone: no interior, no blurred rims
    # The car's own axes: front wheels ahead (z > 0), FL on the left (x < 0), wheels on the road.
    fl, fr, rl, rr = c["wheels"]
    assert fl[2] > 1 and rl[2] < -1 and fl[0] < 0 < fr[0]
    assert fl[1] == pytest.approx(0.33, abs=0.01) and fl[3] == pytest.approx(0.33, abs=0.01)
    assert {m["kind"] for m in c["materials"]} == {"paint", "chrome", "rim", "tyre"}
    raw = blobs[0]
    p = parts[0]["pieces"][0]
    verts = np.frombuffer(raw, dtype="<i2", count=p["vertices"] * 3, offset=p["vertexAt"]).reshape(-1, 3) / 1000
    assert verts[:, 1].min() == pytest.approx(0.15, abs=0.01)


def test_tracks_and_their_layouts(tmp_path, capsys):
    install = make_install(tmp_path)
    assert cli.main(["tracks", "--install", str(install), "--json"]) == 0
    rows = {r["id"]: r for r in json.loads(capsys.readouterr().out)}
    assert set(rows) == {"mod_oval", "test_ring@layout_gp", "test_ring@layout_short"}
    assert rows["test_ring@layout_gp"]["length"] == pytest.approx(880, abs=0.5)  # its centre line, closed
    assert rows["test_ring@layout_short"]["length"] == pytest.approx(440, abs=0.5)
    assert rows["mod_oval"]["length"] == 400 and rows["mod_oval"]["name"] == "Mod Oval"
    assert rows["test_ring@layout_gp"]["name"] == "Test Ring GP" and rows["test_ring@layout_short"]["name"] == "Test Ring Short"
    assert rows["test_ring@layout_short"]["models"] == rows["test_ring@layout_gp"]["models"] + 1  # its chicane


def test_course_places_the_models_and_carries_the_lines(tmp_path):
    install = make_install(tmp_path)
    out = tmp_path / "courses"
    assert cli.main(["course", "test_ring@layout_gp", "--install", str(install), "-o", str(out), "--no-scenery"]) == 0
    info = json.loads((out / "test_ring__layout_gp.course.json").read_text())
    assert info["name"] == "Test Ring GP" and info["trackName"] == "Test Ring" and info["length"] == pytest.approx(880, abs=0.5)
    assert info["latitude"] == 44.25 and info["longitude"] == 11.5
    ground = {k: v for k, v in info["parts"].items() if k.startswith(("ground:", "structure:", "scenery:"))}
    assert ground == {"ground:kerbs": 2, "ground:road": 2, "ground:terrain": 4}  # no shadow copy, no camera scenes
    assert {"line:racing", "line:pit", "marker:start-finish", "marker:sector 1"} <= set(info["parts"])
    assert info["racingLine"]["x"][0] == 1 and info["centreLine"]["x"][0] == 0 and info["limitsLeft"]["x"][0] == 6
    assert set(info["pitLane"]["x"]) == {-15}  # the track's shared pit lane
    # The grid sits in a container turned 90 degrees: its slots run down the straight, pole first.
    assert info["grid"] == [[0, 0.5, -150], [0, 0.5, -158], [0, 0.5, -166]]
    assert [p[0] for p in info["pits"]] == [-15, -15, -15]
    # The finish is the gate nearest the centre line's start; the car's left is +x here.
    t0, t1 = info["timing"]
    assert t0["index"] == 0 and t0["left"] == [10, 0, -194.5] and t0["right"] == [-10, 0, -194.5]
    assert t1["index"] == 1 and t1["left"][2] == 0.5
    glb = (out / "test_ring__layout_gp.glb").read_bytes()
    n = struct.unpack_from("<I", glb, 12)[0]
    doc = json.loads(glb[20:20 + n])
    assert {"ground:kerbs", "ground:road", "ground:terrain"} <= {nd["name"] for nd in doc["nodes"]}
    assert doc["extras"]["game"] == "assetto-corsa-evo"
    # The kerb model is placed 6.5 m left of its own origin.
    g = Game(install)
    course = track.build(g, track.find_layout(g, "test_ring", "layout_gp"), scenery=False, log=lambda *a: None)
    kerbs = next(p for p in course.parts if p.name == "ground:kerbs")
    assert kerbs.positions[:, 0].min() == pytest.approx(-7) and kerbs.positions[:, 0].max() == pytest.approx(-6)
    assert cli.main(["course", "test_ring@layout_gp", "--install", str(install), "-o", str(out), "--no-trees"]) == 0
    info = json.loads((out / "test_ring__layout_gp.course.json").read_text())
    assert info["parts"]["structure:objects"] == 2 and "structure:trees" not in info["parts"]  # the stand
    assert cli.main(["course", "test_ring@layout_gp", "--install", str(install), "-o", str(out)]) == 0
    info = json.loads((out / "test_ring__layout_gp.course.json").read_text())
    assert info["parts"]["structure:trees"] == 4  # two birches of two triangles
    assert info["version"] == track.FORMAT_VERSION


def test_course_from_a_session_file(tmp_path, capsys):
    install = make_install(tmp_path)
    out = tmp_path / "c"
    # The telemetry names the track and its layout in one text.
    for text in ("test_ring short", "Test Ring Short"):
        lap = tmp_path / "s.json"
        lap.write_text(json.dumps({"format": "heat3d-session", "game": "assetto-corsa-evo", "track": text}))
        assert cli.main(["course", str(lap), "--install", str(install), "-o", str(out)]) == 0
        info = json.loads((out / "test_ring__layout_short.course.json").read_text())
        assert info["parts"]["ground:kerbs"] == 4  # the layout's own chicane too
        assert "grid" not in info and "timing" not in info  # the shared grid and gates lie on the other layout
    assert cli.main(["course", "nowhere", "--install", str(install), "-o", str(out)]) == 2
    assert cli.main(["course", "mod_oval", "--install", str(install), "-o", str(out)]) == 0
    info = json.loads((out / "mod_oval.course.json").read_text())
    assert info["origin"] == "mod:mod_oval" and info["parts"] == {"ground:road": 2}


def test_catalogue(tmp_path, capsys):
    install = make_install(tmp_path)
    out = tmp_path / "cat.json"
    assert cli.main(["catalogue", "--install", str(install), "-o", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    car, other = doc["cars"]
    assert other["name"] == "Testa GTR" and other["weightKg"] == 1250
    assert car["name"] == "Testa GT 2024" and car["brand"] == "Testa" and car["weightKg"] == 1300 and car["year"] == 2024
    assert {t["id"] for t in doc["tracks"]} == {"mod_oval", "test_ring"}
    mod = next(t for t in doc["tracks"] if t["id"] == "mod_oval")
    assert mod["origin"] == "mod:mod_oval"
    ring = next(t for t in doc["tracks"] if t["id"] == "test_ring")
    assert [l["name"] for l in ring["layouts"]] == ["Test Ring GP", "Test Ring Short"]


def test_files_games_and_convert(tmp_path, capsys):
    install = make_install(tmp_path)
    assert cli.main(["files", "data/cardata", "--install", str(install), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["path"] for r in rows] == ["content/cars/ks_testa_gt/data/cardata.car", "content/cars/ks_testa_gtr/data/cardata.car"]
    assert cli.main(["games", "--install", str(install), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["cars"] == 2 and doc["tracks"] == 2 and len(doc["mods"]) == 1
    assert cli.main(["convert", "x.replay"]) == 2
    assert cli.main(["tracks", "--install", str(tmp_path / "nothing")]) == 2
