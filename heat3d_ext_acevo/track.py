"""
Assetto Corsa EVO tracks, from the user's own install, as 3DHeat courses.

A track is a folder of the content tree, `content/tracks/<track id>/`, with
its main scene `<track id>.scene` (see scene.py): the nodes that place the
track's models (`.mesh`) in the world, and containers that place further
scenes. Each layout is such a container, a scene holding the layout's splines:
its centre line, track limits, ideal line and pit lane. Grids, pit boxes and
timing gates sit in scenes of their own, named after the layout they serve
(`spawnpoints_grid_layout_gp`, `timelines_layout_gp`) or shared by all.

The course is the track's models sorted by what they are (road, kerbs, grass,
sand, barriers, the rest as scenery) in the game's own world coordinates
(metres, Y up): the frame the shared-memory telemetry uses, so a lap drawn
over it needs no transform. Models in a scene named after another layout (its
barriers, its marshals) are left out of this layout's course.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import __version__, glb, materials, mesh, scene, textures
from .content import Game, Item, pick

GAME = "assetto-corsa-evo"
#: The parts that are scenery: what the triangle budget is spent on (the ground and barriers never are).
SCENERY = ("structure:objects", "structure:trees")
#: At most this many triangles of trees (instanced copies, thinned evenly beyond it).
TREE_BUDGET = 1_000_000
#: The course file's version: 2 draws each surface in its material's colour, scenery and trees included;
#: 3 with its textures (base colour, cut-outs, glass, normal and roughness/metal maps).
FORMAT_VERSION = 3
CATEGORY = [
    (re.compile(r"kerb|curb|rumble|sausage", re.I), "ground:kerbs"),
    (re.compile(r"wall|barrier|guard|fence|tyre|tire|armco|rail|catch|tecpro|concrete_block|jersey|wll", re.I), "structure:barriers"),
    (re.compile(r"sand|gravel|dirt|trap", re.I), "ground:sand"),
    (re.compile(r"grass|green|ground|terrain|soil|meadow|field|lawn|verge|border", re.I), "ground:terrain"),
    (re.compile(r"road|asph|tarmac|track|pit|concrete|runoff|run_off|line|marks|starts?\b|grid", re.I), "ground:road"),
]
COLOUR = {
    "ground:road": (0.30, 0.31, 0.33, 1.0),
    "ground:kerbs": (0.78, 0.25, 0.22, 1.0),
    "ground:terrain": (0.30, 0.45, 0.24, 1.0),
    "ground:sand": (0.76, 0.67, 0.47, 1.0),
    "structure:barriers": (0.72, 0.72, 0.70, 1.0),
    "structure:objects": (0.55, 0.55, 0.52, 1.0),
    "structure:trees": (0.22, 0.36, 0.20, 1.0),
    "line:racing": (0.95, 0.80, 0.20, 1.0),
    "line:pit": (0.30, 0.65, 0.95, 1.0),
    "marker:start-finish": (1.0, 1.0, 1.0, 1.0),
    "marker:sector": (0.95, 0.55, 0.15, 1.0),
}
SKIP = re.compile(r"collid|shadow|_phys|physics|occluder|_cam|camera|sky|cloud|horizon|crowd|people|spectator|_blur|decal", re.I)
#: Materials the game does not draw: invisible collision walls, occluders.
NOT_DRAWN = re.compile(r"^(physics|phys|collision|collider|invisible|occ|occluder)(_|$)", re.I)
TREES = re.compile(r"tree|bush|foliage|plant|vegetation|forest|hedge|ivy", re.I)
#: Container scenes with nothing for a course: cameras, sounds, people, the academy's cones.
NOT_WALKED = re.compile(r"academy|camera|cam_seq|people|crowd|marshal|fmod|sound|vr_cam|tv\d?_cam", re.I)
CENTRE = re.compile(r"cent(er|re)", re.I)
#: The scenes of start positions, by name: the grid, the pit boxes, the hot lap's start.
GRID = re.compile(r"^(?!.*(pit|hotlap)).*(grid|spawnpoints_race|starting|start_pos)")
PITS = re.compile(r"pit(lane|_spawn)|spawnpoints_pit")
HOTLAP = re.compile(r"hotlap")
#: Models above this many triangles that are no ground are drawn from their next level of detail.
COARSE_FROM = 2000


#: Folders whose meshes the game never draws: its collision surfaces (`static_mesh/physics/...`), drawn in the
#: editor's default material over the visible road.
HIDDEN_FOLDERS = re.compile(r"(^|/)(physics|collision|colliders?)/", re.I)


def hidden(path: str) -> bool:
    """A mesh in one of the game's never-drawn folders."""
    return bool(HIDDEN_FOLDERS.search(path.replace("\\", "/")))


