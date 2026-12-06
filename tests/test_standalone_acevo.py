"""The standalone app on a made-up install: track layouts are its maps, the car file and catalogue its content."""

from __future__ import annotations

import json

import pytest

from heat3d_ext_acevo import standalone_spec
from heat3d_ext_acevo.app import entry, update
from tests.fixtures import make_install, track_mesh
from heat3d_ext_acevo import kspkg


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "appdata"))
    monkeypatch.setenv("HEAT3D_LEVELS", str(tmp_path / "levels"))
    monkeypatch.setenv("HEAT3D_NO_UPDATE", "1")
    monkeypatch.setenv("HEAT3D_ACEVO_USER", str(tmp_path / "user" / "ACE"))
    standalone_spec._GAMES.clear()
    update.AUTO_THIS_RUN = False


def test_new_layouts_found_extracted_and_then_current(tmp_path, monkeypatch, capsys):
    install = make_install(tmp_path)
    monkeypatch.setenv("HEAT3D_ACEVO", str(install))
    spec = standalone_spec.SPEC
    assert spec.has_maps() and spec.has_content()
    assert entry.main(spec, ["status", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    maps = {m["id"]: m["state"] for m in doc["games"][0]["maps"]}
    assert maps == {"mod_oval": "new", "test_ring@layout_gp": "new", "test_ring@layout_short": "new"}
    assert entry.main(spec, ["extract", "--new", "--progress-json"]) == 0
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]
    assert lines[-1] == {"event": "done", "ok": 3, "failed": 0}
    assert (tmp_path / "levels" / "assetto-corsa-evo" / "courses" / "test_ring__layout_gp.glb").is_file()
    assert entry.main(spec, ["extract", "content:cars", "content:catalog", "--progress-json"]) == 0
    capsys.readouterr()
    assert (tmp_path / "levels" / "assetto-corsa-evo" / "assetto-corsa-evo.h3dcars").is_file()
    assert (tmp_path / "levels" / "assetto-corsa-evo" / "catalogue.json").is_file()
    standalone_spec._GAMES.clear()
    assert entry.main(spec, ["status", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert {m["state"] for m in doc["games"][0]["maps"]} == {"current"}
    # A mod track installed later is new.
    kspkg.write_package(tmp_path / "user" / "ACE" / "mods" / "zz_new.kspkg",
                        {"content/tracks/new_mod/models/road.mesh": track_mesh("ROAD", (-5, 5, -50, 50))}, b"\x11" * 8)
    standalone_spec._GAMES.clear()
    assert entry.main(spec, ["status", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    states = {m["id"]: m["state"] for m in doc["games"][0]["maps"]}
    assert states["new_mod"] == "new" and states["mod_oval"] == "current"


def test_tasks_take_the_install(tmp_path, monkeypatch):
    install = make_install(tmp_path)
    monkeypatch.setattr(standalone_spec, "game_folders", lambda s, given=None: {"acevo": install})
    tasks = {t.id: t for t in standalone_spec.SPEC.tasks}
    argv = tasks["cars"].argv({}, tmp_path / "levels")
    assert argv[:2] == ["heat3d-acevo-maps", "cars"] and argv[-2:] == ["--install", str(install)]
    for t in standalone_spec.SPEC.tasks:
        assert t.argv({i.key: "x" for i in t.inputs}, tmp_path)[0] in standalone_spec.SPEC.tools
