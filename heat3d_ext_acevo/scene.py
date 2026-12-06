"""
Assetto Corsa EVO scenes (`.scene`): one protobuf message, a flat list of nodes.

    Scene      1 the tags used (repeated)   2 Node (repeated)
    Node       1 name   2 (enabled)   3 type and tags (repeated: "SMesh", "ISMesh", "Container", "Spline",
               "Zone", "Start Pos", ..., then tags)   4 Transform   13 bounds   50 the type's payload
    Transform  1 position (x 1, y 2, z 3)   2 rotation (Euler angles in degrees, x 1, y 2, z 3)   3 scale
    payload    100 a mesh: 1 its path                       (SMesh)
               121 another scene placed here: 1 its path    (Container)
               108 a spline: 1 { 3 points: 1 Transform }    (Spline)
               105 instances of one mesh: 1 its path, 7 { 2 positions, 3 rotations, 4 scales:
                   packed floats, three per instance }       (ISMesh: trees, people)
               111 1 { 2 the track's name, 4 { 1 longitude, 2 latitude } }   (Track Info)
               112 timing gates: 1000 { 1 gate: 1 corners (Transform, repeated) }   (Zone)

A node's transform places its mesh, or the nodes of the scene it contains, in
its parent scene (metres, Y up; the vertex is turned by the rotation, then
scaled and moved: scale, rotate, translate). The rotation's order: see EULER.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .protobuf import Malformed, Message

#: The order the three angles turn a point in (the first letter first). Measured on the game's tracks: with
#: "xyz" the grid slots of rotated grid containers land 3-4 m (half a grid row) from the centre line; the other
#: orders put them 8-70 m away.
EULER = "xyz"


def _vec(m: Message | None, default: float = 0.0) -> np.ndarray:
    if m is None:
        return np.full(3, default)
    return np.array([m.float(1, default) if m.has(1) else default, m.float(2, default) if m.has(2) else default,
                     m.float(3, default) if m.has(3) else default])


def rotation(deg: np.ndarray, order: str = EULER) -> np.ndarray:
    """A 3x3 matrix for row vectors (p' = p @ R) turning about the axes in `order`, the first applied first."""
    out = np.eye(3)
    for axis in order:
        a = math.radians(float(deg["xyz".index(axis)]))
        c, s = math.cos(a), math.sin(a)
        if axis == "x":
            r = np.array([[1, 0, 0], [0, c, s], [0, -s, c]])
        elif axis == "y":
            r = np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])
        else:
            r = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
        out = out @ r
    return out


def matrix(t: Message | None, order: str = EULER) -> np.ndarray:
    """A node's transform as a 4x4 matrix for row vectors (translation in the last row)."""
    m = np.eye(4)
    if t is None:
        return m
    pos = _vec(t.msg(1))
    rot = _vec(t.msg(2))
    scale = _vec(t.msg(3), 1.0)
    m[:3, :3] = np.diag(scale) @ rotation(rot, order)
    m[3, :3] = pos
    return m


def apply(m: np.ndarray, p: np.ndarray) -> np.ndarray:
    return np.asarray(p, dtype=np.float64) @ m[:3, :3] + m[3, :3]


@dataclass
class Node:
    name: str
    type: str
    tags: list[str]
    world: np.ndarray  # 4x4, row vectors
    payload: Message | None
    scene: str  # the scene file it is in
    chain: tuple[str, ...] = ()  # the scene files from the track's own down to this one

    @property
    def instanced(self) -> str | None:
        """An instanced mesh's path."""
        m = self.payload.msg(105) if self.payload else None
        return m.str(1) or None if m else None

    def instances(self) -> tuple[str, list[np.ndarray]] | None:
        """An instanced mesh's path and each instance's world matrix."""
        m = self.payload.msg(105) if self.payload else None
        if m is None or not m.str(1):
            return None
        inst = m.msg(7)
        if inst is None:
            return m.str(1), [self.world]

        def floats(k):
            raw = inst.first(k)
            return np.frombuffer(raw, dtype="<f4").reshape(-1, 3) if isinstance(raw, bytes) and len(raw) % 12 == 0 else None

        pos, rot, scale = floats(2), floats(3), floats(4)
        if pos is None:
            return m.str(1), []
        out = []
        for i in range(len(pos)):
            t = np.eye(4)
            r = rotation(rot[i]) if rot is not None and i < len(rot) else np.eye(3)
            s = np.diag(scale[i]) if scale is not None and i < len(scale) else np.eye(3)
            t[:3, :3] = s @ r
            t[3, :3] = pos[i]
            out.append(t @ self.world)
        return m.str(1), out

    def track_info(self) -> dict:
        """A Track Info node's name and place."""
        m = self.payload.msg(111) if self.payload else None
        one = m.msg(1) if m else None
        if one is None:
            return {}
        out: dict = {}
        if one.str(2):
            out["name"] = one.str(2)
        geo = one.msg(4)
        if geo is not None and geo.has(1) and geo.has(2):
            out["longitude"], out["latitude"] = geo.float(1), geo.float(2)
        return out

    @property
    def mesh(self) -> str | None:
        m = self.payload.msg(100) if self.payload else None
        return m.str(1) or None if m else None

    @property
    def contains(self) -> str | None:
        m = self.payload.msg(121) if self.payload else None
        return m.str(1) or None if m else None

    def spline(self) -> np.ndarray | None:
        """A spline's points in the world, (n, 3)."""
        s = self.payload.msg(108) if self.payload else None
        one = s.msg(1) if s else None
        if one is None:
            return None
        pts = [_vec(p.msg(1)) for p in (q.msg(1) for q in one.msgs(3)) if p is not None]
        return apply(self.world, np.array(pts)) if pts else None

    def gates(self) -> list[np.ndarray]:
        """A timing zone's gates, each its corner points in the world, (k, 3)."""
        z = self.payload.msg(112) if self.payload else None
        g = z.msg(1000) if z else None
        if g is None:
            return []
        out = []
        for gate in g.msgs(1):
            pts = [_vec(c.msg(1)) for c in gate.msgs(1)]
            if pts:
                out.append(apply(self.world, np.array(pts)))
        return out

    @property
    def position(self) -> np.ndarray:
        return self.world[3, :3].copy()


