"""A small glTF 2.0 binary writer: named parts, flat colours, metres, Y up."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Part:
    name: str
    positions: np.ndarray  # (n, 3)
    triangles: np.ndarray  # (m, 3)
    colour: tuple[float, float, float, float] = (0.6, 0.6, 0.6, 1.0)


def normals(positions: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    p = positions.astype(np.float64)
    t = triangles.astype(np.int64)
    face = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    out = np.zeros_like(p)
    for k in range(3):
        np.add.at(out, t[:, k], face)
    n = np.linalg.norm(out, axis=1, keepdims=True)
    out = np.divide(out, n, out=np.tile([0.0, 1.0, 0.0], (len(p), 1)), where=n > 0)
    return out.astype(np.float32)


def ribbon(points: np.ndarray, width: float, lift: float = 0.05) -> tuple[np.ndarray, np.ndarray]:
    """A flat strip along a line, for drawing it as a mesh (a line on the ground)."""
    p = np.asarray(points, dtype=np.float64)
    if len(p) < 2:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.uint32)
    fwd = np.gradient(p, axis=0)
    fwd[:, 1] = 0
    n = np.linalg.norm(fwd, axis=1, keepdims=True)
    fwd = np.divide(fwd, n, out=np.zeros_like(fwd), where=n > 0)
    side = np.c_[fwd[:, 2], np.zeros(len(p)), -fwd[:, 0]] * (width / 2)
    up = np.array([0.0, lift, 0.0])
    verts = np.empty((len(p) * 2, 3))
    verts[0::2] = p + side + up
    verts[1::2] = p - side + up
    i = np.arange(len(p) - 1) * 2
    tris = np.r_[np.c_[i, i + 1, i + 2], np.c_[i + 1, i + 3, i + 2]].astype(np.uint32)
    return verts, tris


def write(path: str | Path, parts: list[Part], *, extras: dict | None = None) -> int:
    """Write the parts; returns the bytes written. Empty parts are left out."""
    blob = bytearray()
    views, accessors, meshes, nodes, materials = [], [], [], [], []

    def add(data: bytes, target: int | None) -> int:
        while len(blob) % 4:
            blob.append(0)
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target:
            view["target"] = target
        blob.extend(data)
        views.append(view)
        return len(views) - 1

    for part in parts:
        if len(part.positions) == 0 or len(part.triangles) == 0:
            continue
        pos = np.ascontiguousarray(part.positions, dtype=np.float32)
        tri = np.ascontiguousarray(part.triangles, dtype=np.uint32)
        nor = normals(pos, tri)
        a_pos = len(accessors)
        accessors.append({"bufferView": add(pos.tobytes(), 34962), "componentType": 5126, "count": len(pos), "type": "VEC3",
                          "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()})
        accessors.append({"bufferView": add(nor.tobytes(), 34962), "componentType": 5126, "count": len(nor), "type": "VEC3"})
        accessors.append({"bufferView": add(tri.tobytes(), 34963), "componentType": 5125, "count": tri.size, "type": "SCALAR"})
        materials.append({"name": part.name, "pbrMetallicRoughness": {"baseColorFactor": list(part.colour), "metallicFactor": 0.0, "roughnessFactor": 0.9},
                          "doubleSided": True})
        meshes.append({"name": part.name, "primitives": [{"attributes": {"POSITION": a_pos, "NORMAL": a_pos + 1}, "indices": a_pos + 2,
                                                          "material": len(materials) - 1}]})
        nodes.append({"name": part.name, "mesh": len(meshes) - 1})
    while len(blob) % 4:
        blob.append(0)
    doc = {
        "asset": {"version": "2.0", "generator": "3DHeat Assetto Corsa EVO"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    if extras:
        doc["extras"] = extras
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    out = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(blob))
    out += struct.pack("<II", len(text), 0x4E4F534A) + text
    out += struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(out)
    return len(out)
