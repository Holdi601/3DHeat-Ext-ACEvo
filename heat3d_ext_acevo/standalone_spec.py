"""
The standalone app's description of this tool (app/spec.py): the Assetto Corsa
EVO install it reads, its track layouts as the maps the app keeps current (new,
changed and outdated ones found by the manifest, mod tracks included), and the
car file and the catalogue as content. `python -m
heat3d_ext_acevo.standalone_spec` runs the app from a checkout; the release
executables run the same.
"""

from __future__ import annotations

from pathlib import Path

from . import __version__
from .app.spec import Check, GameSpec, Input, MapSource, Spec, Task, game_folders

TOOL = "heat3d-acevo-maps"
SUBDIR = "assetto-corsa-evo"
#: Outputs made by an older version than this are `outdated` (bump when the output changes).
OUTPUT_VERSION = "0.4.0"  # 0.4.0: inherited materials, no collision meshes; 0.3.0: textures (courses and the car file); 0.2.0: material colours, scenery, trees
CONTENT = {
    "catalog": ("Catalogue (cars and tracks)", "catalogue.json"),
    "cars": ("Cars (one file for the viewer)", f"{SUBDIR}.h3dcars"),
}

_GAMES: dict[str, object] = {}


def _open(install: Path):
    """The install's packages, opened once per run."""
    from .content import Game

    key = str(install).lower()
    if key not in _GAMES:
        _GAMES[key] = Game(install)
    return _GAMES[key]


def _find(given: str | None) -> Path | None:
    from .install import find

    return find(given)


def _build(install: Path) -> str | None:
    return None


def _maps(install: Path) -> list[MapSource]:
    from .track import all_layouts

    g = _open(install)
    out = []
    for lay in all_layouts(g):
        if not lay.models():
            continue
        out.append(MapSource(lay.id, lay.title, lay.sources(g), note=" ".join(x for x in (lay.track, lay.layout) if x)))
    return out


def _extract(install: Path, source: MapSource, out: Path, log) -> list[Path]:
    from .track import find_layout, write

    track, _, layout = source.id.partition("@")
    g = _open(install)
    lay = find_layout(g, track, layout)
    if lay is None:
        raise FileNotFoundError(f"{source.id} is no longer in {install}")
    return write(g, lay, out / "courses", log=log)


def _existing(out: Path, source: MapSource) -> list[Path]:
    stem = source.id.replace("@", "__")
    return [p for p in (out / "courses" / f"{stem}.glb", out / "courses" / f"{stem}.course.json") if p.is_file()]


def _contents(install: Path) -> list[MapSource]:
    from .install import packages

    pk = [p for p in packages(install) if p.is_file()]
    out = []
    for cid, (title, _) in CONTENT.items():
        m = MapSource(cid, title, pk)
        m.kind = cid
        out.append(m)
    return out


def _extract_content(install: Path, source: MapSource, out: Path, log) -> list[Path]:
    import json

    g = _open(install)
    target = out / CONTENT[source.id][1]
    if source.id == "cars":
        from .cars import build_pack

        res = build_pack(g, target, log=log)
        if not res["cars"]:
            raise RuntimeError("no car with a readable model and four wheels")
    else:
        from .cli import catalogue_doc

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(catalogue_doc(g), indent=1, ensure_ascii=False), encoding="utf-8")
        log(f"wrote {target}")
    return [target]


def _catalog_items(install: Path) -> dict[str, list[str]]:
    g = _open(install)
    return {"car": [c.id for c in g.cars.values()], "track": [t.id for t in g.tracks.values()]}


def _extracted_items(out: Path) -> dict[str, list[str]]:
    import json

    try:
        doc = json.loads((out / CONTENT["catalog"][1]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {"car": [c["id"] for c in doc.get("cars", [])], "track": [t["id"] for t in doc.get("tracks", [])]}


def _install_args() -> list[str]:
    p = game_folders(SPEC).get("acevo")
    return ["--install", str(p)] if p else []


def _checks(found: dict, levels: Path) -> list[Check]:
    install = found.get("acevo")
    if install is None:
        return []
    from . import kspkg

    main = install / "content.kspkg"
    try:
        kspkg.Package(main)
        ok, detail = True, str(main)
    except (kspkg.Unreadable, OSError) as e:
        ok, detail = False, f"{main}: {e}"
    return [Check("package", "The game's content package", ok, detail)]


SPEC = Spec(
    id="heat3d-acevo",
    name="3DHeat Assetto Corsa EVO",
    repo="Holdi601/3DHeat-Ext-ACEvo",
    version=__version__,
    tools={TOOL: "heat3d_ext_acevo.cli:main"},
    default_tool=TOOL,
    description="Assetto Corsa EVO tracks as 3DHeat courses, every car's shape and the catalogue",
    module="heat3d_ext_acevo.standalone_spec",
    games=[GameSpec(
        key="acevo", label="Assetto Corsa EVO", find=_find, subdir=SUBDIR, build=_build,
        maps=_maps, extract=_extract, existing_outputs=_existing, output_version=OUTPUT_VERSION,
        platforms=("windows-x64", "linux-x64"),
        contents=_contents, extract_content=_extract_content,
        catalog_items=_catalog_items, extracted_items=_extracted_items,
    )],
    checks=_checks,
    tasks=[
        Task(
            "course", "Course of a lap's track",
            [Input("lap", "A recorded lap or session file (its track and layout)", "file")],
            lambda v, levels: [TOOL, "course", v["lap"], "-o", str(levels / SUBDIR / "courses"), *_install_args()],
            help="the track layout the lap was driven on",
        ),
        Task(
            "cars", "Car file",
            [],
            lambda v, levels: [TOOL, "cars", "-o", str(levels / SUBDIR / f"{SUBDIR}.h3dcars"), *_install_args()],
            help="every car in its own shape and size, for the Race tab (stays on this machine)",
        ),
        Task(
            "catalogue", "Catalogue",
            [],
            lambda v, levels: [TOOL, "catalogue", "-o", str(levels / SUBDIR / "catalogue.json"), *_install_args()],
            help="the cars' cards and the tracks' layouts",
        ),
    ],
    min_free_gb=2.0,
    notice="Not affiliated with or endorsed by the makers or publishers of Assetto Corsa EVO.",
)

if __name__ == "__main__":
    from .app.entry import main
    from .update import apply

    raise SystemExit(main(SPEC, apply_source=apply))
