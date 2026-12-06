# Changelog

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
