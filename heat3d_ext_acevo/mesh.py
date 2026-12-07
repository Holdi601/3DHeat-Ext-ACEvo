"""
Assetto Corsa EVO models (`.mesh`): one protobuf message per file.

    MeshFile   2 format version   3 (unknown)   5 Lod, repeated (finest first)   6/7 bounds min/max (Vec3)
    Lod        1 enabled          3 distance the level is drawn from (float)
               4 MaterialRange, repeated: 1 material name, 2 first index, 3 index count, 4 material path
               5 positions (packed float32 x3)   6 normals (x3)   7 uv (x2)   8 tangents (x4)
               9 bone weights (x4)   10 bone indices (float32 x4, the first used)
               11 triangles (packed varints, three per face)
               12 Bone, repeated: 1 name, 2 parent's name, 3 local matrix (16 floats, fields 1-16, row-major)
               13 (per-vertex extra x4)   14-16 more uv sets   17/18 the level's bounds
    Vec3       1 x  2 y  3 z

Vertices are stored in the model's resting pose, so a level is drawn from its
streams alone; the bones say which vertices move with which part (a wheel, a
door), by the bone index of each vertex.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .protobuf import Malformed, Message, packed_varints


#: The fields of the texture-coordinate sets 0-3.
UV_FIELDS = (7, 14, 15, 16)


class Unreadable(ValueError):
    """Not an EVO model file."""


@dataclass
class Range:
    material: str
    start: int  # first index (into the flat index list)
    count: int  # indices
    path: str = ""


@dataclass
class Bone:
    name: str
    parent: str
    matrix: np.ndarray  # 4x4, row-major, translation in the last row


@dataclass
class Lod:
    positions: np.ndarray  # (n, 3) float32
    normals: np.ndarray | None
    uv: np.ndarray | None
    bone_of: np.ndarray | None  # (n,) int: the bone each vertex follows
    indices: np.ndarray  # (m, 3) uint32
    ranges: list[Range] = field(default_factory=list)
    bones: list[Bone] = field(default_factory=list)
    distance: float = 0.0
    uv_sets: list[np.ndarray | None] = field(default_factory=list)  # sets 0-3 (fields 7, 14, 15, 16)

    def faces_of(self, rng: Range) -> np.ndarray:
        return self.indices.reshape(-1)[rng.start:rng.start + rng.count].reshape(-1, 3)

    def material_of_faces(self) -> np.ndarray:
        """Each face's range number (-1 where no range covers it)."""
        out = np.full(len(self.indices), -1, dtype=np.int32)
        for k, r in enumerate(self.ranges):
            out[r.start // 3:(r.start + r.count) // 3] = k
        return out


@dataclass
class Mesh:
    lods: list[Lod]
    lo: tuple[float, float, float] | None = None
    hi: tuple[float, float, float] | None = None
    version: int = 0


def _vec3(m: Message | None) -> tuple[float, float, float] | None:
    return None if m is None else (m.float(1), m.float(2), m.float(3))


def _floats(m: Message, num: int, width: int) -> np.ndarray | None:
    raw = m.first(num)
    if not isinstance(raw, bytes) or not raw or len(raw) % (4 * width):
        return None
    return np.frombuffer(raw, dtype="<f4").reshape(-1, width)


def _matrix(m: Message | None) -> np.ndarray:
    out = np.zeros(16, dtype=np.float64)
    if m is not None:
        for k in range(16):
            out[k] = m.float(k + 1)
    return out.reshape(4, 4)


def read_lod(m: Message) -> Lod:
    pos = _floats(m, 5, 3)
    if pos is None:
        raise Unreadable("a level of detail without positions")
    n = len(pos)
    raw_idx = m.first(11)
    idx = np.asarray(packed_varints(raw_idx) if isinstance(raw_idx, bytes) else [], dtype=np.uint32)
    if len(idx) % 3 or (len(idx) and idx.max() >= n):
        raise Unreadable(f"{len(idx)} indices into {n} vertices do not make triangles")
    nrm = _floats(m, 6, 3)
    uv = _floats(m, 7, 2)
    sets = [uv] + [_floats(m, k, 2) for k in UV_FIELDS[1:]]
    bi = _floats(m, 10, 4)
    ranges = [Range(r.str(1), r.int(2), r.int(3), r.str(4)) for r in m.msgs(4)]
    bones = [Bone(b.str(1), b.str(2), _matrix(b.msg(3))) for b in m.msgs(12)]
    return Lod(
        positions=pos.astype(np.float32),
        normals=nrm if nrm is not None and len(nrm) == n else None,
        uv=uv if uv is not None and len(uv) == n else None,
        bone_of=bi[:, 0].astype(np.int32) if bi is not None and len(bi) == n else None,
        indices=idx.reshape(-1, 3),
        ranges=ranges,
        bones=bones,
        distance=m.float(3),
        uv_sets=[s if s is not None and len(s) == n else None for s in sets],
    )


def read(data: bytes) -> Mesh:
    try:
        top = Message.parse(data)
    except Malformed as e:
        raise Unreadable(f"not a protobuf message ({e})") from None
    lods = []
    for raw in top.all(5):
        if not isinstance(raw, bytes):
            raise Unreadable("field 5 is not a level of detail")
        try:
            lods.append(read_lod(Message.parse(raw)))
        except Malformed as e:
            raise Unreadable(f"a level of detail is not a message ({e})") from None
    if not lods:
        raise Unreadable("no level of detail")
    return Mesh(lods, _vec3(top.msg(6)), _vec3(top.msg(7)), top.int(2))


# ------------------------------------------------------------------ writing (the tests' made-up models)


def encode(lods: list[dict]) -> bytes:
    """A `.mesh` from dicts: positions (n,3), indices (m,3), optional normals, uvs [set 0, set 1, ...] (n,2),
    ranges [(name, start, count[, material path])], bones [(name, parent, 4x4)], bone_of (n,)."""
    from .protobuf import f_bytes, f_float, f_str, f_varint, enc_varint

    def vec3(num, v):
        return f_bytes(num, f_float(1, v[0]) + f_float(2, v[1]) + f_float(3, v[2]))

    out = f_varint(2, 1) + f_varint(3, 1)
    lo = np.min([np.min(np.asarray(l["positions"]), axis=0) for l in lods], axis=0)
    hi = np.max([np.max(np.asarray(l["positions"]), axis=0) for l in lods], axis=0)
    for l in lods:
        pos = np.asarray(l["positions"], dtype="<f4")
        body = f_varint(1, 1)
        if l.get("distance"):
            body += f_float(3, l["distance"])
        for name, start, count, *path in l.get("ranges", []):
            where = path[0] if path else f"content/x/materials/{name}.material"
            r = f_str(1, name) + (f_varint(2, start) if start else b"") + f_varint(3, count) + f_str(4, where)
            body += f_bytes(4, r)
        body += f_bytes(5, pos.tobytes())
        if l.get("normals") is not None:
            body += f_bytes(6, np.asarray(l["normals"], dtype="<f4").tobytes())
        for k, uv in enumerate(l.get("uvs", [])):
            if uv is not None:
                body += f_bytes(UV_FIELDS[k], np.asarray(uv, dtype="<f4").tobytes())
        if l.get("bone_of") is not None:
            bi = np.zeros((len(pos), 4), dtype="<f4")
            bi[:, 0] = l["bone_of"]
            body += f_bytes(10, bi.tobytes())
        body += f_bytes(11, b"".join(enc_varint(int(v)) for v in np.asarray(l["indices"]).reshape(-1)))
        for name, parent, mat in l.get("bones", []):
            mm = b"".join(f_float(k + 1, float(v)) for k, v in enumerate(np.asarray(mat).reshape(-1)) if v)
            body += f_bytes(12, f_str(1, name) + (f_str(2, parent) if parent else b"") + f_bytes(3, mm))
        out += f_bytes(5, body)
    out += vec3(6, lo) + vec3(7, hi)
    return out
