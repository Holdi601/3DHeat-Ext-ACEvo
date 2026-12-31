# Changelog

## 0.4.1

- **Road, lines and trackside objects have their pictures.** Most were drawn in one plain colour. Extract your
  courses again to get this.
- **Courses stay smooth from far away and exact close up.** You see the same course, only drawn faster.
- **Extracting several courses is much faster.** The big game file is no longer checked again for each one.
- **Coming from 0.3.0 or older:** updating inside the old program does not work on Windows. Close it, click the file
  that ends in `windows-x64.zip` under **Assets** on this page, unpack it into a new folder and start it from there.
  Your settings stay. You do this only once: after that, updates install themselves. If you use the 3DHeat app, it
  updates its tools for you.

### Details

- Detail steps for courses: after a course is written its structures are cut into cells, each a placed kind whose
  finest shape is the course exactly as before and whose coarser shapes (about 1/4, 1/16, 1/64 of the triangles)
  are drawn with distance (3DHeat-GameFiles 1.7.0 `lod-steps`, now a dependency). 3DHeat's Level detail has real
  steps: Full is the course as before, triangle for triangle. `--no-lod-steps` keeps one mesh. Courses written
  before keep working (not outdated); `python -m heat3d_gamefiles lod-steps <course.glb>` gives them steps.
- A check for new maps reads a game's item lists and hashes its big archives again only when the game or the tool changed,
  and no longer holds the PC up while it runs.
- Everything since 0.3.0 is in this version too; the changes of 0.4.0 are listed in `CHANGELOG.md`.

## 0.4.0

- Track materials that copy a shared material (field 20, overrides in 21/22) now take the parent's textures
  and values: the test level's road, lines and most props were drawn in plain colour. Materials with only a layer, glow
  or window texture are drawn with it. The game's collision meshes (`static_mesh/physics/...`) are no longer
  drawn over the road (the test level: 0.5M untextured triangles gone). Textured share of all course triangles 67 % -> 97 %.
- The app treats courses made before 0.4.0 as outdated.
- The game's 100 GB package was hashed again for every course recorded (minutes per course): a source of 64 MB
  or more keeps its hash by path, size and time in the data folder's cache (`HEAT3D_HASH_CACHE` to move it).

- An extract that writes an empty or broken .glb (or any other empty file) is no longer recorded as
  installed: the map fails with "<file>: empty or broken glTF, not installed", and the status shows such a
  file already in the levels folder as `changed`, so the program offers to extract it again.
- Shrunk textures keep their colour where alpha is 0 or low: each channel is resized on its own (Pillow
  weights an RGBA picture's colour by its alpha, which turned masks and layer weights black).

## 0.3.0

- Real textures (course format 3, car file version 3): the game's `.texturemips` are read as pictures. Each
  mip level lies in 64 KiB tiles, row by row, the elements inside a tile in plain rows (64 x 64 for 16-byte
  blocks, 128 x 64 for 8-byte, 128 x 128 for 4-byte pixels), each level padded to whole tiles; BC1, BC3,
  BC4, BC5, BC6H, BC7 and 8-bit RGBA/BGRA are decoded (textures.py, see Formats).
- Courses: every surface with its base-colour texture (at most 512 pixels, JPEG, PNG where it cuts out),
  its texture coordinates times the material's scale, its normal map and roughness/metal map (at most 256
  pixels), each image once; foliage, nets, fences and painted lines cut out (`MASK`), glass blended,
  both sides where the game draws both; `COLOR_0` on every primitive (the material's colour). Courses grow
  about 1.4 times (texture coordinates and images). `--no-textures`, `--no-maps`.
- The car file is version 3 (`H3DCARS3`): each car in its default paint (the game's layered paint baked
  into one image), its livery, decals, lights, rims and tyres textured, glass blended, decals cut out, the
  materials' own colours, roughness and metal; texture coordinates per piece and the images after the
  cars' data. `--no-textures` writes version 2 as before.
- The app treats courses and car files made before 0.3.0 as outdated. Needs Pillow 11 or newer.

## 0.2.0

- Courses look more like the game (course format 2): each surface is drawn in its own material's colour - the
  average of its base-colour texture (every block decoded, BC1 and BC7, in whatever order the GPU tiles lie),
  else its `ksBaseColor` - one primitive per material, as `COLOR_0` with a white `baseColorFactor`.
- Buildings, stands and trees are the default (`--no-scenery`, `--no-trees`, `--no-colours`); the trees at
  their coarsest level, thinned evenly to at most a million triangles. Scenery parts are `structure:objects`
  and `structure:trees` (were `scenery:objects`, `scenery:trees`). Nets are half see-through (BLEND).
- Invisible walls (`physics` materials) and occluders are left out. The app treats courses made before 0.2.0
  as outdated. Needs Pillow.

## 0.1.0

- First version: Assetto Corsa EVO's content package (`content.kspkg`, both file-table sizes) and mod
  packages read as one tree; the tracks' scenes read for where every model sits, each layout's centre line,
  limits, ideal line and pit lane, its grid, pit boxes and timing gates; every track layout as a 3DHeat
  course (road, kerbs, grass, sand, barriers by the models' materials and names, `--scenery` and `--trees`
  for the rest, the lines and gates drawn on it); the car file with every car in its own shape (the exterior
  model with its rims and tyres at the wheel bones, levels of detail, wheels apart, materials); the catalogue
  of cars (name and mass from the car's data, make from the game's names) and tracks, and `files` to look
  into the packages.
- `course` takes the track and layout as the telemetry names them, in one text.
- The standalone program (Windows, Linux) with the 3DHeat window, `status`/`extract` for track layouts and
  `extract content:cars` / `content:catalog`, the `plugin.json` manifest and an "EVO" icon.
- Replays are not read yet (`convert` says so and exits 2).
