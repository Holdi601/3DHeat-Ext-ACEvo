---
title: Formats
nav_order: 3
---

# The game's formats, as this tool reads them

## Packages (`.kspkg`)

The game's content is one package, `content.kspkg`, in the install folder.
Mods come as packages of their own (`Saved Games\ACE\mods\*.kspkg`); the tool
reads the game's package first and the mods' after it, a mod's file standing
in for the game's file of the same path.

A package is its files' bytes one after another, then a file table of fixed
size at the very end: 262,144 entries of 256 bytes (64 MiB) in the current
game, 131,072 (32 MiB) in early builds. The tool tries the known sizes and
takes the one whose entries read back as entries.

| Offset in an entry | Type | Field |
|---|---|---|
| 0x00 | char[224] | the file's path (`content\cars\<id>\...`), NUL-padded |
| 0xE0 | int32 | padding |
| 0xE4 | uint16 | flags: 1 a folder, 0x100 the file's bytes are masked |
| 0xE6 | int16 | the path's length |
| 0xE8 | uint64 | FNV-1 hash of the path |
| 0xF0 | uint64 | the file's size |
| 0xF8 | uint64 | where its bytes start in the package |

The table, and every file flagged so, is XOR-ed with a repeating 8-byte value.
The table is padded with zero bytes to its fixed size, and a zero XOR-ed with
the value is the value itself: the tool reads it off the table's unused last
entry, from the package alone.

## Models (`.mesh`)

One Protocol Buffers message per file, with no schema shipped; the fields the
tool reads:

| Message | Field | Meaning |
|---|---|---|
| file | 2 | format version |
| file | 5 | a level of detail (repeated, finest first) |
| file | 6, 7 | bounds, min and max (x 1, y 2, z 3, floats) |
| level | 3 | the distance the level is drawn from |
| level | 4 | a material range (repeated): 1 material name, 2 first index, 3 index count, 4 material path |
| level | 5, 6, 7 | positions, normals (3 floats each), texture coordinates (2 floats) per vertex |
| level | 14, 15, 16 | texture-coordinate sets 1-3 (2 floats per vertex) |
| level | 10 | bone indices (4 floats per vertex, the first used) |
| level | 11 | the triangles (packed varints, three per face) |
| level | 12 | a bone (repeated): 1 name, 2 parent's name, 3 local matrix (16 floats) |

Vertices are stored in the model's resting pose, so a level is drawn from its
streams alone; a vertex's bone says which part (a wheel, a door) it moves
with.

## Textures (`.texture`, `.texturemips`)

A texture is two files. `<name>.texture` is a small Protocol Buffers header:
1 width, 2 height, 3 mip levels, 4 format, 6 layers (1 a plain picture, 6 a
cube), 13 set to 1 when the pixels are tiled. `<name>.texturemips` holds every
mip level in turn, the largest first.

| Format | Elements | Holds |
|---|---|---|
| 2, 3 | 8-bit RGBA (3 sRGB) | small pictures, displays |
| 5, 6 | 8-bit BGRA (6 sRGB) | decals, lights |
| 12, 13 | BC1 (13 sRGB) | colours, some normal maps |
| 16, 17 | BC3 (17 sRGB) | colours with alpha (foliage) |
| 26 | BC6H (unsigned) | normal maps |
| 27 | BC4 | roughness, occlusion, masks |
| 33, 34 | BC7 (34 sRGB) | colours, masks |
| 35 | BC5 | two-channel normal maps |

In the tiled layout each level is cut into 64 KiB tiles, the tiles of a level
row by row; inside a tile the elements (a 4x4 block of a compressed format,
else a pixel) are plain rows as well, as many across as the standard tile
shape for the element size gives: 64 x 64 for 16-byte blocks, 128 x 64 for
8-byte blocks, 128 x 128 for 4-byte pixels. A level is padded with zeros to
whole tiles across and down, and the small levels are not packed together: a
level smaller than a tile still takes a whole one. Without field 13 the levels
are plain rows, one after the other.

## Materials (`.material`)