def read(data: bytes) -> list[tuple[str, str, list[str], Message | None, Message | None]]:
    """A scene's nodes as (name, type, tags, transform, payload)."""
    try:
        top = Message.parse(data)
    except Malformed:
        return []
    out = []
    for raw in top.all(2):
        if not isinstance(raw, bytes):
            continue
        try:
            n = Message.parse(raw)
        except Malformed:
            continue
        kinds = [v.decode("utf-8", "replace") for v in n.all(3) if isinstance(v, bytes)]
        p = n.first(50)
        try:
            payload = Message.parse(p) if isinstance(p, bytes) else None
        except Malformed:
            payload = None
        out.append((n.str(1), kinds[0] if kinds else "", kinds[1:], n.msg(4), payload))
    return out


@dataclass
class Walk:
    nodes: list[Node] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def walk(read_file, path: str, *, world: np.ndarray | None = None, order: str = EULER, skip=None,
         depth: int = 0, out: Walk | None = None, chain: tuple[str, ...] = ()) -> Walk:
    """Every node of a scene and of the scenes its containers place, in the world. `read_file(path)` gives a
    file's bytes (or raises KeyError); `skip(name, path)` leaves a contained scene out. A scene placed several
    times (a cone, a gantry) is walked at each place."""
    out = out or Walk()
    key = path.replace("\\", "/").lower()
    if depth > 8 or key in {c.replace("\\", "/").lower() for c in chain}:
        return out  # a scene placed inside itself
    try:
        data = read_file(path)
    except KeyError:
        out.missing.append(path)
        return out
    base = np.eye(4) if world is None else world
    chain = chain + (path,)
    for name, kind, tags, t, payload in read(data):
        w = matrix(t, order) @ base
        node = Node(name, kind, tags, w, payload, path, chain)
        out.nodes.append(node)
        inner = node.contains
        if inner and not (skip and skip(name, inner)):
            walk(read_file, inner, world=w, order=order, skip=skip, depth=depth + 1, out=out, chain=chain)
    return out


# ------------------------------------------------------------------ writing (the tests' made-up scenes)


def encode(nodes: list[dict]) -> bytes:
    """A `.scene` from dicts: name, type, tags, position, rotation (degrees), scale, and one of mesh / contains /
    spline (points) / instances (positions, with mesh_path) / payload (the payload's bytes) / gates (list of corner
    lists)."""
    from .protobuf import f_bytes, f_float, f_str, f_varint

    def vec(num, v):
        return f_bytes(num, b"".join(f_float(k + 1, float(x)) for k, x in enumerate(v) if x))

    def transform(pos=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1)):
        return vec(1, pos) + vec(2, rot) + vec(3, scale)

    out = b""
    for n in nodes:
        body = f_str(1, n["name"]) + f_varint(2, 1) + f_str(3, n["type"])
        for t in n.get("tags", []):
            body += f_str(3, t)
        body += f_bytes(4, transform(n.get("position", (0, 0, 0)), n.get("rotation", (0, 0, 0)), n.get("scale", (1, 1, 1))))
        if "mesh" in n:
            payload = f_bytes(100, f_str(1, n["mesh"]))
        elif "contains" in n:
            payload = f_bytes(121, f_str(1, n["contains"]))
        elif "spline" in n:
            pts = b"".join(f_bytes(3, f_bytes(1, transform(p))) for p in n["spline"])
            payload = f_bytes(108, f_bytes(1, pts))
        elif "instances" in n:
            pos = np.asarray(n["instances"], dtype="<f4").reshape(-1, 3)
            inst = f_bytes(2, pos.tobytes()) + f_bytes(3, np.zeros_like(pos).tobytes()) + f_bytes(4, np.ones_like(pos).tobytes())
            payload = f_bytes(105, f_str(1, n["mesh_path"]) + f_bytes(7, inst))
        elif "payload" in n:
            payload = n["payload"]
        elif "gates" in n:
            gates = b"".join(f_bytes(1, b"".join(f_bytes(1, transform(c)) for c in g)) for g in n["gates"])
            payload = f_bytes(112, f_bytes(1000, gates))
        else:
            payload = b""
        body += f_bytes(50, payload)
        out += f_bytes(2, body)
    return out
