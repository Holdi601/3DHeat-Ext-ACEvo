"""
Assetto Corsa EVO cars, from the user's own install: the catalogue (each car's
card as its JSON files give it) and a car file for the 3DHeat viewer with every
car in its own shape at its true size.

A car's outside is `meshes/<name>_exterior.mesh`, with its levels of detail
and a rigid bone tree (`CAR_BODY`, `HUB_LF`, `WHEEL_LF`, `DISC_LF`, ...); the
vertices are in the car's resting pose, the car's left at +x, its front at +z,
the road at y = 0. The rims are models of their own (`<name>_rim_lf.mesh`, ...,
centred on the wheel's axle) and the tyres shared ones under
`cars/common_assets/parts/tyres/`; the car's `skins/*.rimmesh` names both, and
both sit at the `WHEEL_xx` bones. The wheels are the rims, the tyres and what
follows the wheel bones (`WHEEL`, `TYRE`/`TIRE`, `RIM`, `DISC`, `HUB` with
`LF`/`RF`/`LR`/`RR` or `FL`/`FR`/`RL`/`RR` in a bone's name); the rest is the
body. The interior, the driver, belts, nets, collision and shadow models and
the optional parts are left out. The car's axes in the file come from its
wheels: x right, y up from the road, z forward, about the wheels' middle.

The card: the name and mass from `data/cardata.car` (a protobuf: 1 { 1 mass in
kg, 2 name }), the make from the game's English names
(`uiresources/localization/en.cars.release.loc`, `brand_<id>=<name>`), and
any JSON card a mod brings.

The car file is made on the machine the game is on, for that machine's viewer:
the shapes are the game's, and the file is never shared.
"""

from __future__ import annotations

import gzip
import io
import json
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import __version__, materials, mesh, textures
from .content import Game, Item, pick, strings_of
from .protobuf import Malformed, Message

MAGIC = b"H3DCARS3"
#: 3: version 2 and the cars' textures (texture coordinates per piece, images after the cars' data).
FORMAT_VERSION = 3
MAGIC_V2 = b"H3DCARS2"
GAME = "assetto-corsa-evo"
WHEELS = ("wheel_lf", "wheel_rf", "wheel_lr", "wheel_rr")
MAX_PIECE = 65_000
#: Model files no outside view draws.
HIDDEN = re.compile(r"collid|shadow|interior|cockpit|driver|helmet|steer|damage|_blur|blur_|dash|seat|pedal|gauge|mirror_view|crew|lod_?shadow", re.I)
WHEEL_WORD = re.compile(r"wheel|tyre|tire|rim|hub|disc|brake", re.I)
CORNERS = {
    0: re.compile(r"(?<![a-z])(lf|fl|front_?left|left_?front)(?![a-z])", re.I),
    1: re.compile(r"(?<![a-z])(rf|fr|front_?right|right_?front)(?![a-z])", re.I),
    2: re.compile(r"(?<![a-z])(lr|rl|rear_?left|left_?rear)(?![a-z])", re.I),
    3: re.compile(r"(?<![a-z])(rr|rear_?right|right_?rear)(?![a-z])", re.I),
}


def corner_of(name: str) -> int | None:
    """Which wheel (0-3: FL, FR, RL, RR) a bone or model is, by its name."""
    n = name.replace("-", "_").replace(" ", "_")
    if not WHEEL_WORD.search(n):
        return None
    for k, pat in CORNERS.items():
        if pat.search(n):
            return k
    return None


# ----------------------------------------------------------------- the card


