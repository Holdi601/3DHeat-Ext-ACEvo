"""
Assetto Corsa EVO tracks, from the user's own install, as 3DHeat courses.

A track is a folder of the content tree, `content/tracks/<track id>/`: its
models (`.mesh`) and its layouts' data and cards. The course is the track's
models sorted by what their materials are (road, kerbs, grass, sand, barriers,
the rest as scenery), in the game's own world coordinates (metres, Y up): the
frame the shared-memory telemetry uses, so a lap drawn over it needs no
transform.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import __version__, glb, mesh
from .content import Game, Item, pick

GAME = "assetto-corsa-evo"
CATEGORY = [
    (re.compile(r"kerb|curb|rumble|sausage", re.I), "ground:kerbs"),
    (re.compile(r"wall|barrier|guard|fence|tyre|tire|armco|rail|catch|tecpro|concrete_block|jersey", re.I), "structure:barriers"),
    (re.compile(r"sand|gravel|dirt|trap", re.I), "ground:sand"),
    (re.compile(r"grass|ground|terrain|soil|meadow|field|lawn|verge", re.I), "ground:terrain"),
    (re.compile(r"road|asphalt|tarmac|track|pit|concrete|runoff|run_off|paint_line|lines?_|bridge", re.I), "ground:road"),
]
COLOUR = {
    "ground:road": (0.30, 0.31, 0.33, 1.0),
    "ground:kerbs": (0.78, 0.25, 0.22, 1.0),
    "ground:terrain": (0.30, 0.45, 0.24, 1.0),
    "ground:sand": (0.76, 0.67, 0.47, 1.0),
    "structure:barriers": (0.72, 0.72, 0.70, 1.0),
    "scenery:objects": (0.55, 0.55, 0.52, 1.0),
}
SKIP = re.compile(r"collid|shadow|_phys|physics|occluder|_cam|camera|sky|cloud|horizon|crowd|people|spectator|_blur", re.I)
TREES = re.compile(r"tree|bush|foliage|plant|vegetation|forest|hedge", re.I)


@dataclass
class Layout:
    track: str
    layout: str
    item: Item
    card: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"{self.track}@{self.layout}" if self.layout else self.track

    @property
    def title(self) -> str:
        v = pick(self.card, "name", "displayName", "display_name", "screenName", "title") if self.card else None
        return str(v).strip() if isinstance(v, (str, int, float)) else f"{self.track} {self.layout}".strip()

    def length(self) -> float | None:
        v = pick(self.card, "length", "trackLength", "track_length", "lengthKm", "length_m") if self.card else None
        if isinstance(v, (int, float)):
            return float(v) * (1000 if v < 50 else 1)
        m = re.search(r"([\d.,]+)\s*(km|m)?", str(v or "").replace(" ", ""))
        if not m:
            return None
        try:
            value = float(m.group(1).replace(",", "."))
        except ValueError:
            return None
        return value * 1000 if (m.group(2) or "").lower() == "km" or value < 50 else value

    def models(self) -> list[str]:
        """The track's model files: those of the whole track, and this layout's own."""
        out = []
        for f in self.item.under(".mesh"):
            rest = f[len(self.item.prefix):]
            parts = rest.split("/")
            # A model inside another layout's folder belongs to that layout alone.
            other = [p for p in parts[:-1] if p.lower().startswith("layout") and p.lower() != (self.layout or "").lower()]
            if not other:
                out.append(f)
        return out

    def sources(self, game: Game) -> list[Path]:
        return [game.content.origin(self.models()[0])] if self.models() else []


def layouts_of(game: Game, item: Item) -> list[Layout]:
    """A track's layouts: each folder named `layout*` with a card or models of its own; else the track as one."""
    cards = dict(game.json_cards(item))
    found: dict[str, Layout] = {}
    for f in item.files:
        rest = f[len(item.prefix):].split("/")
        for p in rest[:-1]:
            if p.lower().startswith("layout") and p.lower() not in found:
                card = next((d for k, d in cards.items() if f"/{p.lower()}/" in k.lower()), {})
                found[p.lower()] = Layout(item.id, p, item, card)
    if found:
        return [found[k] for k in sorted(found)]
    card = next(iter(cards.values()), {}) if cards else {}
    return [Layout(item.id, "", item, card)]


