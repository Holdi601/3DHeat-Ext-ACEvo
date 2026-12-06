"""
Where Assetto Corsa EVO is on this machine: a Steam library's folder, or one the
user names; its packages (`content.kspkg`, and the mods' packages in
`Saved Games/ACE/mods`); and the user's own folder of the game.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

#: The folder the game installs into under a Steam library's steamapps/common.
FOLDERS = ("Assetto Corsa EVO", "Assetto Corsa Evo", "AssettoCorsaEVO")
NAME = "Assetto Corsa EVO"
MAIN = "content.kspkg"


def steam_roots() -> list[Path]:
    roots: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.append(Path(winreg.QueryValueEx(k, "SteamPath")[0]))
        except OSError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                roots.append(Path(os.environ[env]) / "Steam")
    else:
        home = Path.home()
        roots += [home / ".steam" / "steam", home / ".local" / "share" / "Steam",
                  home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam"]
    seen, out = set(), []
    for r in roots:
        key = str(r).lower()
        if key not in seen and r.is_dir():
            seen.add(key)
            out.append(r)
    return out


def steam_libraries() -> list[Path]:
    """Every Steam library's steamapps/common folder."""
    libs: list[Path] = []
    for root in steam_roots():
        libs.append(root / "steamapps" / "common")
        try:
            text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.append(Path(m.group(1).replace("\\\\", "\\")) / "steamapps" / "common")
    seen, out = set(), []
    for lib in libs:
        key = str(lib).lower()
        if key not in seen and lib.is_dir():
            seen.add(key)
            out.append(lib)
    return out


def is_install(folder: Path) -> bool:
    return (folder / MAIN).is_file()


def find(given: str | Path | None = None) -> Path | None:
    """The game's folder: the one given (or a folder inside it), `HEAT3D_ACEVO`, else the first Steam library that has it."""
    if given:
        p = Path(given)
        if p.is_file() and p.name.lower() == MAIN:
            p = p.parent
        for candidate in (p, *p.parents):
            if is_install(candidate):
                return candidate
        return None
    env = os.environ.get("HEAT3D_ACEVO")
    if env and is_install(Path(env)):
        return Path(env)
    for lib in steam_libraries():
        for name in FOLDERS:
            if is_install(lib / name):
                return lib / name
    return None


def user_folders() -> list[Path]:
    """The game's own folder of the user's (`Saved Games/ACE`, earlier `Documents/ACE`), where they exist."""
    out: list[Path] = []
    env = os.environ.get("HEAT3D_ACEVO_USER")
    if env:
        out.append(Path(env))
    home = Path.home()
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                out.append(Path(buf.value) / "ACE")
        except Exception:
            pass
    out += [home / "Saved Games" / "ACE", home / "Documents" / "ACE"]
    seen, res = set(), []
    for p in out:
        if str(p).lower() not in seen and p.is_dir():
            seen.add(str(p).lower())
            res.append(p)
    return res


def mod_packages() -> list[Path]:
    """The mods' packages (`<user folder>/mods/*.kspkg`), in name order."""
    out = []
    for d in user_folders():
        mods = d / "mods"
        if mods.is_dir():
            out += sorted(p for p in mods.rglob("*.kspkg") if p.is_file())
    return out


def packages(install: Path, *, mods: bool = True) -> list[Path]:
    """The main package first, then every mod's."""
    out = [install / MAIN]
    if mods:
        out += [p for p in mod_packages() if p.resolve() != (install / MAIN).resolve()]
    return out
