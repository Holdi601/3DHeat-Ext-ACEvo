"""The readers and commands on a made-up install (no game files)."""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest

from heat3d_ext_acevo import cars, cli, kspkg, mesh, protobuf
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
    e = pkg.entry("content\\cars\\ks_test_gt\\ui\\car.json")
    assert e is not None and e.hash == kspkg.fnv1_64("content/cars/ks_test_gt/ui/car.json") and e.xored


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
    assert [r.material for r in lod.ranges] == ["EXT_CARPAINT", "EXT_TYRE"]
    assert [b.name for b in lod.bones][:2] == ["ROOT", "WHEEL_LF"] and lod.bones[1].parent == "ROOT"
    assert lod.bone_of is not None and set(np.unique(lod.bone_of)) == {0, 1, 2, 3, 4}
    assert m.lods[1].distance == 50.0
    assert m.lo == pytest.approx((-0.92, 0.0, -2.2), abs=1e-6)
    with pytest.raises(mesh.Unreadable):
        mesh.read(b"\x07\x07\x07")


def test_game_lists_cars_and_tracks_with_mods(tmp_path):
    install = make_install(tmp_path)
    g = Game(install)
    assert list(g.cars) == ["ks_test_gt"]
    assert list(g.tracks) == ["mod_oval", "test_ring"]
    assert g.origin("content/tracks/mod_oval/models/road.mesh") == "mod:mod_oval"
    assert g.origin("content/tracks/test_ring/models/road.mesh") == "game"


def test_cars_file_has_the_car_at_true_size(tmp_path):
    install = make_install(tmp_path)
    out = tmp_path / "cars.h3dcars"
    assert cli.main(["cars", "--install", str(install), "-o", str(out)]) == 0
    header, blobs = cars.read_pack(out)
    assert header["format"] == "heat3d-cars" and header["version"] == 2 and header["game"] == "assetto-corsa-evo"
    (c,) = header["cars"]
    assert c["key"] == "ks_test_gt" and c["make"] == "Testa" and c["year"] == 2024
    assert c["length"] == pytest.approx(4.4, abs=0.01) and c["height"] == pytest.approx(1.2, abs=0.01)
    assert len(c["lods"]) == 2
    roles = [p["role"] for p in c["lods"][0]["parts"]]
    assert roles.count("wheel") == 4 and roles.count("body") == 1
    # The car's own axes: front wheels ahead (z > 0), FL on the left (x < 0), wheels on the road.
    fl, fr, rl, rr = c["wheels"]
    assert fl[2] > 1 and rl[2] < -1 and fl[0] < 0 < fr[0]
    assert fl[1] == pytest.approx(0.33, abs=0.01) and fl[3] == pytest.approx(0.33, abs=0.01)
    assert {m["kind"] for m in c["materials"]} == {"paint", "tyre"}
    raw = blobs[0]
    p = c["lods"][0]["parts"][0]["pieces"][0]
    verts = np.frombuffer(raw, dtype="<i2", count=p["vertices"] * 3, offset=p["vertexAt"]).reshape(-1, 3) / 1000
    assert verts[:, 1].min() == pytest.approx(0.15, abs=0.01)


def test_tracks_layouts_and_course(tmp_path, capsys):
    install = make_install(tmp_path)
    assert cli.main(["tracks", "--install", str(install), "--json"]) == 0
    rows = {r["id"]: r for r in json.loads(capsys.readouterr().out)}
    assert set(rows) == {"mod_oval", "test_ring@layout_gp", "test_ring@layout_short"}
    assert rows["test_ring@layout_gp"]["length"] == 4200 and rows["test_ring@layout_short"]["length"] == 2100
    assert rows["test_ring@layout_short"]["models"] == rows["test_ring@layout_gp"]["models"] + 1
    out = tmp_path / "courses"
    assert cli.main(["course", "test_ring@layout_gp", "--install", str(install), "-o", str(out)]) == 0
    info = json.loads((out / "test_ring__layout_gp.course.json").read_text())
    assert info["name"] == "Test Ring GP" and info["length"] == 4200
    assert info["parts"] == {"ground:kerbs": 2, "ground:road": 2, "ground:terrain": 4}  # the shadow copy left out
    glb = (out / "test_ring__layout_gp.glb").read_bytes()
    n = struct.unpack_from("<I", glb, 12)[0]
    doc = json.loads(glb[20:20 + n])
    assert {nd["name"] for nd in doc["nodes"]} == {"ground:kerbs", "ground:road", "ground:terrain"}
    assert doc["extras"]["game"] == "assetto-corsa-evo"
    assert cli.main(["course", "test_ring@layout_gp", "--install", str(install), "-o", str(out), "--scenery"]) == 0
    info = json.loads((out / "test_ring__layout_gp.course.json").read_text())
    assert info["parts"]["scenery:objects"] == 2  # the stand


def test_course_from_a_session_file(tmp_path):
    install = make_install(tmp_path)
    lap = tmp_path / "s.json"
    lap.write_text(json.dumps({"format": "heat3d-session", "game": "assetto-corsa-evo", "track": "test_ring", "layout": "layout_short"}))
    out = tmp_path / "c"
    assert cli.main(["course", str(lap), "--install", str(install), "-o", str(out)]) == 0
    info = json.loads((out / "test_ring__layout_short.course.json").read_text())
    assert info["parts"]["ground:kerbs"] == 4  # the layout's own chicane too
    assert cli.main(["course", "nowhere", "--install", str(install), "-o", str(out)]) == 2


def test_catalogue(tmp_path, capsys):
    install = make_install(tmp_path)
    out = tmp_path / "cat.json"
    assert cli.main(["catalogue", "--install", str(install), "-o", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    (car,) = doc["cars"]
    assert car["name"] == "Testa GT 2024" and car["class"] == "GT3" and car["powerBhp"] == 550 and car["weightKg"] == 1300
    assert {t["id"] for t in doc["tracks"]} == {"mod_oval", "test_ring"}
    mod = next(t for t in doc["tracks"] if t["id"] == "mod_oval")
    assert mod["origin"] == "mod:mod_oval"


def test_files_games_and_convert(tmp_path, capsys):
    install = make_install(tmp_path)
    assert cli.main(["files", "ui/car.json", "--install", str(install), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["path"] for r in rows] == ["content/cars/ks_test_gt/ui/car.json"]
    assert cli.main(["games", "--install", str(install), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["cars"] == 1 and doc["tracks"] == 2 and len(doc["mods"]) == 1
    assert cli.main(["convert", "x.replay"]) == 2
    assert cli.main(["tracks", "--install", str(tmp_path / "nothing")]) == 2
