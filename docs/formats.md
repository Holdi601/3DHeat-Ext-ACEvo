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
size at the very end: 131,072 entries of 256 bytes (32 MiB).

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

## Cars and tracks

- `content/cars/<car id>/`: a car (its folder name is the id the telemetry
  gives); `content/cars/common_assets/` holds shared parts and is no car.
- `content/tracks/<track id>/`: a track; folders named `layout...` inside it
  are its layouts, each with its card and any models of its own.

Cards are the JSON files under an item's folder; the tool takes the name,
make, class, year, power, weight and length from the first that gives them.