@dataclass
class Car:
    item: Item
    cards: list[tuple[str, dict]] = field(default_factory=list)
    data_strings: dict[int, list[str]] = field(default_factory=dict)
    data: Message | None = None  # data/cardata.car
    make: str = ""  # from the game's names

    @property
    def id(self) -> str:
        return self.item.id

    def _get(self, *keys):
        for _, doc in self.cards:
            v = pick(doc, *keys)
            if v not in (None, "", [], {}):
                return v
        return None

    @property
    def name(self) -> str:
        v = self._get("name", "displayName", "display_name", "screenName", "fullName", "model_name", "title")
        if isinstance(v, (str, int, float)):
            return str(v).strip()
        one = self.data.msg(1) if self.data else None
        return one.str(2).strip() if one is not None and one.str(2).strip() else self.id

    @property
    def brand(self) -> str:
        v = self._get("brand", "manufacturer", "make", "maker")
        return str(v).strip() if isinstance(v, (str, int, float)) else self.make

    def mass(self) -> float | None:
        one = self.data.msg(1) if self.data else None
        m = one.float(1) if one is not None else 0.0
        return round(m, 1) if 200 < m < 20000 else None

    def year(self) -> int | None:
        v = self._get("year", "modelYear", "model_year")
        if isinstance(v, int) and 1880 < v < 2100:
            return v
        m = re.search(r"\b(19[0-9]{2}|20[0-9]{2})\b", f"{v or ''} {self.name}")
        return int(m.group(1)) if m else None

    def card(self, origin: str = "game") -> dict:
        def num(*keys):
            v = self._get(*keys)
            if isinstance(v, (int, float)):
                return float(v)
            m = re.search(r"\d+(?:[.,]\d+)?", str(v or ""))
            return float(m.group(0).replace(",", ".")) if m else None

        drive = str(self._get("drivetrain", "traction", "drive", "layout") or "").upper()
        out = {
            "id": self.id,
            "name": self.name,
            "brand": self.brand or None,
            "class": self._get("class", "category", "carClass", "car_class", "group") or None,
            "year": self.year(),
            "country": self._get("country", "nation", "nationality") or None,
            "drivetrain": next((d for d in ("AWD", "4WD", "RWD", "FWD") if d in drive), None),
            "powerBhp": num("bhp", "power", "powerBhp", "hp", "max_power"),
            "torqueNm": num("torque", "torqueNm", "max_torque"),
            "weightKg": num("weight", "mass", "weightKg") or self.mass(),
            "topSpeedKmh": num("topspeed", "topSpeed", "top_speed", "vmax"),
            "origin": origin,
        }
        if out["drivetrain"] == "4WD":
            out["drivetrain"] = "AWD"
        if isinstance(out["class"], (dict, list)):
            out["class"] = None
        return {k: v for k, v in out.items() if v not in (None, [], "")}


BRANDS = "uiresources/localization/en.cars.release.loc"


def brands(game: Game) -> dict[str, str]:
    """The game's makes by their ids (`brand_alfa_romeo=Alfa Romeo`)."""
    try:
        text = game.read(BRANDS).decode("utf-8-sig", "replace")
    except KeyError:
        return {}
    out = {}
    for line in text.splitlines():
        key, eq, value = line.partition("=")
        if eq and key.strip().lower().startswith("brand_") and value.strip():
            out[key.strip().lower()[6:]] = value.strip()
    return out


def make_of(car_id: str, makes: dict[str, str]) -> str:
    """A car's make by its id (`ks_alfa_romeo_75_turbo_evo` -> `alfa_romeo`), the longest that fits."""
    rest = re.sub(r"^[a-z]{2,3}_", "", car_id.lower()) + "_"
    hits = [k for k in makes if rest.startswith(k + "_") or car_id.lower().startswith(k + "_")]
    return makes[max(hits, key=len)] if hits else ""


def all_cars(game: Game) -> list[Car]:
    out = []
    makes = brands(game)
    for item in game.cars.values():
        car = Car(item, game.json_cards(item), make=make_of(item.id, makes))
        data = sorted((f for f in item.files if f.lower().endswith(".car")), key=lambda f: "cardata" not in f.lower())
        if data:
            try:
                raw = game.read(data[0])
                car.data_strings = strings_of(raw)
                car.data = Message.parse(raw)
            except (KeyError, Malformed, ValueError):
                pass
        out.append(car)
    return out


# ----------------------------------------------------------------- shapes

KINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tyre", ("tyre", "tire")),
    ("decal", ("decal", "logo", "sticker", "number_plate", "numberplate", "sponsor")),
    ("glass", ("glass", "window", "windscreen", "windshield", "visor", "lexan")),
    ("taillight", ("taillight", "tail_light", "brakelight", "brake_light", "rearlight", "rear_light", "light_r", "stoplight")),
    ("light", ("headlight", "head_light", "lamp", "light", "led", "indicator", "blinker")),
    ("rim", ("rim", "wheel", "spoke", "hub", "nut")),
    ("chrome", ("chrome", "mirror", "exhaust", "metal", "alu", "steel")),
    ("interior", ("int_", "interior", "cockpit", "seat", "dash", "steer", "gauge", "belt", "pedal")),
    ("paint", ("carpaint", "car_paint", "paint", "body", "livery", "skin", "ext_")),
    ("trim", ("black", "plastic", "rubber", "grill", "grille", "carbon", "matte", "trim", "mesh", "net", "under", "floor", "chassis")),
)
DEFAULT_COLOUR = {
    "paint": (0.8, 0.8, 0.8), "glass": (0.08, 0.09, 0.11), "light": (0.95, 0.93, 0.85), "taillight": (0.55, 0.05, 0.05),
    "tyre": (0.12, 0.12, 0.13), "rim": (0.7, 0.71, 0.74), "chrome": (0.78, 0.79, 0.82), "trim": (0.1, 0.1, 0.11),
    "interior": (0.2, 0.2, 0.21), "other": (0.5, 0.5, 0.52), "decal": (0.8, 0.8, 0.8),
}


def material_kind(name: str) -> str:
    text = name.lower()
    for kind, words in KINDS:
        if any(w in text for w in words):
            return kind
    return "other"


def material_entry(name: str) -> dict:
    kind = material_kind(name)
    out = {"name": name, "kind": kind, "colour": list(DEFAULT_COLOUR[kind])}
    if kind == "glass":
        out["alpha"] = 0.45
    return out


@dataclass
class Piece:
    positions: np.ndarray
    normals: np.ndarray | None
    faces: np.ndarray
    groups: list[tuple[int, int]]
    uvs: list[np.ndarray | None] = field(default_factory=list)  # texture-coordinate sets 0 and 1, (n, 2) each


@dataclass
class Part:
    name: str
    role: str
    pivot: list[float]
    pieces: list[Piece]
    wheel: int | None = None

    @property
    def faces(self) -> int:
        return sum(len(p.faces) for p in self.pieces)


@dataclass
class Lod:
    parts: list[Part]
    distance: float | None = None


@dataclass
class Shape:
    lods: list[Lod]
    materials: list[dict]
    wheels: list[list[float]]
    lights: list[list[float]]
    height: float
    length: float
    paths: list[str] = field(default_factory=list)  # each material's file, as `materials`
    images: list[int] = field(default_factory=list)  # the car's images: indices into the file's images


def bone_world(bones: list[mesh.Bone]) -> dict[str, np.ndarray]:
    """Each bone's matrix in the model's space (row vectors: p' = p @ M), parents first."""
    by = {b.name: b for b in bones}
    out: dict[str, np.ndarray] = {}

    def world(b: mesh.Bone, depth=0) -> np.ndarray:
        if b.name in out:
            return out[b.name]
        m = b.matrix if np.any(b.matrix) else np.eye(4)
        if b.parent and b.parent in by and depth < 64:
            m = m @ world(by[b.parent], depth + 1)
        out[b.name] = m
        return m

    for b in bones:
        world(b)
    return out


@dataclass
class Model:
    """One `.mesh` of a car, its levels, and which wheel each vertex follows per level."""

    path: str
    mesh: mesh.Mesh
    corner: int | None  # the whole model is one wheel (by its file name)
    place: np.ndarray | None = None  # where it sits on the car (4x4, row vectors): a rim or tyre at its wheel bone


