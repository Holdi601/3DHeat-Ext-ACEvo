"""
Kunos packages (`.kspkg`): Assetto Corsa EVO keeps its content in one big
package, `content.kspkg`, and mods come as packages of their own.

A package is its files' bytes one after another, then a file table of fixed
size at the very end: 0x20000 entries of 0x100 bytes each (32 MiB).

    entry +0x00  char[0xE0]  the file's path (`content\\cars\\<id>\\...`), NUL-padded
          +0xE0  int32       (padding)
          +0xE4  uint16      flags: 1 = a folder, 0x100 = the file's bytes are XOR-ed
          +0xE6  int16       the path's length
          +0xE8  uint64      FNV-1 hash of the path
          +0xF0  uint64      the file's size
          +0xF8  uint64      where its bytes start in the package

The table, and every file flagged so, is XOR-ed with a repeating 8-byte value.
The table is padded to its fixed size with zero bytes, and a zero XOR-ed with
the value is the value itself: so the value is read off the table's own unused
tail, from the package alone. Nothing of the game's program is read.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ENTRY = 0x100
ENTRIES = 0x20000
TABLE = ENTRIES * ENTRY
FLAG_FOLDER = 0x1
FLAG_XOR = 0x100


class Unreadable(ValueError):
    """Not a Kunos package, or one this reader cannot open."""


@dataclass(frozen=True)
class Entry:
    path: str  # forward slashes, as in the table but `/`
    flags: int
    size: int
    offset: int
    hash: int

    @property
    def is_folder(self) -> bool:
        return bool(self.flags & FLAG_FOLDER)

    @property
    def xored(self) -> bool:
        return bool(self.flags & FLAG_XOR)


def xor(data: bytes | bytearray | memoryview, key: bytes, phase: int = 0) -> bytes:
    """`data` XOR-ed with the repeating 8-byte `key`, starting `phase` bytes into it."""
    n = len(data)
    if n == 0:
        return b""
    k = np.frombuffer(key, dtype=np.uint8)
    reps = np.resize(np.roll(k, -(phase % 8)), n)
    return (np.frombuffer(bytes(data), dtype=np.uint8) ^ reps).tobytes()


def fnv1_64(text: str) -> int:
    h = 0xCBF29CE484222325
    for b in text.encode("utf-8"):
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
        h ^= b
    return h


def key_of(table: bytes) -> bytes:
    """The 8-byte value the table is XOR-ed with: what its zero-padded last entry reads as."""
    tail = table[-ENTRY:]
    key = tail[-8:]
    if tail != key * (ENTRY // 8):
        # The last entry is in use (a full table): fall back on the most common 8 bytes of the table.
        words = np.frombuffer(table, dtype="<u8")
        vals, counts = np.unique(words[-ENTRIES:], return_counts=True)
        key = struct.pack("<Q", int(vals[counts.argmax()]))
    return bytes(key)


class Package:
    """One `.kspkg`, opened for reading. `files` maps each file's lower-case path to its entry."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        size = self.path.stat().st_size
        if size < TABLE:
            raise Unreadable(f"{self.path.name}: {size} bytes, smaller than a package's file table")
        with open(self.path, "rb") as f:
            f.seek(size - TABLE)
            raw = f.read(TABLE)
        self.key = key_of(raw)
        table = xor(raw, self.key)
        self.data_end = size - TABLE
        self.entries: list[Entry] = []
        rec = np.frombuffer(table, dtype=np.uint8).reshape(ENTRIES, ENTRY)
        used = np.flatnonzero(rec.any(axis=1))
        for i in used:
            e = rec[i].tobytes()
            flags, plen = struct.unpack_from("<Hh", e, 0xE4)
            h, fsize, off = struct.unpack_from("<QQQ", e, 0xE8)
            name = e[: max(0, min(plen, 0xE0))] if 0 < plen <= 0xE0 else e[:0xE0].split(b"\0", 1)[0]
            try:
                p = name.decode("utf-8")
            except UnicodeDecodeError:
                raise Unreadable(f"{self.path.name}: entry {i} has no readable path; not a Kunos package")
            if not p:
                continue
            if not flags & FLAG_FOLDER and (off + fsize > self.data_end):
                raise Unreadable(f"{self.path.name}: entry {p} points past the package's data")
            self.entries.append(Entry(p.replace("\\", "/"), flags, fsize, off, h))
        if not self.entries:
            raise Unreadable(f"{self.path.name}: an empty file table; not a Kunos package")
        self.files = {e.path.lower(): e for e in self.entries if not e.is_folder}

    def __contains__(self, path: str) -> bool:
        return path.replace("\\", "/").lower() in self.files

    def entry(self, path: str) -> Entry | None:
        return self.files.get(path.replace("\\", "/").lower())

    def read(self, path_or_entry: str | Entry) -> bytes:
        e = path_or_entry if isinstance(path_or_entry, Entry) else self.entry(path_or_entry)
        if e is None:
            raise KeyError(path_or_entry)
        with open(self.path, "rb") as f:
            f.seek(e.offset)
            raw = f.read(e.size)
        return xor(raw, self.key) if e.xored else raw

    def glob(self, prefix: str = "", suffix: str = "") -> list[Entry]:
        p, s = prefix.replace("\\", "/").lower(), suffix.lower()
        return [e for k, e in self.files.items() if k.startswith(p) and k.endswith(s)]


