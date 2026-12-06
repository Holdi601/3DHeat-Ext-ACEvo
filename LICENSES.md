# Third-party licences

This tool is MIT licensed ([`LICENSE`](LICENSE)). What it uses, and under which
licence; each package's own source is what counts, not this file.

| Software | Licence | How it is used |
|---|---|---|
| numpy | BSD-3-Clause | a dependency, installed by pip: meshes, transforms, the packages' tables |
| pytest | MIT | development only: the tests |
| PyInstaller | GPL-2.0 with the bootloader exception | the release builds only: packs the standalone program; its exception allows any licence for the program it packs |

## Format notes

The package and model readers were written for this tool; no other project's
code is in it. What the formats look like was learned from the published notes
of these MIT-licensed community projects, with thanks:

- [ace-kspkg](https://github.com/ntpopgetdope/ace-kspkg) (MIT): the package's file table and its masking;
- [ACEvo.Package](https://github.com/Nenkai/ACEvo.Package) (MIT): the package tool, content as Protocol Buffers;
- [acevo-content-editor](https://github.com/dSyncro/acevo-content-editor) (MIT): the file table's entry layout;
- [ACE-blender-add-on](https://github.com/Breakalien/ACE-blender-add-on) (MIT): the `.mesh` message's fields.

## The game's files

Assetto Corsa EVO belongs to its makers and publishers. This repository holds
no file of the game and nothing made from one; the tool reads the copy the
user installed, on the user's machine, and what it writes stays there.