def pieces(pos: np.ndarray, nrm: np.ndarray | None, tri: np.ndarray, mat: np.ndarray,
           uvs: list[np.ndarray | None] | None = None) -> list[Piece]:
    order = np.argsort(mat, kind="stable")
    tri, mat = tri[order], mat[order]
    out: list[Piece] = []
    start = 0
    while start < len(tri):
        end = len(tri)
        if len(np.unique(tri[start:end])) > MAX_PIECE:
            lo, hi = start + 1, end
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if len(np.unique(tri[start:mid])) <= MAX_PIECE:
                    lo = mid
                else:
                    hi = mid
            end = lo if len(np.unique(tri[start:hi])) > MAX_PIECE else hi
        used, local = np.unique(tri[start:end], return_inverse=True)
        m = mat[start:end]
        cuts = np.flatnonzero(np.diff(m)) + 1
        runs = np.split(m, cuts)
        out.append(Piece(pos[used], None if nrm is None else nrm[used], local.reshape(-1, 3).astype(np.uint32),
                         [(int(r[0]), len(r)) for r in runs], [None if u is None else u[used] for u in (uvs or [])]))
        start = end
    return out


def _split(models: list[Model], level: int) -> dict[int | None, list[tuple]]:
    """Level `level` of every model (its nearest if it has fewer), as (positions, normals, faces, face materials
    as (name, file), texture-coordinate sets 0 and 1) per wheel (None = body)."""
    out: dict[int | None, list] = {}
    for md in models:
        lod = md.mesh.lods[min(level, len(md.mesh.lods) - 1)]
        if not len(lod.indices):
            continue
        positions = lod.positions.astype(np.float64)
        normals = lod.normals
        if md.place is not None:
            positions = positions @ md.place[:3, :3] + md.place[3, :3]
            normals = None if normals is None else normals.astype(np.float64) @ md.place[:3, :3]
        fmat = lod.material_of_faces()
        names = [(r.material or "default", r.path.replace("\\", "/")) for r in lod.ranges] or [("default", "")]
        mat_names = [names[k] if k >= 0 else names[0] for k in fmat]
        sets = (lod.uv_sets or [lod.uv]) + [None, None]
        uvs = [sets[0], sets[1]]
        if md.corner is not None:
            out.setdefault(md.corner, []).append((positions, normals, lod.indices, mat_names, uvs))
            continue
        vcorner = np.full(len(lod.positions), -1, dtype=np.int32)
        if lod.bone_of is not None and lod.bones:
            bc = np.array([corner_of(b.name) if corner_of(b.name) is not None else -1 for b in lod.bones], dtype=np.int32)
            ok = (lod.bone_of >= 0) & (lod.bone_of < len(bc))
            vcorner[ok] = bc[lod.bone_of[ok]]
        fc = vcorner[lod.indices[:, 0]]
        for c in np.unique(fc):
            sel = fc == c
            key = None if c < 0 else int(c)
            out.setdefault(key, []).append((positions, normals, lod.indices[sel],
                                            [m for m, s in zip(mat_names, sel) if s], uvs))
    return out


