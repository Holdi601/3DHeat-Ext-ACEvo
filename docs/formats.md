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
| level | 10 | bone indices (4 floats per vertex, the first used) |
| level | 11 | the triangles (packed varints, three per face) |
| level | 12 | a bone (repeated): 1 name, 2 parent's name, 3 local matrix (16 floats) |

Vertices are stored in the model's resting pose, so a level is drawn from its
streams alone; a vertex's bone says which part (a wheel, a door) it moves
with.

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
