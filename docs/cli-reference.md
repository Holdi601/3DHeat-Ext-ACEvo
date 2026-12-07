---
title: Command reference
nav_order: 2
---

# Command reference

Every command and option, as the program prints them (`heat3d-acevo-maps <command> --help`). The standalone program `heat3d-acevo` runs each of them too (`heat3d-acevo course ...`).

```text
usage: heat3d-acevo-maps [-h] [--version]
                         {games,tracks,course,cars,catalogue,files,convert} ...

Assetto Corsa EVO tracks and cars from your own install, for 3DHeat.

positional arguments:
  {games,tracks,course,cars,catalogue,files,convert}
    games               where the game is, its packages and mods
    tracks              every track and layout
    course              a track layout as a 3DHeat course
    cars                every car in its own shape and size, as a car file for
                        the Race tab
    catalogue           the cars' cards and the tracks' layouts
    files               the files in the game's packages
    convert             replays (not readable yet)

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
```

## games

```text
usage: heat3d-acevo-maps games [-h] [--install INSTALL] [--no-mods] [--json]

options:
  -h, --help         show this help message and exit
  --install INSTALL  the game's folder, when it is in no Steam library
  --no-mods          the game's own package only, no mod packages
  --json
```

## tracks

```text
usage: heat3d-acevo-maps tracks [-h] [--install INSTALL] [--no-mods] [--json]

options:
  -h, --help         show this help message and exit
  --install INSTALL  the game's folder, when it is in no Steam library
  --no-mods          the game's own package only, no mod packages
  --json
```

## course

```text
usage: heat3d-acevo-maps course [-h] [-o OUT] [--install INSTALL] [--no-mods]
                                [--no-scenery] [--no-trees] [--no-colours]
                                [--no-textures] [--no-maps]
                                [--detail-budget DETAIL_BUDGET]
                                target

positional arguments:
  target                a lap or session file (its track and layout), or a
                        track id, with @layout for one layout

options:
  -h, --help            show this help message and exit
  -o, --out OUT         the folder to write into (default:
                        $HEAT3D_LEVELS/assetto-corsa-evo/courses, else here)
  --install INSTALL     the game's folder, when it is in no Steam library
  --no-mods             the game's own package only, no mod packages
  --no-scenery          only the road, kerbs, grass, sand and barriers, no
                        buildings or stands
  --no-trees            no trees and bushes
  --no-colours          one plain colour per kind of surface, not each
                        material's own
  --no-textures         each surface in its material's colour only, no images
  --no-maps             base-colour images only, no normal or roughness/metal
                        maps
  --detail-budget DETAIL_BUDGET
                        a ceiling on the scenery's triangles (default
                        4,000,000)
```

## cars

```text
usage: heat3d-acevo-maps cars [-h] [-o OUT] [--only [ONLY ...]]
                              [--no-textures] [--install INSTALL] [--no-mods]

options:
  -h, --help         show this help message and exit
  -o, --out OUT      the .h3dcars file (default: $HEAT3D_LEVELS/assetto-corsa-
                     evo/assetto-corsa-evo.h3dcars)
  --only [ONLY ...]  only these car ids
  --no-textures      each part in its colour only (a version 2 car file)
  --install INSTALL  the game's folder, when it is in no Steam library
  --no-mods          the game's own package only, no mod packages
```

## catalogue

```text
usage: heat3d-acevo-maps catalogue [-h] [--json] [-o OUT] [--install INSTALL]
                                   [--no-mods]

options:
  -h, --help         show this help message and exit
  --json
  -o, --out OUT      write the catalogue to this JSON file
  --install INSTALL  the game's folder, when it is in no Steam library
  --no-mods          the game's own package only, no mod packages
```

## files

```text
usage: heat3d-acevo-maps files [-h] [--json] [--limit LIMIT]
                               [--install INSTALL] [--no-mods]
                               [text]

positional arguments:
  text               only paths containing this

options:
  -h, --help         show this help message and exit
  --json
  --limit LIMIT
  --install INSTALL  the game's folder, when it is in no Steam library
  --no-mods          the game's own package only, no mod packages
```

## convert

```text
usage: heat3d-acevo-maps convert [-h] [-o OUT] [replay]

positional arguments:
  replay

options:
  -h, --help     show this help message and exit
  -o, --out OUT
```