def shape(models: list[Model], *, max_levels: int = 4) -> Shape | None:
    """A car from its models, in the car's axes. None without four wheels found."""
    if not models:
        return None
    finest = _split(models, 0)
    if not all(k in finest for k in range(4)) or None not in finest:
        return None
    centres, radii = [], []
    for k in range(4):
        pts = np.concatenate([p[np.unique(f)] for p, _, f, _, _ in finest[k]])
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        centres.append((lo + hi) / 2)
        radii.append(float((hi[1] - lo[1]) / 2))
    centres = np.array(centres)
    known = [r for r in radii if 0.15 < r < 0.8]
    radii = [r if 0.15 < r < 0.8 else (float(np.mean(known)) if known else 0.33) for r in radii]
    forward = (centres[0] + centres[1]) / 2 - (centres[2] + centres[3]) / 2
    forward[1] = 0
    left = (centres[0] + centres[2]) / 2 - (centres[1] + centres[3]) / 2
    left[1] = 0
    if np.linalg.norm(forward) < 0.5 or np.linalg.norm(left) < 0.5:
        return None
    forward /= np.linalg.norm(forward)
    right = -left / np.linalg.norm(left)
    ground = float(np.mean(centres[:, 1] - np.array(radii)))
    mid = (centres.max(axis=0) + centres.min(axis=0)) / 2
    origin = np.array([mid[0], ground, mid[2]])

    def local(p: np.ndarray) -> np.ndarray:
        d = p - origin
        return np.c_[d @ right, d[:, 1], d @ forward]

    def turn(n: np.ndarray) -> np.ndarray:
        return np.c_[n @ right, n[:, 1], n @ forward]

    levels = max(len(m.mesh.lods) for m in models)
    materials: dict[tuple[str, str], int] = {}
    entries: list[dict] = []
    paths: list[str] = []
    lods: list[Lod] = []
    for level in range(min(levels, max_levels)):
        groups = finest if level == 0 else _split(models, level)
        parts = []
        for wheel in (None, 0, 1, 2, 3):
            items = groups.get(wheel, [])
            if not items:
                continue
            pos, nrm, tri, mat, uv0, uv1, base = [], [], [], [], [], [], 0
            for p, n, f, names, uvs in items:
                used, inv = np.unique(f, return_inverse=True)
                pos.append(local(p[used]))
                nrm.append(turn(n[used].astype(np.float64)) if n is not None else np.zeros((len(used), 3)))
                tri.append(inv.reshape(-1, 3) + base)
                for dst, u in ((uv0, uvs[0]), (uv1, uvs[1])):
                    dst.append(u[used].astype(np.float32) if u is not None else np.zeros((len(used), 2), np.float32))
                for nm in names:
                    if nm not in materials:
                        materials[nm] = len(materials)
                        entries.append(material_entry(nm[0]))
                        paths.append(nm[1])
                mat.append(np.array([materials[nm] for nm in names], dtype=np.int32))
                base += len(used)
            pivot = [0.0, 0.0, 0.0] if wheel is None else [round(float(v), 4) for v in local(centres[wheel:wheel + 1])[0]]
            parts.append(Part("body" if wheel is None else WHEELS[wheel], "body" if wheel is None else "wheel", pivot,
                              pieces(np.concatenate(pos), np.concatenate(nrm), np.concatenate(tri), np.concatenate(mat),
                                     [np.concatenate(uv0), np.concatenate(uv1)]), wheel))
        if any(p.role == "body" for p in parts):
            dist = models[0].mesh.lods[min(level, len(models[0].mesh.lods) - 1)].distance
            lods.append(Lod(parts, float(dist) if dist else None))
    if not lods:
        return None
    wheels = [[round(float(v), 4) for v in [*local(centres[k:k + 1])[0], radii[k]]] for k in range(4)]
    body = np.concatenate([p.positions for part in lods[0].parts if part.role == "body" for p in part.pieces])
    return Shape(lods, entries, wheels, [], float(body[:, 1].max()), float(np.ptp(body[:, 2])), paths)


SUFFIX = ("lf", "rf", "lr", "rr")


def _read(game: Game, path: str) -> mesh.Mesh | None:
    try:
        return mesh.read(game.read(path))
    except (mesh.Unreadable, KeyError):
        return None


def _norm_path(p: str) -> str:
    return p.replace("\\", "/").lower()


REF = re.compile(rb"content[/\\][\x21-\x7e]+?\.(?:rimmesh|compatiblerim)")


def rim_sets(game: Game, car: Car) -> list[str]:
    """The car's rim sets (`.rimmesh`): its own, then those its `.compatiblerim` files name - a car may take its
    rims from another car's folder; the car's `.actor` and `.cardesign` files name those."""
    own = sorted(_norm_path(f) for f in car.item.under(".rimmesh"))
    compatible = sorted(_norm_path(f) for f in car.item.under(".compatiblerim"))
    for f in car.item.files:
        if f.lower().endswith((".actor", ".cardesign")):
            try:
                raw = game.read(f)
            except KeyError:
                continue
            compatible += [_norm_path(m.decode()) for m in REF.findall(raw) if m.lower().endswith(b".compatiblerim")]
    out = list(own)
    for c in dict.fromkeys(compatible):
        try:
            raw = game.read(c)
        except KeyError:
            continue
        out += [_norm_path(m.decode()) for m in REF.findall(raw) if m.lower().endswith(b".rimmesh")]
    return [f for f in dict.fromkeys(out) if f in game.content]


