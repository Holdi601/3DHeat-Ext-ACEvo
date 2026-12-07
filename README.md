# 3DHeat Assetto Corsa EVO: tracks and cars for 3DHeat

**What is it?** This tool reads Assetto Corsa EVO from your own install and
gives the [3DHeat](https://github.com/Holdi601/3DHeat) viewer what it needs to
show your driving on the real track:

- every **track layout** as a 3D course: the road, kerbs, grass, sand and
  barriers, buildings, stands and trees, each surface with its own textures as
  the game draws it (base colour, cut-out foliage and fences, glass, normal and
  roughness/metal maps), its ideal line, pit lane, track limits, grid, pit boxes and timing gates, the
  game's tracks and mod tracks alike;
- a **car file** with every car in its own shape at its true size, the wheels
  apart, in its default paint with its decals, lights, rims and tyres textured,
  for the Race tab;
- the **catalogue**: each car's card (name, make and weight; class, year and
  power where a card gives them), each track's layouts and lengths.

Your laps come from the game's telemetry, recorded by
[3DHeat GameCapture](https://github.com/Holdi601/3DHeat-GameCapture)
(`python -m heat3d_capture telemetry --game acevo -o laps`).

**Why would I use it?** To analyse your AC EVO laps on the real track -
braking points, lines and corners in 3D, your car against the others.

**Example:** `heat3d-acevo-maps course my_session.json` -> `<track>__<layout>.glb`
and `<track>__<layout>.course.json`, in the game's own coordinates: they drop
into the viewer under the laps.

**Documentation:** [holdi601.github.io/3DHeat-Ext-ACEvo](https://holdi601.github.io/3DHeat-Ext-ACEvo/)
(English), with the [command reference](https://holdi601.github.io/3DHeat-Ext-ACEvo/cli-reference.html).

Each game reader of 3DHeat is its own small project with its own licence file,
releases and issue tracker, so it can be installed, updated, maintained - or
withdrawn on a rights holder's request - on its own.

Everything it writes stays on your machine.

## In 3DHeat

Install it from the Games page of 3DHeat: 3DHeat installs it and runs it for
you. The manifest [`plugin.json`](plugin.json) in this repository, also beside
the program in every release, tells 3DHeat what the tool does, which games it
is for and how to call it.

## The standalone program

Release builds (Windows, Linux) need no Python: unpack and start
`heat3d-acevo`. Without arguments it opens a window that walks through four
steps (find the game, choose, work, done) in the 3DHeat look, dark or light;
on Windows it opens only its window, with no console window, and
`heat3d-acevo-cli.cmd` beside it makes a terminal wait for it and pass on its
exit code.

`heat3d-acevo status --json` lists every track layout as `new`, `changed`,
`outdated` or `current` against what was exported before (mod tracks
installed later show up as `new`); `extract --new` exports those,
`extract content:cars` writes the car file and `extract content:catalog` the
catalogue, all into the levels folder (`$HEAT3D_LEVELS/assetto-corsa-evo`).
The 3DHeat viewer's extractor manager drives it the same way.

## Quick start with Python

You need: Windows (or Linux with Steam), [Python](https://www.python.org/downloads/)
3.10 or later, and Assetto Corsa EVO installed. No Git is needed.

1. Install the tool:

   ```bash
   python -m pip install https://github.com/Holdi601/3DHeat-Ext-ACEvo/archive/refs/tags/v0.1.0.zip
   ```

2. Check that the game is found, and list its tracks (a game outside the
   Steam libraries needs `--install "<game folder>"`):

   ```bash
   heat3d-acevo-maps games
   heat3d-acevo-maps tracks
   ```

3. Record a session with GameCapture (`--game acevo`), then export its track
   and the car file:

   ```bash
   heat3d-acevo-maps course laps\<date>_acevo_session.json
   heat3d-acevo-maps cars -o assetto-corsa-evo.h3dcars
   ```

4. In the [3DHeat viewer](https://github.com/Holdi601/3DHeat#quick-start):
   **Map and background -> 3D model...** and pick the `.glb`; the **Race
   analysis** tab, **Load lap files...** and pick the session file (and the
   `.h3dcars` file once, for the cars' shapes).

## Commands

| Command | Does |
|---|---|
| `games [--json]` | where the game is, its packages, mods and counts |
| `tracks [--json]` | every track and layout, the game's and mods', with name, length and origin |
| `course <lap or session file \| track[@layout]>` | one layout as a course: `<track>__<layout>.glb` and `.course.json` |
| `cars [-o file.h3dcars] [--only ID...] [--no-textures]` | every car's shape and textures in one car file |
| `catalogue [--json] [-o file]` | the cars' cards and the tracks' layouts |
| `files [TEXT] [--json]` | the files in the game's packages, with sizes and which package |
| `convert <replay>` | replays: not readable yet; exits 2 and says so |

`course` options: `-o FOLDER` (default `$HEAT3D_LEVELS/assetto-corsa-evo/courses`,
else here), `--no-scenery` (only road, kerbs, grass, sand and barriers),
`--no-trees`, `--no-colours` (one colour per kind of surface), `--no-textures`
(each surface in its material's colour only), `--no-maps` (base-colour images
only, no normal or roughness/metal maps), `--detail-budget N` (a ceiling on the
scenery's triangles).
Every command takes `--install FOLDER` and `--no-mods`.

Exit status: 0 done; 1 reading or writing failed; 2 nothing found (no
install, no such track; the message says which).

## What comes out

**The course** (`.glb`, metres, Y up, the game's own world coordinates - the
frame of the telemetry, so a lap lies on it without a transform): each model
where the track's scenes place it, one part per kind of surface by the
models' materials and names: `ground:road`, `ground:kerbs`, `ground:terrain`,
`ground:sand`, `structure:barriers`, `structure:objects` (buildings, stands,
signs) and `structure:trees` (the instanced trees at their coarsest level, every
k-th copy beyond a million triangles); one primitive per material (course
format 3) with its base-colour texture (at most 512 pixels across, JPEG, PNG
where its alpha cuts the surface out), `TEXCOORD_0` (the mesh's texture
coordinates times the material's scale), its normal map (glTF convention) and
metallic-roughness map (R occlusion, G roughness, B metallic; at most 256
pixels across), each image once however many materials use it; foliage, nets,
fences and painted lines cut out (`MASK`), glass blended (`BLEND`), both sides
where the game draws both. Every primitive also carries its material's colour
as `COLOR_0` (the texture's average, else its `ksBaseColor`) with a white
`baseColorFactor`, for a far or untextured draw; a texture that cannot be read
leaves its surface in that colour (counted as `unreadableTextures` in the
card). The red, green and blue detail layers the game blends over a surface's
base layer are not drawn. The ideal line (`line:racing`), the pit
lane (`line:pit`) and the timing gates (`marker:start-finish`,
`marker:sector N`) drawn on the ground. Collision, shadow and camera models, invisible
walls (`physics` materials), occluders and other layouts' barriers are left out; barriers and buildings come from their
next level of detail.

**The course's card** (`.course.json`, `heat3d-acevo-track`): the track and
layout, the name, length (the centre line's), place (latitude, longitude) and
origin (the game or a mod's package); the lines `racingLine`, `centreLine`,
`limitsLeft`, `limitsRight` and `pitLane` (x, y, z and distance per point);
`grid`, `pits` and `hotlapStart` positions; `timing`, the gates (left and
right end, distance along the centre line, the finish first); and the
triangles per part.

**The car file** (`.h3dcars`, version 3, `H3DCARS3`, as 3DHeat Assetto Corsa
writes it): per car its folder name (the id the telemetry names it by), make,
model, year, length, height, its four wheels and up to four levels of detail,
each the body and the wheels apart with their materials: the car's exterior
model, its rims and tyres at its wheel bones. Interior, driver, belts, nets,
collision and shadow models and optional parts are left out. Each material has
its colour as seen (`colour`) and, where the game gives one, its image
(`texture`, `normalTexture`, `mrTexture` into the car's `images`), `alphaMode`
(decals and grilles `MASK`, glass `BLEND`), `doubleSided`, `roughness` and
`metallic`; the default paint is baked from the game's layered paint (a splat
map choosing between the base colour and three paint colours) into one image of
up to 1024 pixels, the livery and decals up to 1024, lights 512, other parts
256, normal and roughness/metal maps 256 (left out when a car's images would
pass about 4 MB). Pieces with a textured material carry their texture
coordinates (`uvAt`, float32 u, v, 4-byte aligned in the car's data); the
images (JPEG, PNG where alpha is used) follow the cars' data in the file, each
once, at the absolute offsets the cars' `images` give. `--no-textures` writes
version 2 as before.

## Where the game keeps its content

The game's content is one package, `content.kspkg`, in the install folder;
mods come as packages of their own in `Saved Games\ACE\mods`. A package holds
its files one after another and a file table at its end; the table and most
files are masked with a short repeating value, which the tool reads off the
table's own unused space - from the package alone. Models (`.mesh`) are
Protocol Buffers messages with their levels of detail, vertex streams,
material ranges and a bone tree; scenes (`.scene`) place the models, splines,
start positions and timing gates of a track. Details: [Formats](https://holdi601.github.io/3DHeat-Ext-ACEvo/formats.html).

## Terms

3DHeat Assetto Corsa EVO is not affiliated with or endorsed by the makers or
publishers of Assetto Corsa EVO. Assetto Corsa EVO and related names and
trademarks belong to their owners. Nothing of the game is in this repository
or downloaded by it; what the tool makes comes out of your own install and
stays on your machine.

Rights holders: open an issue at
[github.com/Holdi601/3DHeat-Ext-ACEvo/issues](https://github.com/Holdi601/3DHeat-Ext-ACEvo/issues)
- we respond quickly and remove anything on request.

## Tests

```bash
python -m pip install -e .[test]
python -m pytest
```

On made-up data only: packages, models, scenes and car data built the way the
game lays them out.

## Licence

MIT ([`LICENSE`](LICENSE)). Third-party software it uses and the format notes
it learned from: [`LICENSES.md`](LICENSES.md).
