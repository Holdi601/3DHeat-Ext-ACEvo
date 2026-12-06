"""
The game's content as one tree: `content.kspkg` and the mods' packages, read
together (a mod's file over the game's), with the cars and tracks they hold.

    content/cars/<car id>/...        a car: its models (`.mesh`), materials, data (`data/cardata.car`), cards
    content/cars/common_assets/...   parts the cars share (tyres, ...): no car of its own
    content/tracks/<track id>/...    a track: its models, its layouts' data and cards
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from . import kspkg
from .install import packages
from .protobuf import Malformed, Message

SHARED = {"common_assets", "common_phsx", "common", "shared", "_common", "templates", "template"}


def read_json_bytes(raw: bytes) -> dict | list | None:
    """A JSON file as the game writes it (byte-order mark, comments and stray commas allowed); None if it is no JSON."""
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None
    s = text.lstrip()
    if not s or s[0] not in "{[":
        return None
    text = re.sub(r"(?m)^\s*//.*$", "", text)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        return json.loads(text, strict=False)
    except ValueError:
        return None


def strings_of(raw: bytes, depth: int = 0) -> dict[int, list[str]]:
    """Every readable text field of a protobuf message (a schema-free look at a data file), by field number."""
    out: dict[int, list[str]] = {}
    try:
        m = Message.parse(raw)
    except Malformed:
        return out
    for num, items in m.by.items():
        for wire, v in items:
            if wire != 2 or not isinstance(v, bytes):
                continue
            try:
                t = v.decode("utf-8")
                if t and t.isprintable():
                    out.setdefault(num, []).append(t)
                    continue
            except UnicodeDecodeError:
                pass
            if depth < 3:
                for k, vals in strings_of(v, depth + 1).items():
                    out.setdefault(1000 * num + k, []).extend(vals)
    return out


@dataclass
class Item:
    """A car or a track: its id and every file under its folder."""

    kind: str  # car | track
    id: str
    files: list[str] = field(default_factory=list)  # paths in the content tree

    @property
    def prefix(self) -> str:
        return f"content/{self.kind}s/{self.id}/"

    def under(self, suffix: str) -> list[str]:
        return [f for f in self.files if f.lower().endswith(suffix.lower())]


class Game:
    """One install, its packages opened once."""

    def __init__(self, install: Path, *, mods: bool = True, extra: list[Path] | None = None):
        self.install = install
        pkgs = []
        self.skipped: list[str] = []
        for p in packages(install, mods=mods) + list(extra or []):
            try:
                pkgs.append(kspkg.Package(p))
            except (kspkg.Unreadable, OSError) as e:
                if p.name.lower() == "content.kspkg" and p.parent == install:
                    raise
                self.skipped.append(f"{p.name}: {e}")
        self.content = kspkg.Content(pkgs)

    def read(self, path: str) -> bytes:
        return self.content.read(path)

    def origin(self, path: str) -> str:
        """`game` for the game's own package, else the mod package's name."""
        p = self.content.origin(path)
        return "game" if p.name.lower() == "content.kspkg" else f"mod:{p.stem}"

    def _items(self, kind: str) -> dict[str, Item]:
        out: dict[str, Item] = {}
        prefix = f"content/{kind}s/"
        for path in self.content.paths(prefix):
            rest = path[len(prefix):]
            if "/" not in rest:
                continue
            ident = rest.split("/", 1)[0]
            if ident.lower() in SHARED:
                continue
            out.setdefault(ident.lower(), Item(kind, ident)).files.append(path)
        return dict(sorted(out.items()))

    @cached_property
    def cars(self) -> dict[str, Item]:
        return self._items("car")

    @cached_property
    def tracks(self) -> dict[str, Item]:
        return self._items("track")

    def json_cards(self, item: Item) -> list[tuple[str, dict]]:
        """The item's JSON files that hold an object, smallest first (cards before big data)."""
        out = []
        for f in sorted(item.under(".json"), key=lambda f: self.content.size(f)):
            if self.content.size(f) > 2_000_000:
                continue
            doc = read_json_bytes(self.read(f))
            if isinstance(doc, dict):
                out.append((f, doc))
        return out


def pick(doc: dict, *keys: str):
    """The first of `keys` (case-insensitive, also one level down) with a value."""
    low = {str(k).lower(): v for k, v in doc.items()}
    for k in keys:
        v = low.get(k.lower())
        if v not in (None, "", [], {}):
            return v
    for v in doc.values():
        if isinstance(v, dict):
            got = pick(v, *keys) if v is not doc else None
            if got not in (None, "", [], {}):
                return got
    return None