def wheel_parts(game: Game, car: Car) -> tuple[list[str | None], list[str | None]]:
    """The rim model and the tyre model of each wheel (LF, RF, LR, RR), as the car's `skins/*.rimmesh` name them:
    each names a left and a right rim (5, 6; 7 and 8 their blurred copies) and the tyre (9, a `.tyremesh` with
    a `.mesh` beside it). The first rim set (by name) that fits an axle is the one drawn: rims named `_lr`/`_rr`
    go on the rear, and a set named for the front only (most road cars) goes on all four."""
    rims: list[str | None] = [None] * 4
    tyres: list[str | None] = [None] * 4
    sets = []
    for f in rim_sets(game, car):
        try:
            m = Message.parse(game.read(f))
        except (KeyError, Malformed):
            continue
        left, right, tyre = m.str(5), m.str(6), m.str(9)
        sets.append((_norm_path(left), _norm_path(right), _norm_path(tyre)))
    for strict in (True, False):  # a set named for the axle first; else the front set on all four (most road cars)
        for left, right, tyre in sets:
            for k, path in enumerate((left, right, left, right)):
                if not path or rims[k] is not None:
                    continue
                named = re.search(r"_([lr][fr])$", path.rsplit(".", 1)[0])
                if strict and named and named.group(1)[1] != ("f" if k < 2 else "r"):
                    continue
                rims[k] = path
                if tyre:
                    mesh_path = tyre.rsplit(".", 1)[0] + ".mesh"
                    tyres[k] = mesh_path if mesh_path in game.content else None
    return rims, tyres


def car_models(game: Game, car: Car) -> list[Model]:
    """The car's outside: its exterior model, and the rims and tyres at its wheel bones. A car without an
    exterior model (a mod made another way) is all its `.mesh` files but the hidden kinds."""
    exterior = sorted(f for f in car.item.under("_exterior.mesh") if "/parts/" not in f.lower())
    if not exterior:
        out = []
        for f in car.item.under(".mesh"):
            if HIDDEN.search(Path(f).stem):
                continue
            m = _read(game, f)
            if m is not None:
                out.append(Model(f, m, corner_of(Path(f).stem)))
        return out
    body = _read(game, exterior[0])
    if body is None:
        return []
    out = [Model(exterior[0], body, None)]
    bones = bone_world(body.lods[0].bones) if body.lods[0].bones else {}
    by_upper = {k.upper(): v for k, v in bones.items()}
    rims, tyres = wheel_parts(game, car)
    for k, side in enumerate(SUFFIX):
        at = by_upper.get(f"WHEEL_{side.upper()}")
        if at is None:
            continue
        place = np.eye(4)
        place[3, :3] = at[3, :3]  # the rims and tyres face the right way already: only moved
        for path in (rims[k], tyres[k]):
            m = _read(game, path) if path else None
            if m is not None:
                out.append(Model(path, m, k, place))
    return out


# ----------------------------------------------------------------- textures


def dress(game: Game, s: Shape, images: textures.Images, library: materials.Library) -> None:
    """Each material's colour, look and textures from its file: the base colour (a car's layered paint baked into
    one image, its livery and decals at up to CAR_BASE pixels across, lights at twice CAR_SMALL, other parts at
    CAR_SMALL), the normal and roughness/metal maps (`images.maps_px`), cut-outs and glass. Sets `s.images`."""
    used: list[int] = []

    def local(index: int | None) -> int | None:
        if index is None:
            return None
        if index not in used:
            used.append(index)
        return used.index(index)

    for entry, path in zip(s.materials, s.paths):
        if not path:
            continue
        m = library.material(path)
        if m.glass:
            entry["kind"] = "glass"
        if m.colour is not None:
            entry["colour"] = [round(float(c), 4) for c in m.colour[:3]]
        if m.roughness is not None:
            entry["roughness"] = round(m.roughness, 3)
        if m.metallic is not None:
            entry["metallic"] = round(m.metallic, 3)
        big = entry["kind"] in ("paint", "decal") or re.search(r"skin|livery|decal|logo|number", entry["name"], re.I)
        look = images.look(m, textures.CAR_BASE if big else (textures.CAR_SMALL * 2 if entry["kind"] == "light" else textures.CAR_SMALL))
        if look is None:
            if m.alpha == "BLEND":
                entry["alphaMode"] = "BLEND"
                entry.setdefault("alpha", 0.45)
            continue
        entry["colour"] = [round(float(c), 4) for c in look.colour[:3]]
        entry["texture"] = local(look.image)
        if look.normal is not None:
            entry["normalTexture"] = local(look.normal)
        if look.mr is not None:
            entry["mrTexture"] = local(look.mr)
        entry["alphaMode"] = look.alpha
        if look.alpha == "MASK":
            entry["alphaCutoff"] = round(m.cutoff, 3)
        if look.alpha == "BLEND":
            entry["alpha"] = round(look.colour[3], 3)
        if m.double_sided or look.alpha != "OPAQUE":
            entry["doubleSided"] = True
        entry["uvSet"] = 1 if m.uv_set == 1 else 0
    s.images = used