def _stem(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def _norm(text: str) -> str:
    return "".join(_tokens(text))


def line_length(p: np.ndarray | None, *, closed: bool | None = None) -> float:
    if p is None or len(p) < 2:
        return 0.0
    d = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
    gap = float(np.linalg.norm(p[-1] - p[0]))
    if closed is None:
        closed = gap < 60
    return d + (gap if closed else 0.0)


@dataclass
class TrackScene:
    """A track's main scene and everything it places, read once."""

    track: str
    main: str
    nodes: list[scene.Node]
    missing: list[str]
    info: dict
    layouts: dict[str, scene.Node]  # layout key (its scene's name) -> the container placing it
    placed_by: dict[str, set[str]] = field(default_factory=dict)  # scene path -> the names of the containers placing it

    def named_for(self, path: str, layout: str) -> bool:
        """Whether a container placing the scene names the layout (`spawnpoints_grid_layout_gp+east`)."""
        short = [t for t in _tokens(layout) if t != "layout"]
        for name in self.placed_by.get(path, ()):
            toks = _tokens(name)
            if short and any(toks[i:i + len(short)] == short for i in range(len(toks) - len(short) + 1)):
                return True
        return False

    def owner(self, path: str) -> str | None:
        """The layout a scene belongs to by its name (`barriers_layout_gp` -> `layout_gp`), else None (all)."""
        stem = _stem(path)
        if stem in self.layouts:
            return stem
        hits = [k for k in self.layouts if k in stem]
        if not hits:
            toks = _tokens(stem)
            for k in self.layouts:
                short = [t for t in _tokens(k) if t != "layout"]
                if short and any(toks[i:i + len(short)] == short for i in range(len(toks) - len(short) + 1)):
                    hits.append(k)
        return max(hits, key=len) if hits else None

    def belongs(self, node: scene.Node, layout: str | None) -> bool:
        """Whether a node is part of `layout`'s course: in no other layout's scene."""
        for s in node.chain[1:]:
            o = self.owner(s)
            if o is not None and o != layout:
                return False
        return True


def track_scene(game: Game, item: Item) -> TrackScene | None:
    """The track's main scene, walked (cached per game); None when the track has none."""
    cache: dict[str, TrackScene | None] = game.__dict__.setdefault("_track_scenes", {})
    key = item.id.lower()
    if key in cache:
        return cache[key]
    files = {f.lower(): f for f in item.files}
    main = files.get(f"{item.prefix}{item.id}.scene".lower())
    if main is None:
        tops = [f for f in item.files if f.lower().endswith(".scene") and f.count("/") == item.prefix.count("/")]
        main = tops[0] if len(tops) == 1 else None
    ts = None
    if main:
        w = scene.walk(game.read, main, skip=lambda name, path: bool(NOT_WALKED.search(path) or NOT_WALKED.search(name)))
        info: dict = next((n.track_info() for n in w.nodes if n.type == "Track Info"), {})
        by_scene: dict[str, list[scene.Node]] = {}
        for n in w.nodes:
            by_scene.setdefault(n.scene, []).append(n)
        layouts: dict[str, scene.Node] = {}
        for n in w.nodes:
            inner = n.contains
            if inner and any(k.type == "Spline" and CENTRE.search(k.name) for k in by_scene.get(inner, [])):
                layouts.setdefault(_stem(inner), n)
        placed: dict[str, set[str]] = {}
        for n in w.nodes:
            if n.contains:
                placed.setdefault(n.contains, set()).add(n.name)
        ts = TrackScene(item.id, main, w.nodes, w.missing, info, dict(sorted(layouts.items())), placed)
    cache[key] = ts
    return ts


@dataclass
class Layout:
    track: str
    layout: str
    item: Item
    card: dict = field(default_factory=dict)
    scene: TrackScene | None = None

    @property
    def id(self) -> str:
        return f"{self.track}@{self.layout}" if self.layout else self.track

    @property
    def track_title(self) -> str:
        name = (self.scene.info.get("name") if self.scene else None) or self.track.replace("_", " ")
        small = {"of", "the", "de", "la", "le", "di", "del", "and", "am"}

        def word(i: int, w: str) -> str:
            if i and w.lower() in small:
                return w.lower()
            return "-".join(p[:1].upper() + p[1:].lower() if len(p) > 3 or not p.isupper() else p for p in w.split("-"))

        return " ".join(word(i, w) for i, w in enumerate(name.split()))

    @property
    def title(self) -> str:
        v = pick(self.card, "name", "displayName", "display_name", "screenName", "title") if self.card else None
        if isinstance(v, (str, int, float)):
            return str(v).strip()
        drop = {"layout", "track", *_tokens(self.track), *_tokens(self.track_title)}
        words = [w for w in _tokens(self.layout) if w not in drop]
        rest = " ".join(w.upper() if len(w) <= 3 else w.capitalize() for w in words)
        return f"{self.track_title} {rest}".strip()

    def nodes(self) -> list[scene.Node]:
        """The nodes of this layout's own scene (its splines)."""
        c = self.scene.layouts.get(self.layout.lower()) if self.scene and self.layout else None
        return [n for n in self.scene.nodes if n.scene == c.contains] if c is not None else []

    def spline(self, pattern: str) -> np.ndarray | None:
        """The first of the layout's splines whose name matches."""
        rx = re.compile(pattern, re.I)
        for n in self.nodes():
            if n.type == "Spline" and rx.search(n.name):
                p = n.spline()
                if p is not None and len(p) > 1:
                    return p
        return None

    def centre(self) -> np.ndarray | None:
        return self.spline(CENTRE.pattern)

    def length(self) -> float | None:
        v = pick(self.card, "length", "trackLength", "track_length", "lengthKm", "length_m") if self.card else None
        if v is None:
            c = self.centre()
            return round(line_length(c), 1) if c is not None else None
        if isinstance(v, (int, float)):
            return float(v) * (1000 if v < 50 else 1)
        m = re.search(r"([\d.,]+)\s*(km|m)?", str(v).replace(" ", ""))
        if not m:
            return None
        try:
            value = float(m.group(1).replace(",", "."))
        except ValueError:
            return None
        return value * 1000 if (m.group(2) or "").lower() == "km" or value < 50 else value

    def mesh_nodes(self) -> list[scene.Node]:
        if not self.scene:
            return []
        key = self.layout.lower() or None
        return [n for n in self.scene.nodes if n.type in ("SMesh", "ISMesh") and self.scene.belongs(n, key)]

    def models(self) -> list[str]:
        """The model files the course draws from."""
        if self.scene:
            out = set()
            for n in self.mesh_nodes():
                path = n.mesh if n.type == "SMesh" else n.instanced
                if path:
                    out.add(path)
            return sorted(out)
        return self.item.under(".mesh")

    def sources(self, game: Game) -> list[Path]:
        first = self.scene.main if self.scene else (self.models() or [None])[0]
        return [game.content.origin(first)] if first else []


def layouts_of(game: Game, item: Item) -> list[Layout]:
    """A track's layouts: the containers of its main scene that place a scene with a centre line. A track without
    a scene (a mod made another way) is one layout of all its models."""
    cards = dict(game.json_cards(item))
    ts = track_scene(game, item)
    if ts and ts.layouts:
        out = []
        for key in ts.layouts:
            card = next((d for k, d in cards.items() if f"/{key}/" in k.lower() or _stem(k) == key), {})
            out.append(Layout(item.id, key, item, card, ts))
        return out
    card = next(iter(cards.values()), {}) if cards else {}
    return [Layout(item.id, "", item, card, ts)]


def all_layouts(game: Game) -> list[Layout]:
    out = []
    for item in game.tracks.values():
        out += layouts_of(game, item)
    return out


def _names(lay: Layout) -> set[str]:
    c = lay.scene.layouts.get(lay.layout.lower()) if lay.scene and lay.layout else None
    names = {lay.layout, lay.layout.lower().removeprefix("layout_"), lay.title, lay.title[len(lay.track_title):],
             c.name if c is not None else ""}
    return {_norm(n) for n in names if _norm(n)}


def find_layout(game: Game, track: str, layout: str | None = "", *, warn=None) -> Layout | None:
    """A layout by the track's id or name and the layout's id or name. The telemetry names both in one text
    (`imola gp`), so a track text of several words is also tried as the track and the layout."""
    track = (track or "").strip()
    tries = [(track, (layout or "").strip())]
    if not layout:
        words = track.split()
        tries += [(" ".join(words[:i]), " ".join(words[i:])) for i in range(len(words) - 1, 0, -1)]
    for t, l in tries:
        item = game.tracks.get(t.lower()) or game.tracks.get(t.lower().replace(" ", "_"))
        if item is None:
            item = next((it for it in game.tracks.values()
                         if _norm(t) and _norm(t) in {_norm(it.id), _norm(layouts_of(game, it)[0].track_title)}), None)
        if item is None:
            continue
        lays = layouts_of(game, item)
        if not l:
            return lays[0]
        for lay in lays:
            if lay.layout.lower() == l.lower() or _norm(l) in _names(lay):
                return lay
        if warn:
            warn(f"{item.id} has no layout {l!r}; using {lays[0].layout or 'its only layout'}")
        return lays[0]
    return None


def category(path: str, material: str) -> str | None:
    """A model's part of the course by its material (or its file's name); None for scenery."""
    for text in (material, Path(path.replace("\\", "/")).stem):
        for pattern, name in CATEGORY:
            if pattern.search(text):
                return name
    return None


@dataclass
class Course:
    parts: list[glb.Part]
    info: dict
    skipped: list[str]
    images: list[tuple[bytes, str]] = field(default_factory=list)


def _r(a, digits: int = 2) -> list[float]:
    return [round(float(v), digits) for v in a]


def _line(p: np.ndarray) -> dict:
    d = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    return {"x": _r(p[:, 0]), "y": _r(p[:, 1]), "z": _r(p[:, 2]), "distance": _r(d, 1)}


def _along(line: np.ndarray, point: np.ndarray) -> float:
    """How far along a line the point nearest to `point` is."""
    i = int(np.argmin(np.linalg.norm(line - point, axis=1)))
    return float(np.linalg.norm(np.diff(line[: i + 1], axis=0), axis=1).sum())


def _median_gap(points: np.ndarray, line: np.ndarray) -> float:
    d = np.sqrt(((points[:, None, :] - line[None, :, :]) ** 2).sum(-1)).min(1)
    return float(np.median(d))


def _points(n: scene.Node) -> np.ndarray:
    gates = n.gates() if n.type == "Zone" else []
    return np.array([g.mean(axis=0) for g in gates]) if gates else n.position[None, :]


def _pick_scene(lay: Layout, nodes: list[scene.Node], word: re.Pattern, line: np.ndarray | None,
                gap: float = 25.0) -> list[scene.Node]:
    """The nodes of the one scene (its name matching `word`) that serves this layout: the scene named after it (or
    placed by a container naming it), else a shared one lying along `line` (its centre line, or its pit lane for
    the pit boxes)."""
    ts = lay.scene
    groups: dict[str, list[scene.Node]] = {}
    for n in nodes:
        if word.search(_stem(n.scene)):
            groups.setdefault(n.scene, []).append(n)
    key = lay.layout.lower()
    own = [g for s, g in groups.items() if ts.owner(s) == key] or [g for s, g in groups.items() if ts.named_for(s, key)]
    if own:
        return own[0]
    shared = [g for s, g in groups.items() if ts.owner(s) is None and all(ts.belongs(n, key) for n in g)]
    if line is None:
        return shared[0] if len(shared) == 1 else []
    best = []
    for g in shared:
        d = _median_gap(np.concatenate([_points(n) for n in g]), line)
        if d < gap:
            best, gap = g, d
    return best


def _gates(lay: Layout, centre: np.ndarray | None) -> list[dict]:
    zones = [n for n in lay.scene.nodes if n.type == "Zone"]
    out = []
    up = np.array([0.0, 1.0, 0.0])
    for z in _pick_scene(lay, zones, re.compile("timeline"), centre, 40.0):
        for quad in z.gates():
            if len(quad) != 4:
                continue
            # A gate is a thin quad across the track: corners 0 and 3 at one end, 1 and 2 at the other.
            a, b = (quad[0] + quad[3]) / 2, (quad[1] + quad[2]) / 2
            g: dict = {}
            if centre is not None:
                mid = (a + b) / 2
                i = int(np.argmin(np.linalg.norm(centre - mid, axis=1)))
                fwd = centre[min(i + 1, len(centre) - 1)] - centre[max(i - 1, 0)]
                if np.dot(a - b, np.cross(up, fwd)) < 0:  # the car's left is up x forward
                    a, b = b, a
                g["distance"] = round(_along(centre, mid), 1)
            out.append({"left": _r(a), "right": _r(b), **g})
    if centre is not None and out:
        # The game's centre lines start at the start and finish (measured on every track): the gate nearest the
        # line's start is the finish, the rest follow along the line.
        lap = max(line_length(centre), 1.0)
        start = min(out, key=lambda g: min(g["distance"], lap - g["distance"]))["distance"]
        out.sort(key=lambda g: (g["distance"] - start) % lap)
    for i, g in enumerate(out):
        g["index"] = i
    return out


def _spots(lay: Layout, word: re.Pattern, line: np.ndarray | None, gap: float = 25.0) -> list[list[float]]:
    starts = [n for n in lay.scene.nodes if n.type == "Start Pos"]

    def index(n: scene.Node) -> int:
        m = n.payload.msg(104) if n.payload else None
        if m is not None and m.has(2):
            return m.int(2)
        digits = re.findall(r"\d+", n.name)
        return int(digits[-1]) if digits else 0

    return [_r(n.position) for n in sorted(_pick_scene(lay, starts, word, line, gap), key=index)]


def build(game: Game, layout: Layout, *, scenery: bool = True, trees: bool = True, budget: int = 4_000_000,
          lod: int = 0, colours: bool = True, textured: bool = True, base_px: int = textures.LEVEL_BASE,
          maps_px: int = textures.LEVEL_MAPS, log=print) -> Course:
    """
    A layout as a course. Each part (road, kerbs, grass, ...) is one primitive
    per material, in the material's colour (`materials.py`: its base-colour
    texture's average, else its `ksBaseColor`) as `COLOR_0`; with `textured`
    (the default) also its base-colour texture (at most `base_px` across),
    normal map and roughness/metal map (at most `maps_px`, 0 for none), cut
    out (MASK) or blended (glass) as the material says. With `scenery` (the
    default) also everything else the track places (buildings, stands,
    signs), with `trees` its trees.
    """
    groups: dict[tuple[str, str], list[tuple[np.ndarray, np.ndarray, np.ndarray | None]]] = {}
    library = materials.Library(game.read)
    images = textures.Images(game.read, base=base_px, maps=maps_px, extras=maps_px > 0) if (colours and textured) else None
    skipped: list[str] = []
    cache: dict[str, mesh.Mesh | None] = {}
    triangles = 0

    def read(path: str) -> mesh.Mesh | None:
        key = path.replace("\\", "/").lower()
        if key not in cache:
            try:
                cache[key] = mesh.read(game.read(path))
            except (mesh.Unreadable, KeyError) as e:
                skipped.append(f"{key.rsplit('/', 1)[-1]}: {e}")
                cache[key] = None
        return cache[key]

    def add(path: str, m: mesh.Mesh, worlds: list[np.ndarray], level_index: int, forced: str | None = None):
        nonlocal triangles
        level = m.lods[min(level_index, len(m.lods) - 1)]
        if not len(level.indices):
            return
        names = [r.material for r in level.ranges] or [""]
        if (forced is None and level_index + 1 < len(m.lods) and len(level.indices) > COARSE_FROM
                and len(m.lods[level_index + 1].indices)
                and not any((category(path, n) or "scenery").startswith("ground:") for n in names)):
            # Guard rails, fences and buildings: their next level (a tenth of the triangles on the long tracks'
            # rails) - the ground keeps its finest level, the laps lie on it.
            level = m.lods[level_index + 1]
            names = [r.material for r in level.ranges] or [""]
        paths = [r.path for r in level.ranges] or [""]
        fmat = level.material_of_faces()
        for k in np.unique(fmat):
            name = names[k] if k >= 0 else names[0]
            material = paths[k] if k >= 0 else paths[0]
            if NOT_DRAWN.search(name):
                continue
            part = forced or category(path, name)
            if part is None:
                if not scenery:
                    continue
                part = "structure:objects"
            used, inv = np.unique(level.indices[fmat == k], return_inverse=True)
            local = level.positions[used].astype(np.float64)
            tri = inv.reshape(-1, 3)
            uv = None
            if images is not None and material:
                found = library.material(material)
                if found.texture:
                    sets = level.uv_sets or [level.uv]
                    got = sets[found.uv_set] if found.uv_set < len(sets) and sets[found.uv_set] is not None else sets[0]
                    if got is not None:
                        uv = got[used].astype(np.float64) * found.uv_scale + found.uv_offset
            for w in worlds:
                if part in SCENERY and triangles + len(tri) > budget:
                    break
                triangles += len(tri)
                groups.setdefault((part, material), []).append((scene.apply(w, local), tri, uv))

    forest: list[tuple[str, mesh.Mesh, list]] = []
    if layout.scene:
        for n in layout.mesh_nodes():
            if n.type == "SMesh":
                path = n.mesh
                if not path or hidden(path) or SKIP.search(_stem(path)) or SKIP.search(n.name) or (TREES.search(_stem(path)) and not trees):
                    continue
                m = read(path)
                if m is not None:
                    add(path, m, [n.world], lod)
            elif trees and scenery:
                got = n.instances()
                if not got or SKIP.search(got[0]) or re.search(r"characters|people|marshal", got[0], re.I):
                    continue
                m = read(got[0])
                if m is not None:
                    forest.append((got[0], m, got[1]))
        # The trees, at their coarsest level, every k-th copy when there are more than TREE_BUDGET triangles of
        # them: thinned evenly, so a wood stays a wood everywhere rather than ending where the budget ran out.
        cost = sum(len(m.lods[-1].indices) * len(w) for _, m, w in forest)
        step = max(1, -(-cost // TREE_BUDGET))
        if step > 1:
            log(f"  trees: every {step}th of {sum(len(w) for _, m, w in forest):,} drawn ({cost:,} triangles in all)")
        for path, m, worlds in forest:
            add(path, m, worlds[::step], len(m.lods) - 1, forced="structure:trees")
    else:
        for f in layout.models():
            stem = _stem(f)
            if hidden(f) or SKIP.search(stem) or (TREES.search(stem) and not trees):
                continue
            m = read(f)
            if m is not None:
                add(f, m, [np.eye(4)], lod)

    parts = []
    coloured = drawn = 0
    for (name, material), pieces in sorted(groups.items()):
        pos, tri, uvs, base = [], [], [], 0
        for p, t, uv in pieces:
            pos.append(p)
            tri.append(t + base)
            uvs.append(uv if uv is not None else np.zeros((len(p), 2)))
            base += len(p)
        colour = COLOUR.get(name, (0.6, 0.6, 0.6, 1.0))
        found = library.material(material) if (colours and material) else None
        if found is not None and found.colour is not None:
            colour = found.colour
            coloured += 1
        label = material.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0] if material else ""
        look = images.look(found) if (images is not None and found is not None) else None
        if look is not None and any(uv is not None for _, _, uv in pieces):
            drawn += 1
            parts.append(glb.Part(name, np.concatenate(pos), np.concatenate(tri), (*look.colour[:3], look.colour[3]),
                                  uvs=np.concatenate(uvs), image=look.image, alpha=look.alpha, cutoff=found.cutoff,
                                  material=label, normal_image=look.normal, mr_image=look.mr, occlusion=look.occlusion,
                                  roughness=found.roughness, metallic=found.metallic,
                                  double_sided=found.double_sided or look.alpha != "OPAQUE", kind="glass" if found.glass else ""))
            continue
        # A see-through surface (a net, a fence of the `Fence` shader) whose holes cannot be drawn without
        # its texture: half see-through, so it does not wall the track in.
        alpha = "BLEND" if found is not None and found.see_through else "OPAQUE"
        if alpha == "BLEND":
            colour = (*colour[:3], 0.4)
        parts.append(glb.Part(name, np.concatenate(pos), np.concatenate(tri), colour, material=label, alpha=alpha,
                              roughness=found.roughness if found is not None else None,
                              metallic=found.metallic if found is not None else None))
    if groups:
        log(f"  {coloured} of {len(groups)} surfaces in their material's own colour, {drawn} with their textures")
    if images is not None and images.images:
        log(f"  {len(images.images)} images, {images.bytes / 1e6:.1f} MB; {len(images.failed)} textures unreadable")

    first = layout.scene.main if layout.scene else (layout.models() or layout.item.files)[0]
    info: dict = {
        "format": "heat3d-acevo-track",
        "version": FORMAT_VERSION,
        "game": GAME,
        "track": layout.track,
        "layout": layout.layout,
        "name": layout.title,
        "trackName": layout.track_title,
        "origin": game.origin(first),
        "extractor": __version__,
    }
    if layout.scene:
        for k in ("latitude", "longitude"):
            if k in layout.scene.info:
                info[k] = round(layout.scene.info[k], 6)
    length = layout.length()
    if length:
        info["length"] = round(length, 1)
    for key in ("country", "city", "pitboxes", "description", "tags"):
        v = pick(layout.card, key) if layout.card else None
        if v not in (None, "", []):
            info[key] = v

    if layout.scene and layout.layout:
        centre = layout.centre()
        ideal = layout.spline(r"ideal(?!.*orig)")
        pit = layout.spline(r"pit")
        if pit is None and centre is not None:
            # A pit lane shared by the track's layouts: the one closest to this layout's centre line.
            pits = [n.spline() for n in layout.scene.nodes if n.type == "Spline" and re.search(r"pit", n.name, re.I)
                    and layout.scene.belongs(n, layout.layout.lower())]
            pits = [p for p in pits if p is not None and len(p) > 1]
            if pits:
                pit = min(pits, key=lambda p: _median_gap(p[:: max(1, len(p) // 50)], centre))
        lines = {"racingLine": ideal, "centreLine": centre, "limitsLeft": layout.spline(r"limits?_left|left_limit"),
                 "limitsRight": layout.spline(r"limits?_right|right_limit"), "pitLane": pit}
        for k, p in lines.items():
            if p is not None:
                info[k] = _line(p)
        for name, p, width in (("line:racing", ideal if ideal is not None else centre, 0.6), ("line:pit", pit, 0.8)):
            if p is not None:
                verts, tris = glb.ribbon(p, width)
                parts.append(glb.Part(name, verts, tris, COLOUR[name]))
        for name, word, line, gap in (("grid", GRID, centre, 25.0), ("pits", PITS, pit if pit is not None else centre, 40.0),
                                      ("hotlapStart", HOTLAP, centre, 25.0)):
            spots = _spots(layout, word, line, gap)
            if spots:
                info[name] = spots
        gates = _gates(layout, centre)
        if gates:
            info["timing"] = gates
        for g in gates:
            verts, tris = glb.ribbon(np.array([g["left"], g["right"]]), 1.0, lift=0.08)
            name = "marker:start-finish" if g["index"] == 0 else f"marker:sector {g['index']}"
            parts.append(glb.Part(name, verts, tris, COLOUR["marker:start-finish" if g["index"] == 0 else "marker:sector"]))
    info["parts"] = {}
    for p in parts:
        info["parts"][p.name] = info["parts"].get(p.name, 0) + int(len(p.triangles))
    if layout.scene and layout.scene.missing:
        skipped += [f"{m}: not in the packages" for m in layout.scene.missing]
    if skipped:
        info["skipped"] = skipped
    if images is not None and images.failed:
        info["unreadableTextures"] = len(images.failed)
    return Course(parts, info, skipped, images.images if images is not None else [])


def write(game: Game, layout: Layout, out_dir: Path, *, scenery: bool = True, trees: bool = True,
          budget: int = 4_000_000, colours: bool = True, textured: bool = True, maps_px: int = textures.LEVEL_MAPS,
          log=print, lod_steps: bool = True) -> list[Path]:
    """The course of one layout: `<id>.glb` and `<id>.course.json`. Nothing is written without a surface."""
    course = build(game, layout, scenery=scenery, trees=trees, budget=budget, colours=colours, textured=textured,
                   maps_px=maps_px, log=log)
    if not any(p.name.startswith(("ground:", "structure:", "scenery:")) for p in course.parts):
        raise mesh.Unreadable("; ".join(course.skipped) or "no model with a road, kerb, grass, sand or barrier material")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = layout.id.replace("@", "__")
    model = out_dir / f"{stem}.glb"
    size = glb.write(model, course.parts, extras={"game": GAME, "track": layout.track, "layout": layout.layout, "name": layout.title,
                                                  "course_format": FORMAT_VERSION}, images=course.images)
    info = out_dir / f"{stem}.course.json"
    info.write_text(json.dumps(course.info, separators=(",", ":")), encoding="utf-8")
    log(f"wrote {model.name} ({size} bytes) and {info.name}")
    if lod_steps:
        # Detail steps for 3DHeat (3DHeat-GameFiles lod-steps): structures in cells with simplified shapes, Full as written.
        from heat3d_gamefiles.lodcells import add_lod_steps

        st = add_lod_steps(model)
        log(f"detail steps left out: {st['skipped']}" if st.get("skipped") else f"detail steps: {st['cells']} cells, triangles by step {st['steps']}")
    return [model, info]


def warn(text: str) -> None:
    print(text, file=sys.stderr)
