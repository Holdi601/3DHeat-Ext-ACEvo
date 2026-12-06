# Changelog

## 0.1.0

- First version: Assetto Corsa EVO's content package (`content.kspkg`) and mod packages read as one tree;
  every track layout as a 3DHeat course (road, kerbs, grass, sand, barriers by the models' materials,
  `--scenery` for the rest), the car file with every car in its own shape (levels of detail, wheels apart,
  materials), the catalogue of cars and tracks, and `files` to look into the packages.
- The standalone program (Windows, Linux) with the 3DHeat window, `status`/`extract` for track layouts and
  `extract content:cars` / `content:catalog`, the `plugin.json` manifest and an "EVO" icon.
- Replays are not read yet (`convert` says so and exits 2).
