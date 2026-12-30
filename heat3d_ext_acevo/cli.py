"""
heat3d-acevo-maps: Assetto Corsa EVO tracks and cars from your own install, for 3DHeat.

    heat3d-acevo-maps games [--json]                       where the game is, its packages and mods
    heat3d-acevo-maps tracks [--json]                      every track and layout, the game's and mods'
    heat3d-acevo-maps course <lap|session|track[@layout]>  a track layout as a course (.glb + .course.json)
    heat3d-acevo-maps cars [-o file.h3dcars]               every car in its own shape, for the Race tab
    heat3d-acevo-maps catalogue [--json] [-o file]         the cars' cards and the tracks' layouts
    heat3d-acevo-maps files [TEXT] [--json]                the files in the game's packages (paths, sizes)
    heat3d-acevo-maps convert <replay>                     replays: not readable yet (exit 2)

Exit status: 0 done; 1 reading or writing failed; 2 nothing found (no install,
no such track; the message says which).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__

TOOL = "heat3d-acevo-maps"
SUBDIR = "assetto-corsa-evo"


def _game(a):
    from . import kspkg
    from .content import Game
    from .install import NAME, find

    p = find(a.install)
    if p is None:
        where = f"in {a.install}" if a.install else "in any Steam library"
        print(f"{NAME} is not installed {where}; name its folder with --install", file=sys.stderr)
        return None
    try:
        return Game(p, mods=not getattr(a, "no_mods", False))
    except (kspkg.Unreadable, OSError) as e:
        print(f"{p}: {e}", file=sys.stderr)
        return None


def _levels() -> Path:
    env = os.environ.get("HEAT3D_LEVELS")
    return Path(env) / SUBDIR if env else Path(".")


def cmd_games(a) -> int:
    from .install import NAME, find, mod_packages, user_folders

    p = find(a.install)
    doc = {"game": "acevo", "name": NAME, "install": str(p) if p else None,
           "userFolders": [str(d) for d in user_folders()], "mods": [str(m) for m in mod_packages()]}
    if p:
        g = _game(a)
        if g is None:
            return 1
        doc.update(cars=len(g.cars), tracks=len(g.tracks), files=len(g.content.files), skipped=g.skipped)
    if a.json:
        print(json.dumps(doc, indent=1))
        return 0 if p else 2
    print(f"{NAME:20s} {doc['install'] or 'not installed'}")
    if p:
        print(f"  {doc['files']:,} files, {doc['cars']} cars, {doc['tracks']} tracks, {len(doc['mods'])} mod packages")
    for s in doc.get("skipped", []):
        print(f"  skipped {s}")
    return 0 if p else 2


def cmd_tracks(a) -> int:
    from .track import all_layouts

    g = _game(a)
    if g is None:
        return 2
    rows = []
    for l in all_layouts(g):
        rows.append({"id": l.id, "track": l.track, "layout": l.layout, "name": l.title, "length": l.length(),
                     "models": len(l.models()), "origin": g.origin(l.models()[0]) if l.models() else "game"})
    if a.json:
        print(json.dumps(rows, indent=1))
    else:
        for r in rows:
            length = f"{r['length'] / 1000:.2f} km" if r["length"] else ""
            print(f"{r['id']:48s} {r['origin']:10s} {length:>9s} {r['models']:5d} models  {r['name']}")
        print(f"{len(rows)} layouts of {len({r['track'] for r in rows})} tracks")
    return 0 if rows else 2


def _lap_names(path: Path) -> tuple[str | None, str | None]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc.get("track"), doc.get("layout")


def cmd_course(a) -> int:
    from . import mesh
    from .track import find_layout, write

    g = _game(a)
    if g is None:
        return 2
    target = a.target
    if target.lower().endswith(".json") and Path(target).is_file():
        track, layout = _lap_names(Path(target))
        if not track:
            print(f"{target} names no track", file=sys.stderr)
            return 2
    else:
        track, _, layout = target.partition("@")
    lay = find_layout(g, track, layout, warn=lambda t: print(t, file=sys.stderr))
    if lay is None:
        print(f"no track {target} in the game's packages; `{TOOL} tracks` lists them", file=sys.stderr)
        return 2
    out = Path(a.out) if a.out else _levels() / "courses"
    if out.suffix.lower() == ".glb":
        out = out.parent
    try:
        write(g, lay, out, scenery=not a.no_scenery, trees=not a.no_trees, budget=a.detail_budget, colours=not a.no_colours,
              textured=not a.no_textures, maps_px=0 if a.no_maps else 256, lod_steps=not a.no_lod_steps)
    except mesh.Unreadable as e:
        print(f"{lay.id}: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_cars(a) -> int:
    from .cars import build_pack

    g = _game(a)
    if g is None:
        return 2
    out = Path(a.out or (_levels() / f"{SUBDIR}.h3dcars"))
    res = build_pack(g, out, only=a.only, textured=not a.no_textures)
    if not res["cars"]:
        print("no car with a readable model and four wheels", file=sys.stderr)
        return 2
    return 0


def catalogue_doc(g) -> dict:
    from .cars import all_cars
    from .track import all_layouts

    doc = {"format": "heat3d-acevo-catalogue", "version": 1, "extractor": __version__, "cars": [], "tracks": []}
    for c in all_cars(g):
        first = c.item.files[0]
        doc["cars"].append(c.card(g.origin(first)))
    by_track: dict[str, dict] = {}
    for l in all_layouts(g):
        t = by_track.setdefault(l.track, {"id": l.track, "origin": g.origin(l.item.files[0]), "layouts": []})
        t["layouts"].append({k: v for k, v in {"layout": l.layout, "name": l.title, "length": l.length()}.items() if v not in (None, "")})
    doc["tracks"] = list(by_track.values())
    return doc


def cmd_catalogue(a) -> int:
    g = _game(a)
    if g is None:
        return 2
    doc = catalogue_doc(g)
    text = json.dumps(doc, indent=1, ensure_ascii=False)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"wrote {a.out}: {len(doc['cars'])} cars, {len(doc['tracks'])} tracks")
    elif a.json:
        print(text)
    else:
        for c in doc["cars"]:
            print(f"{c['id']:36s} {str(c.get('class', '')):10s} {c['name']}")
        print(f"{len(doc['cars'])} cars, {len(doc['tracks'])} tracks")
    return 0


def cmd_files(a) -> int:
    g = _game(a)
    if g is None:
        return 2
    text = (a.text or "").replace("\\", "/").lower()
    rows = [(p, g.content.size(p), g.origin(p)) for p in g.content.paths() if text in p.lower()]
    if a.json:
        print(json.dumps([{"path": p, "bytes": n, "origin": o} for p, n, o in rows], indent=1))
    else:
        for p, n, o in rows[: a.limit or None]:
            print(f"{n:>12,}  {o:10s} {p}")
        print(f"{len(rows):,} files")
    return 0 if rows else 2


def cmd_convert(a) -> int:
    print("Assetto Corsa EVO replays cannot be read yet: their format is not known to this tool. "
          "Record your laps with 3DHeat GameCapture (`telemetry --game acevo`) instead.", file=sys.stderr)
    return 2


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=TOOL, description="Assetto Corsa EVO tracks and cars from your own install, for 3DHeat.")
    p.add_argument("--version", action="version", version=f"{TOOL} {__version__}")
    sub = p.add_subparsers(dest="verb", required=True)

    def common(q):
        q.add_argument("--install", default=None, help="the game's folder, when it is in no Steam library")
        q.add_argument("--no-mods", action="store_true", help="the game's own package only, no mod packages")

    q = sub.add_parser("games", help="where the game is, its packages and mods")
    common(q)
    q.add_argument("--json", action="store_true")
    q.set_defaults(run=cmd_games)

    q = sub.add_parser("tracks", help="every track and layout")
    common(q)
    q.add_argument("--json", action="store_true")
    q.set_defaults(run=cmd_tracks)

    q = sub.add_parser("course", help="a track layout as a 3DHeat course")
    q.add_argument("target", help="a lap or session file (its track and layout), or a track id, with @layout for one layout")
    q.add_argument("-o", "--out", default=None, help=f"the folder to write into (default: $HEAT3D_LEVELS/{SUBDIR}/courses, else here)")
    common(q)
    q.add_argument("--no-lod-steps", action="store_true", help="keep the course as one mesh (default: its structures in cells with simplified shapes for the distance, so 3DHeat's Level detail has steps; Full stays the course as written)")
    q.add_argument("--no-scenery", action="store_true", help="only the road, kerbs, grass, sand and barriers, no buildings or stands")
    q.add_argument("--no-trees", action="store_true", help="no trees and bushes")
    q.add_argument("--no-colours", action="store_true", help="one plain colour per kind of surface, not each material's own")
    q.add_argument("--no-textures", action="store_true", help="each surface in its material's colour only, no images")
    q.add_argument("--no-maps", action="store_true", help="base-colour images only, no normal or roughness/metal maps")
    q.add_argument("--scenery", action="store_true", help=argparse.SUPPRESS)  # the default since 0.2.0
    q.add_argument("--trees", action="store_true", help=argparse.SUPPRESS)  # the default since 0.2.0
    q.add_argument("--detail-budget", type=int, default=4_000_000, help="a ceiling on the scenery's triangles (default 4,000,000)")
    q.set_defaults(run=cmd_course)

    q = sub.add_parser("cars", help="every car in its own shape and size, as a car file for the Race tab")
    q.add_argument("-o", "--out", default=None, help=f"the .h3dcars file (default: $HEAT3D_LEVELS/{SUBDIR}/{SUBDIR}.h3dcars)")
    q.add_argument("--only", nargs="*", default=None, help="only these car ids")
    q.add_argument("--no-textures", action="store_true", help="each part in its colour only (a version 2 car file)")
    common(q)
    q.set_defaults(run=cmd_cars)

    q = sub.add_parser("catalogue", help="the cars' cards and the tracks' layouts")
    q.add_argument("--json", action="store_true")
    q.add_argument("-o", "--out", default=None, help="write the catalogue to this JSON file")
    common(q)
    q.set_defaults(run=cmd_catalogue)

    q = sub.add_parser("files", help="the files in the game's packages")
    q.add_argument("text", nargs="?", default=None, help="only paths containing this")
    q.add_argument("--json", action="store_true")
    q.add_argument("--limit", type=int, default=0)
    common(q)
    q.set_defaults(run=cmd_files)

    q = sub.add_parser("convert", help="replays (not readable yet)")
    q.add_argument("replay", nargs="?")
    q.add_argument("-o", "--out", default=None)
    q.set_defaults(run=cmd_convert)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in ("-h", "--help", "--version") and not argv[0].startswith("-"):
        try:
            from .update import startup

            startup("heat3d_ext_acevo")
        except Exception:
            pass
    a = parser().parse_args(argv)
    try:
        return a.run(a)
    except KeyboardInterrupt:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