def all_layouts(game: Game) -> list[Layout]:
    out = []
    for item in game.tracks.values():
        out += layouts_of(game, item)
    return out


def find_layout(game: Game, track: str, layout: str | None = "") -> Layout | None:
    item = game.tracks.get(track.lower())
    if item is None:
        return None
    lays = layouts_of(game, item)
    for lay in lays:
        if lay.layout.lower() == (layout or "").lower():
            return lay
    return lays[0] if lays and not layout else (lays[0] if len(lays) == 1 else None)


def category(path: str, material: str) -> str | None:
    """A model's part of the course by its material (or its file's name); None for scenery."""
    for text in (material, Path(path).stem):
        for pattern, name in CATEGORY:
            if pattern.search(text):
                return name
    return None


@dataclass
class Course:
    parts: list[glb.Part]
    info: dict
    skipped: list[str]


def build(game: Game, layout: Layout, *, scenery: bool = False, trees: bool = False, budget: int = 4_000_000,
          lod: int = 0, log=print) -> Course:
    groups: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {}
    skipped: list[str] = []
    triangles = 0
    for f in layout.models():
        stem = Path(f).stem
        if SKIP.search(stem) or (TREES.search(stem) and not trees):
            continue
        try:
            m = mesh.read(game.read(f))
        except mesh.Unreadable as e:
            skipped.append(f"{Path(f).name}: {e}")
            continue
        level = m.lods[min(lod, len(m.lods) - 1)]
        if not len(level.indices):
            continue
        fmat = level.material_of_faces()
        names = [r.material for r in level.ranges] or [""]
        for k in np.unique(fmat):
            name = names[k] if k >= 0 else names[0]
            part = category(f, name)
            if part is None:
                if not scenery:
                    continue
                part = "scenery:objects"
            faces = level.indices[fmat == k]
            if part == "scenery:objects" and triangles + len(faces) > budget:
                continue
            triangles += len(faces)
            groups.setdefault(part, []).append((level.positions.astype(np.float64), faces))
    parts = []
    for name, pieces in sorted(groups.items()):
        pos, tri, base = [], [], 0
        for p, t in pieces:
            used, inv = np.unique(t, return_inverse=True)
            pos.append(p[used])
            tri.append(inv.reshape(-1, 3) + base)
            base += len(used)
        parts.append(glb.Part(name, np.concatenate(pos), np.concatenate(tri), COLOUR.get(name, (0.6, 0.6, 0.6, 1.0))))
    info: dict = {
        "format": "heat3d-acevo-track",
        "version": 1,
        "game": GAME,
        "track": layout.track,
        "layout": layout.layout,
        "name": layout.title,
        "origin": game.origin(layout.models()[0]) if layout.models() else "game",
        "extractor": __version__,
    }
    length = layout.length()
    if length:
        info["length"] = round(length, 1)
    for key in ("country", "city", "pitboxes", "description", "tags"):
        v = pick(layout.card, key) if layout.card else None
        if v not in (None, "", []):
            info[key] = v
    info["parts"] = {p.name: int(len(p.triangles)) for p in parts}
    if skipped:
        info["skipped"] = skipped
    return Course(parts, info, skipped)


def write(game: Game, layout: Layout, out_dir: Path, *, scenery: bool = False, trees: bool = False,
          budget: int = 4_000_000, log=print) -> list[Path]:
    """The course of one layout: `<id>.glb` and `<id>.course.json`. Nothing is written without a surface."""
    course = build(game, layout, scenery=scenery, trees=trees, budget=budget, log=log)
    if not any(p.name.startswith(("ground:", "structure:", "scenery:")) for p in course.parts):
        raise mesh.Unreadable("; ".join(course.skipped) or "no model with a road, kerb, grass, sand or barrier material")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = layout.id.replace("@", "__")
    model = out_dir / f"{stem}.glb"
    size = glb.write(model, course.parts, extras={"game": GAME, "track": layout.track, "layout": layout.layout, "name": layout.title})
    info = out_dir / f"{stem}.course.json"
    info.write_text(json.dumps(course.info, separators=(",", ":")), encoding="utf-8")
    log(f"wrote {model.name} ({size} bytes) and {info.name}")
    return [model, info]
