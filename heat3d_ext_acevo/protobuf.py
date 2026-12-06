"""
Protocol Buffers wire format, read without a schema.

Most of Assetto Corsa EVO's content files are protobuf messages with no `.proto`
shipped beside them: the reader walks the wire format (varints, 64-bit, length-
delimited, 32-bit) and the callers name the fields they know.
"""

from __future__ import annotations

import struct
from collections import defaultdict
from dataclasses import dataclass

VARINT, I64, LEN, I32 = 0, 1, 2, 5


class Malformed(ValueError):
    """Bytes that are not a protobuf message."""


def varint(buf: bytes | memoryview, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= len(buf):
            raise Malformed("varint runs past the end")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 70:
            raise Malformed("varint too long")


def fields(buf: bytes | memoryview) -> list[tuple[int, int, object]]:
    """Every (field number, wire type, value) of one message, in order. LEN values are bytes."""
    out = []
    pos, end = 0, len(buf)
    while pos < end:
        tag, pos = varint(buf, pos)
        num, wire = tag >> 3, tag & 7
        if num == 0:
            raise Malformed("field number 0")
        if wire == VARINT:
            value, pos = varint(buf, pos)
        elif wire == I64:
            if pos + 8 > end:
                raise Malformed("64-bit field runs past the end")
            value = bytes(buf[pos:pos + 8])
            pos += 8
        elif wire == LEN:
            n, pos = varint(buf, pos)
            if pos + n > end:
                raise Malformed("length-delimited field runs past the end")
            value = bytes(buf[pos:pos + n])
            pos += n
        elif wire == I32:
            if pos + 4 > end:
                raise Malformed("32-bit field runs past the end")
            value = bytes(buf[pos:pos + 4])
            pos += 4
        else:
            raise Malformed(f"wire type {wire}")
        out.append((num, wire, value))
    return out


@dataclass
class Message:
    """One decoded message: its fields by number (repeated fields keep their order)."""

    by: dict[int, list[tuple[int, object]]]

    @classmethod
    def parse(cls, buf: bytes | memoryview) -> "Message":
        by: dict[int, list[tuple[int, object]]] = defaultdict(list)
        for num, wire, value in fields(buf):
            by[num].append((wire, value))
        return cls(dict(by))

    def has(self, num: int) -> bool:
        return num in self.by

    def all(self, num: int) -> list[object]:
        return [v for _, v in self.by.get(num, [])]

    def first(self, num: int, default=None):
        v = self.by.get(num)
        return v[0][1] if v else default

    def int(self, num: int, default: int = 0) -> int:
        v = self.first(num)
        if v is None:
            return default
        if isinstance(v, int):
            return v
        if isinstance(v, bytes) and len(v) == 4:
            return struct.unpack("<i", v)[0]
        if isinstance(v, bytes) and len(v) == 8:
            return struct.unpack("<q", v)[0]
        return default

    def float(self, num: int, default: float = 0.0) -> float:
        v = self.first(num)
        if isinstance(v, bytes) and len(v) == 4:
            return struct.unpack("<f", v)[0]
        if isinstance(v, bytes) and len(v) == 8:
            return struct.unpack("<d", v)[0]
        return default

    def str(self, num: int, default: str = "") -> str:
        v = self.first(num)
        if isinstance(v, bytes):
            return v.decode("utf-8", errors="replace")
        return default

    def msg(self, num: int) -> "Message | None":
        v = self.first(num)
        return Message.parse(v) if isinstance(v, bytes) else None

    def msgs(self, num: int) -> list["Message"]:
        return [Message.parse(v) for v in self.all(num) if isinstance(v, bytes)]


def packed_varints(buf: bytes) -> list[int]:
    out, pos = [], 0
    while pos < len(buf):
        v, pos = varint(buf, pos)
        out.append(v)
    return out


def looks_like_message(buf: bytes) -> bool:
    try:
        return bool(buf) and bool(fields(buf))
    except Malformed:
        return False


# ------------------------------------------------------------------ writing (the tests' made-up files)


def enc_varint(value: int) -> bytes:
    v = value & 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def tag(num: int, wire: int) -> bytes:
    return enc_varint(num << 3 | wire)


def f_varint(num: int, value: int) -> bytes:
    return tag(num, VARINT) + enc_varint(value)


def f_bytes(num: int, payload: bytes) -> bytes:
    return tag(num, LEN) + enc_varint(len(payload)) + payload


def f_str(num: int, text: str) -> bytes:
    return f_bytes(num, text.encode("utf-8"))


def f_float(num: int, value: float) -> bytes:
    return tag(num, I32) + struct.pack("<f", value)