def _image_size(data: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        return im.size


# ----------------------------------------------------------------- the car file (as 3DHeat Assetto Corsa writes it)


def car_blob(s: Shape, *, uvs: bool = True) -> tuple[bytes, list[dict]]:
    data = bytearray()

    def put(raw: bytes, align: int = 2) -> int:
        while len(data) % align:
            data.append(0)
        at = len(data)
        data.extend(raw)
        return at

    textured = {k for k, m in enumerate(s.materials) if "texture" in m}
    second = {k for k in textured if s.materials[k].get("uvSet") == 1}
    lods = []
    for lod in s.lods:
        parts = []
        for part in lod.parts:
            pcs = []
            for p in part.pieces:
                vertex_at = put(np.clip(np.round(p.positions * 1000), -32767, 32767).astype("<i2").tobytes())
                normal_at = -1
                if p.normals is not None and np.any(p.normals):
                    normal_at = put(np.clip(np.round(p.normals * 127), -127, 127).astype("i1").tobytes())
                face_at = put(p.faces.astype("<u2").tobytes())
                piece = {"vertexAt": vertex_at, "vertices": int(len(p.positions)), "normalAt": normal_at,
                         "faceAt": face_at, "faces": int(len(p.faces)), "groups": [list(g) for g in p.groups]}
                if uvs:
                    mats = {g[0] for g in p.groups}
                    uv = p.uvs[0] if p.uvs else None
                    piece["uvAt"] = put(uv.astype("<f4").tobytes(), 4) if (uv is not None and mats & textured) else -1
                    uv2 = p.uvs[1] if len(p.uvs) > 1 else None
                    piece["uv2At"] = put(uv2.astype("<f4").tobytes(), 4) if (uv2 is not None and mats & second) else -1
                pcs.append(piece)
            entry = {"name": part.name, "role": part.role, "pivot": part.pivot, "pieces": pcs}
            if part.wheel is not None:
                entry["wheel"] = part.wheel
            parts.append(entry)
        out = {"parts": parts}
        if lod.distance is not None:
            out["distance"] = lod.distance
        lods.append(out)
    return bytes(data), lods


def pack(cars: list[tuple[Car, Shape]], path: Path, images: list[tuple[bytes, str]] | None = None) -> int:
    """
    The viewer's car file (`.h3dcars`), laid out as 3DHeat Assetto Corsa writes it: `H3DCARS3`, a u32 header
    length, the JSON header, spaces to a 4-byte boundary, each car's data (gzip), then the images (JPEG/PNG as
    they are, each once however many cars use it; a car's `images` give their absolute offsets in the file).
    Without `images` (no textures) the file is version 2 (`H3DCARS2`), as before.
    """
    v3 = images is not None
    blobs, entries = [], []
    for car, s in cars:
        raw, lods = car_blob(s, uvs=v3)
        blob = gzip.compress(raw, compresslevel=6)
        blobs.append(blob)
        brand = car.brand or car.name.split(" ")[0]
        model = car.name[len(brand):].strip() if car.name.lower().startswith(brand.lower()) else car.name
        entries.append({
            "key": car.id, "ordinals": [], "make": brand, "model": model or car.id, "year": car.year(),
            "height": round(s.height, 3), "length": round(s.length, 3), "wheels": s.wheels, "lights": s.lights,
            "materials": s.materials, "lods": lods, "dataAt": 0, "dataBytes": len(blob), "rawBytes": len(raw),
        })
    used = sorted({i for _, s in cars for i in s.images}) if v3 else []
    sizes = {i: _image_size(images[i][0]) for i in used} if v3 else {}

    def header() -> bytes:
        return json.dumps({"format": "heat3d-cars", "version": FORMAT_VERSION if v3 else 2, "game": GAME,
                           "source": f"heat3d-acevo {__version__}", "cars": entries}, separators=(",", ":")).encode()

    for _ in range(6):
        start = 12 + len(header())
        start += -start & 3
        at = start
        for e, b in zip(entries, blobs):
            e["dataAt"] = at
            at += len(b)
        where = {}
        for i in used:
            at += -at & 3
            where[i] = at
            at += len(images[i][0])
        if v3:
            for e, (_, s) in zip(entries, cars):
                e["images"] = [{"at": where[i], "bytes": len(images[i][0]), "mime": images[i][1],
                                "width": sizes[i][0], "height": sizes[i][1]} for i in s.images]
        h = header()
        if 12 + len(h) + (-(12 + len(h)) & 3) == start:
            break
    else:
        raise RuntimeError("the car file's header did not settle")
    out = bytearray((MAGIC if v3 else MAGIC_V2) + struct.pack("<I", len(h)) + h)
    out += b" " * (-len(out) & 3)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(out)
        pos = len(out)
        for b in blobs:
            f.write(b)
            pos += len(b)
        for i in used:
            f.write(b"\0" * (-pos & 3))
            pos += -pos & 3
            assert pos == where[i]
            f.write(images[i][0])
            pos += len(images[i][0])
    return path.stat().st_size


def read_pack(path: Path) -> tuple[dict, list[bytes]]:
    raw = Path(path).read_bytes()
    if raw[:8] not in (MAGIC, MAGIC_V2):
        raise ValueError(f"{path} is not a car file of version 2 or 3")
    (n,) = struct.unpack_from("<I", raw, 8)
    header = json.loads(raw[12:12 + n])
    return header, [gzip.decompress(raw[c["dataAt"]:c["dataAt"] + c["dataBytes"]]) for c in header["cars"]]


#: Images per car above this many bytes: its normal and roughness/metal maps are left out.
CAR_BUDGET = 4_000_000


def build_pack(game: Game, out: Path, *, only: list[str] | None = None, textured: bool = True, log=print) -> dict:
    done: list[tuple[Car, Shape]] = []
    skipped: dict[str, str] = {}
    library = materials.Library(game.read)
    images = textures.Images(game.read, base=textures.CAR_BASE, maps=textures.CAR_MAPS // 2) if textured else None
    for car in all_cars(game):
        if only and car.id not in only:
            continue
        models = car_models(game, car)
        s = shape(models) if models else None
        if s is None:
            why = "no model file" if not models else "no four wheels found in its models"
            skipped[car.id] = why
            log(f"  {car.id}: skipped, {why}")
            continue
        note = ""
        if images is not None:
            dress(game, s, images, library)
            size = sum(len(images.images[i][0]) for i in s.images)
            if size > CAR_BUDGET:
                for e in s.materials:
                    e.pop("normalTexture", None)
                    e.pop("mrTexture", None)
                keep = {e[k] for e in s.materials for k in ("texture",) if k in e}
                s.images = [g for k, g in enumerate(s.images) if k in keep]
                remap = {k: n for n, k in enumerate(sorted(keep))}
                for e in s.materials:
                    if "texture" in e:
                        e["texture"] = remap[e["texture"]]
                size = sum(len(images.images[i][0]) for i in s.images)
            note = f", {len(s.images)} images {size / 1e6:.1f} MB"
            images.forget()
        done.append((car, s))
        log(f"  {car.id}: {len(s.lods)} levels, finest {sum(p.faces for p in s.lods[0].parts):,} triangles{note}")
    size = pack(done, out, images.images if images is not None else None) if done else 0
    if done:
        log(f"wrote {out} ({size} bytes): {len(done)} cars, {len(skipped)} skipped")
    return {"cars": len(done), "skipped": skipped, "bytes": size}
