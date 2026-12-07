"""A small glTF 2.0 binary writer: named parts, material colours, base-colour, normal and metallic-roughness
textures, metres, Y up."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Part:
    """A run of triangles. Parts of the same name are one node, one primitive each."""

    name: str
    positions: np.ndarray  # (n, 3)
    triangles: np.ndarray  # (m, 3)
    #: RGBA 0-1 as it is seen (sRGB-encoded, like the textures), alpha for BLEND.
    colour: tuple[float, float, float, float] = (0.6, 0.6, 0.6, 1.0)
    #: (n, 2) texture coordinates, with `image` an index into the images given to `write`.
    uvs: np.ndarray | None = None
    image: int | None = None
    #: glTF alphaMode: OPAQUE, MASK (cut out below `cutoff`) or BLEND.
    alpha: str = "OPAQUE"
    cutoff: float = 0.5
    #: (n, 3) unit normals; computed from the faces when None.
    normals: np.ndarray | None = None
    #: The material's name, for a reader to see.
    material: str = ""
    #: Images (indices like `image`, same texture coordinates): a tangent-space normal map (+Y up) and glTF's
    #: metallic-roughness map (R occlusion when `occlusion`, G roughness, B metallic).
    normal_image: int | None = None
    mr_image: int | None = None
    occlusion: bool = False
    #: The material's own roughness and metallic (glTF factors) where it has no map for them.
    roughness: float | None = None
    metallic: float | None = None
    double_sided: bool = True
    #: material.extras.kind ("glass", ...), empty for none.
    kind: str = ""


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


def write(path: str | Path, parts: list[Part], *, extras: dict | None = None,
          images: list[tuple[bytes, str]] | None = None) -> int:
    """
    Write the parts; returns the bytes written. Empty parts are left out.

    Every primitive carries its material's colour as COLOR_0 (as it is seen,
    like a texture's texels), with a white baseColorFactor: an untextured one
    is drawn in it, a textured one draws its texture alone and keeps COLOR_0
    for a far or untextured draw (the viewer's rule; not multiplied).
    `images` are (encoded bytes, mime type), embedded once each.
    """
    blob = bytearray()
    views, accessors, meshes, nodes, materials = [], [], [], [], []
    textures: list[dict] = []
    material_of: dict[tuple, int] = {}
    texture_of: dict[int, int] = {}

    def add(data: bytes, target: int | None) -> int:
        while len(blob) % 4:
            blob.append(0)
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target:
            view["target"] = target
        blob.extend(data)
        views.append(view)
        return len(views) - 1

    def texture(image: int) -> int:
        if image not in texture_of:
            textures.append({"source": image, "sampler": 0})
            texture_of[image] = len(textures) - 1
        return texture_of[image]

    def material(part: Part) -> int:
        textured = part.image is not None and images is not None
        key = (part.image, part.alpha, round(part.cutoff, 3), tuple(round(c, 4) for c in part.colour) if not textured else None,
               part.material if textured else part.name, part.normal_image, part.mr_image, part.occlusion, part.roughness,
               part.metallic, part.double_sided, part.kind)
        if key in material_of:
            return material_of[key]
        pbr: dict = {"metallicFactor": 0.0 if part.metallic is None else float(part.metallic),
                     "roughnessFactor": 0.9 if part.roughness is None else float(part.roughness)}
        # The colour is COLOR_0's (a white factor keeps factor x COLOR_0 that colour); alpha for BLEND.
        pbr["baseColorFactor"] = [1.0, 1.0, 1.0, float(part.colour[3]) if part.alpha == "BLEND" else 1.0]
        m: dict = {"name": part.material or part.name, "pbrMetallicRoughness": pbr, "doubleSided": bool(part.double_sided)}
        if textured:
            pbr["baseColorTexture"] = {"index": texture(part.image)}
            if part.normal_image is not None:
                m["normalTexture"] = {"index": texture(part.normal_image), "texCoord": 0, "scale": 1.0}
            if part.mr_image is not None:
                pbr["metallicRoughnessTexture"] = {"index": texture(part.mr_image)}
                pbr["metallicFactor"] = pbr["roughnessFactor"] = 1.0
                if part.occlusion:
                    m["occlusionTexture"] = {"index": texture(part.mr_image)}
        if part.kind:
            m["extras"] = {"kind": part.kind}
        if part.alpha == "MASK":
            m.update(alphaMode="MASK", alphaCutoff=float(part.cutoff))
        elif part.alpha == "BLEND":
            m["alphaMode"] = "BLEND"
        materials.append(m)
        material_of[key] = len(materials) - 1
        return material_of[key]

    by_name: dict[str, list[dict]] = {}
    order: list[str] = []
    for part in parts:
        if len(part.positions) == 0 or len(part.triangles) == 0:
            continue
        pos = np.ascontiguousarray(part.positions, dtype=np.float32)
        tri = np.ascontiguousarray(part.triangles, dtype=np.uint32)
        nor = part.normals if part.normals is not None and len(part.normals) == len(pos) and np.isfinite(part.normals).all() \
            else normals(pos, tri)
        nor = np.ascontiguousarray(nor, dtype=np.float32)
        a_pos = len(accessors)
        accessors.append({"bufferView": add(pos.tobytes(), 34962), "componentType": 5126, "count": len(pos), "type": "VEC3",
                          "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()})
        # Normals as signed bytes, four to a vertex (KHR_mesh_quantization): a quarter of the floats' size.
        packed = np.zeros((len(nor), 4), dtype=np.int8)
        packed[:, :3] = np.clip(np.round(nor * 127.0), -127, 127)
        accessors.append({"bufferView": add(packed.tobytes(), 34962), "byteOffset": 0, "componentType": 5120, "normalized": True,
                          "count": len(nor), "type": "VEC3"})
        views[-1]["byteStride"] = 4
        accessors.append({"bufferView": add(tri.tobytes(), 34963), "componentType": 5125, "count": tri.size, "type": "SCALAR"})
        attributes = {"POSITION": a_pos, "NORMAL": a_pos + 1}
        # The material's colour per vertex: what an untextured (or far) draw shows.
        rgba = np.clip(np.round(np.asarray(part.colour, dtype=np.float64) * 255), 0, 255).astype(np.uint8)
        colours = np.ascontiguousarray(np.tile(rgba, (len(pos), 1)))
        accessors.append({"bufferView": add(colours.tobytes(), 34962), "componentType": 5121, "normalized": True,
                          "count": len(pos), "type": "VEC4"})
        attributes["COLOR_0"] = len(accessors) - 1
        if part.image is not None and part.uvs is not None and images is not None:
            uv = np.ascontiguousarray(part.uvs, dtype=np.float32)
            accessors.append({"bufferView": add(uv.tobytes(), 34962), "componentType": 5126, "count": len(uv), "type": "VEC2"})
            attributes["TEXCOORD_0"] = len(accessors) - 1
        else:
            part = Part(part.name, part.positions, part.triangles, part.colour, alpha="OPAQUE" if part.alpha == "MASK" else part.alpha,
                        material=part.material, roughness=part.roughness, metallic=part.metallic,
                        double_sided=part.double_sided, kind=part.kind)
        if part.name not in by_name:
            by_name[part.name] = []
            order.append(part.name)
        by_name[part.name].append({"attributes": attributes, "indices": a_pos + 2, "material": material(part)})
    for name in order:
        meshes.append({"name": name, "primitives": by_name[name]})
        nodes.append({"name": name, "mesh": len(meshes) - 1})
    used_images = sorted(texture_of)
    image_index = {i: k for k, i in enumerate(used_images)}
    for t in textures:
        t["source"] = image_index[t["source"]]
    image_docs = []
    for i in used_images:
        data, mime = images[i]  # type: ignore[index]
        image_docs.append({"bufferView": add(data, None), "mimeType": mime})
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
    doc["extensionsUsed"] = ["KHR_mesh_quantization"]
    doc["extensionsRequired"] = ["KHR_mesh_quantization"]
    if textures:
        doc["textures"] = textures
        doc["images"] = image_docs
        doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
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