def is_package(path: str | Path) -> bool:
    try:
        Package(path)
        return True
    except (Unreadable, OSError):
        return False


class Content:
    """The game's packages read as one tree: the main one, then mods, a later one's file over an earlier one's."""

    def __init__(self, packages: list[Package]):
        self.packages = packages
        self.files: dict[str, tuple[Package, Entry]] = {}
        for pkg in packages:
            for k, e in pkg.files.items():
                self.files[k] = (pkg, e)

    def __contains__(self, path: str) -> bool:
        return path.replace("\\", "/").lower() in self.files

    def read(self, path: str) -> bytes:
        pkg, e = self.files[path.replace("\\", "/").lower()]
        return pkg.read(e)

    def origin(self, path: str) -> Path:
        return self.files[path.replace("\\", "/").lower()][0].path

    def paths(self, prefix: str = "", suffix: str = "") -> list[str]:
        p, s = prefix.replace("\\", "/").lower(), suffix.lower()
        return sorted(e.path for k, (_, e) in self.files.items() if k.startswith(p) and k.endswith(s))

    def size(self, path: str) -> int:
        return self.files[path.replace("\\", "/").lower()][1].size


def write_package(path: str | Path, files: dict[str, bytes], key: bytes, *, xor_files: bool = True,
                  folders: tuple[str, ...] = ()) -> None:
    """A package laid out as the game's are (for the tests' made-up content)."""
    data = bytearray()
    table = bytearray(TABLE)
    i = 0
    for folder in folders:
        name = folder.replace("/", "\\").encode()
        struct.pack_into(f"<{len(name)}s", table, i * ENTRY, name)
        struct.pack_into("<iHhQQQ", table, i * ENTRY + 0xE0, 0, FLAG_FOLDER, len(name), fnv1_64(folder), 0, 0)
        i += 1
    for p, body in files.items():
        name = p.replace("/", "\\").encode()
        flags = FLAG_XOR if xor_files else 0
        off = len(data)
        data += xor(body, key) if xor_files else body
        struct.pack_into(f"<{len(name)}s", table, i * ENTRY, name)
        struct.pack_into("<iHhQQQ", table, i * ENTRY + 0xE0, 0, flags, len(name), fnv1_64(p), len(body), off)
        i += 1
    with open(path, "wb") as f:
        f.write(data)
        f.write(xor(table, key))
    os.utime(path)
