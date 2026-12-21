#!/usr/bin/env python3
"""Inspect a Nintendo Switch NSO0 header.

Usage:
  python nso_info.py main
  python nso_info.py main --map 0x060C9B18 0x083C2240

The `--map` option is only valid for an NSO that has already been decompressed
(for example, the file produced by `hactool --intype=nso0 --uncompressed`).
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

SEGMENTS = (
    ("text", 0x10, 0x14, 0x18),
    ("rodata", 0x20, 0x24, 0x28),
    ("data", 0x30, 0x34, 0x38),
)


def u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def parse_header(data: bytes):
    if len(data) < 0x100:
        raise ValueError("file is too small to contain an NSO0 header")
    if data[:4] != b"NSO0":
        raise ValueError(f"not an NSO0 file (magic={data[:4]!r})")

    flags = u32(data, 0x0C)
    module_id = data[0x40:0x60]
    segs = []
    for name, file_off_field, mem_off_field, size_field in SEGMENTS:
        segs.append(
            {
                "name": name,
                "file_off": u32(data, file_off_field),
                "mem_off": u32(data, mem_off_field),
                "size": u32(data, size_field),
            }
        )
    return flags, segs, module_id


def map_address(segs, addr: int):
    for seg in segs:
        start = seg["mem_off"]
        end = start + seg["size"]
        if start <= addr < end:
            return seg["name"], seg["file_off"] + (addr - start)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nso", help="path to an NSO0 file")
    ap.add_argument("--map", nargs="+", metavar="HEXADDR",
                    help="map main-module address(es) to file offset(s)")
    args = ap.parse_args()

    data = Path(args.nso).read_bytes()
    flags, segs, module_id = parse_header(data)

    compressed = bool(flags & 0x7)
    print(f"file        : {Path(args.nso).resolve()}")
    print(f"size        : {len(data):#x} ({len(data)} bytes)")
    print(f"flags       : {flags:#x}   (text/ro/data compressed={compressed}, "
          f"hash bits={(flags >> 3) & 0x7}, execute-only={bool(flags & 0x40)}, "
          f"zstd={bool(flags & 0x80)})")
    print("segments (addresses are relative to the main module base):")
    for seg in segs:
        end = seg["mem_off"] + seg["size"]
        print(f"  {seg['name']:6s} mem=[{seg['mem_off']:#010x}, {end:#010x}) "
              f"size={seg['size']:#x}  file_off={seg['file_off']:#x}")
    bss_size = u32(data, 0x3C)
    if bss_size:
        print(f"  bss    mem=[{segs[2]['mem_off'] + segs[2]['size']:#010x}, "
              f"{segs[2]['mem_off'] + segs[2]['size'] + bss_size:#010x}) size={bss_size:#x}")

    build_id = module_id
    short_id = build_id[:8].hex().upper()
    print(f"build_id    : {build_id.hex().upper()}")
    print(f"short id    : {short_id}")
    print(f"cheat name  : {short_id}.txt  (first 8 bytes of ModuleId, upper-case hex)")

    if args.map:
        if compressed:
            print("ERROR: this NSO0 still has compressed segments; decompress it first "
                  "with `hactool --intype=nso0 --uncompressed=...`.")
            return 2
        print("address mapping:")
        for text in args.map:
            addr = int(text, 16)
            hit = map_address(segs, addr)
            if hit is None:
                print(f"  {addr:#010x} -> <not in text/rodata/data>")
            else:
                name, off = hit
                print(f"  {addr:#010x} -> {name}, file offset {off:#x}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