One Protocol Buffers message: 1 the shader, 4 the parameters (1 name, 2 a value:
1 a float, 2 { 1 u, 2 v }, 4 { 1 r, 2 g, 3 b, 4 a }), 5 the texture slots
(1 name, 2 { 2 the texture's path }). A material keeps every parameter and slot
it was ever given; switches (`Base_HasBaseColorMap`, `HasNormalMap`, ...) say
which are used. The layered shaders (`UberMaterial`, `UberBiplanarMaterial`,
`DynamicTrack`, `UberVehicleMaterial`, `Fence`, ...) draw a base layer from the
`Base_` slots and parameters (`Base_BaseColorMap`, `Base_NormalMap`,
`Base_RoughnessMap`, `Base_MetalnessMap`, `Base_AmbientOcclusionMap`,
`Base_OpacityMap`, `Base_UVscale`, `Base_UVchannel`), with red, green and blue
layers (`Red_Basecolor`, `Red_BaseColorMap`, ...) blended over it by the
channels of a splat map (`SpatMap`) - on a car this is the paint. The plain
shaders (`Subsurface`, `Grass`, `CrossImpostor`, `TerrainNew`, ...) use
`txDiffuse`, `NormalMap`, `RoughnessMap`, `OpacityMap`. `blendMode` 0 is solid,
1 blended, 2 and 4 cut out by alpha (`a2cCutoff`); `cullMode` 2 draws both
sides. `editor/textures/default_material/...` and `albedo2` are stand-ins for
"no texture".

Most of a track's own materials are copies of a shared one: field 20 names the
parent material, fields 21 (parameters) and 22 (slots) list overrides (1 the
name, 2 1 when the copy's own value is used, 0 for the parent's). Everything
not marked 1 comes from the parent (which may itself be a copy), so a copy whose
slots hold only the placeholders draws its parent's textures. A material whose
base layer still has no texture is drawn with its red layer's texture
(`Red_BaseColorMap`, `Red_UVscale`), else its glow (`Base_EmissiveMap`), else
the room behind a window (`InteriorMapping_Texture`). Meshes in a `physics`
folder are the game's collision surfaces (editor default material) and are not
drawn.

## Scenes (`.scene`)

A track is laid out by scenes, one Protocol Buffers message each: a list of
nodes (field 2), each with a name (1), its type and tags (3: `SMesh`,
`ISMesh`, `Container`, `Spline`, `Zone`, `Start Pos`, `Track Info`, ...), its
transform (4) and the type's payload (50).

| Message | Field | Meaning |
|---|---|---|
| transform | 1, 2, 3 | position, rotation (degrees about x, then y, then z), scale; x 1, y 2, z 3 |
| payload | 100 | a model: 1 its path |
| payload | 105 | many copies of one model (trees, people): 1 its path, 7 { 2 positions, 3 rotations, 4 scales }, three floats per copy |
| payload | 121 | a further scene placed here: 1 its path |
| payload | 108 | a spline: 1 { 3 a point (repeated): 1 its transform } |
| payload | 112 | timing gates: 1000 { 1 a gate (repeated): 1 its four corners } |
| payload | 104 | a start position: 2 its index |
| payload | 111 | the track: 1 { 2 its name, 4 { 1 longitude, 2 latitude } } |

A node's transform places it in the scene that holds it, and a container's
transform places the whole scene it holds, so the world position of a model
is its transforms from the track's main scene down to it, applied in turn
(metres, Y up).

## Cars and tracks

- `content/cars/<car id>/`: a car (its folder name is the id the telemetry
  gives); `common_assets/` and `common_phsx/` hold shared parts and are no
  cars. `meshes/<name>_exterior.mesh` is the car's outside, with bones for
  its body, hubs, wheels and discs; the rims are models of their own placed at
  the wheel bones, and the tyres shared models named by the car's
  `skins/*.rimmesh` (5 and 6 the left and right rim, 9 the tyre) - its own, or
  another car's named by a `.compatiblerim` file its `.actor` names.
  `data/cardata.car` gives the car's name and mass (1 { 1 mass, 2 name }), and
  the game's English names (`uiresources/localization/en.cars.release.loc`)
  its make (`brand_<id>=<name>`).
- `content/tracks/<track id>/<track id>.scene`: a track's main scene. Each
  container in it that places a scene with a centre-line spline is a layout;
  that scene's splines are the layout's centre line, track limits, ideal line
  and (or else the track's own) pit lane. Grids, pit boxes, hot-lap starts and
  timing gates sit in scenes named after the layout they serve
  (`spawnpoints_grid_layout_gp`, `timelines_layout_gp`) or shared by all; the
  tool takes a shared one for a layout when it lies on that layout's centre
  line. Models in a scene named after another layout are left out of a
  layout's course.
- The centre lines start at the start and finish: the gate nearest a centre
  line's start is the finish, the others are the sector lines in order.

A track a mod brings without a scene is one layout: its models as they are.
Cards are the JSON files under an item's folder, if a mod brings any; the tool
takes the name, make, class, year, power, weight and length from the first
that gives them.
