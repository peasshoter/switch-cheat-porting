#!/usr/bin/env python3
"""Small helpers for porting Atmosphère/Breeze cheat files.

Commands:
  cheat_tools.py locate OLD_NSO NEW_NSO OLD_SITE_HEX [--radius N] [--chunk N]
  cheat_tools.py decode PC_HEX WORD_HEX
  cheat_tools.py encode PC_HEX TARGET_HEX [--link]
  cheat_tools.py verify CHEAT_TXT NEW_NSO

`locate` uses the unique-byte-chunk voting method from the playbook.
`verify` checks the [Restore code] group against the NSO and reports branch
targets / cave addresses; it does not try to understand game data.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

# Allow "python scripts/cheat_tools.py" from any directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from nso_info import map_address, parse_header  # noqa: E402


def u32le(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def align_up(value: int, align: int) -> int:
    return (value + align - 1) & ~(align - 1)


def encode_branch(pc: int, target: int, link: bool = False) -> int:
    delta = target - pc
    if delta % 4:
        raise ValueError(f"branch target is not 4-byte aligned: pc={pc:#x} target={target:#x}")
    imm = (delta >> 2) & 0x03FFFFFF
    return (0x94000000 if link else 0x14000000) | imm


def decode_branch(pc: int, word: int):
    """Return (target, is_link) or None if not a B/BL instruction."""
    if (word & 0xFC000000) not in (0x14000000, 0x94000000):
        return None
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2), (word & 0xFC000000) == 0x94000000


def load_groups(path: str):
    """Parse [group] blocks -> list[(name, [code lines])]."""
    groups = []
    name = None
    codes: list[str] = []
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("[") and s.endswith("]"):
            if name is not None:
                groups.append((name, codes))
            name = s[1:-1]
            codes = []
        elif name is not None:
            codes.append(s)
    if name is not None:
        groups.append((name, codes))
    return groups


def parse_write32(line: str):
    parts = line.split()
    if len(parts) != 3 or parts[0].upper() != "04000000":
        return None
    try:
        return int(parts[1], 16), int(parts[2], 16)
    except ValueError:
        return None


def parse_root(line: str):
    parts = line.split()
    if len(parts) == 2 and parts[0].upper().startswith("580F0000"):
        try:
            return int(parts[1], 16)
        except ValueError:
            return None
    return None


class Nso:
    def __init__(self, path: str):
        self.path = path
        self.data = Path(path).read_bytes()
        self.flags, self.segs, self.module_id = parse_header(self.data)
        if self.flags & 0x7:
            raise ValueError("NSO segments are still compressed; decompress it first "
                             "(hactool --intype=nso0 --uncompressed=...)")
        self.text = next(s for s in self.segs if s["name"] == "text")
        self.text_bytes = self.data[self.text["file_off"]:self.text["file_off"] + self.text["size"]]

    def u32(self, addr: int) -> int:
        hit = map_address(self.segs, addr)
        if hit is None:
            raise ValueError(f"address {addr:#x} is outside the NSO segments")
        _name, off = hit
        return u32le(self.data, off)

    def read_from_text_or_padding(self, addr: int) -> int:
        hit = map_address(self.segs, addr)
        if hit is not None:
            return u32le(self.data, hit[1])
        # Code-cave slot in the page padding just after .text.
        end = align_up(self.text["mem_off"] + self.text["size"], 0x1000)
        if self.text["mem_off"] <= addr < end:
            off = self.text["file_off"] + (addr - self.text["mem_off"])
            return u32le(self.data, off)
        raise ValueError(f"address {addr:#x} is outside text and its padding")


def cmd_locate(args) -> int:
    old = Nso(args.old_nso)
    new = Nso(args.new_nso)
    site = int(args.old_site, 16)
    old_text = old.text_bytes
    new_text = new.text_bytes

    if not (0 <= site < len(old_text)):
        print(f"ERROR: site {site:#x} is outside old .text ([0, {len(old_text):#x}))")
        return 2

    start = max(0, site - args.radius)
    stop = min(len(old_text), site + args.radius)
    region = old_text[start:stop]
    votes: dict[int, int] = {}
    for off in range(0, len(region) - args.chunk + 1, 4):
        pat = region[off:off + args.chunk]
        if len(pat) < args.chunk:
            break
        i = new_text.find(pat)
        if i < 0:
            continue
        if new_text.find(pat, i + 1) >= 0:
            continue
        delta = i - (start + off)
        votes[delta] = votes.get(delta, 0) + 1

    if not votes:
        print("no unique chunk matches; try --radius/--chunk or a more distinctive anchor")
        return 1

    ranked = sorted(votes.items(), key=lambda kv: -kv[1])[:args.top]
    print(f"old site {site:#x}; top candidates:")
    for delta, count in ranked:
        cand = site + delta
        try:
            word = new.read_from_text_or_padding(cand) if 0 <= cand < len(new_text) else None
        except ValueError:
            word = None
        extra = ""
        if word is not None and 0 <= cand < len(new_text):
            old_word = old.read_from_text_or_padding(site)
            dec = decode_branch(cand, word)
            extra = f" old={old_word:#010x} new={word:#010x}"
            if dec:
                extra += f" branch_target={dec[0]:#010x}"
        print(f"  delta {delta:+#x}  new_site {cand:#010x}  votes={count}{extra}")
    return 0


def cmd_decode(args) -> int:
    pc = int(args.pc, 16)
    word = int(args.word, 16)
    dec = decode_branch(pc, word)
    if not dec:
        print("not a B/BL instruction")
        return 1
    target, is_link = dec
    print(f"{word:#010x} at {pc:#010x}: {'BL' if is_link else 'B'} -> {target:#010x}")
    return 0


def cmd_encode(args) -> int:
    pc = int(args.pc, 16)
    target = int(args.target, 16)
    word = encode_branch(pc, target, args.link)
    print(f"{word:#010x}")
    return 0


def cmd_verify(args) -> int:
    nso = Nso(args.nso)
    groups = load_groups(args.cheat)
    text_end = nso.text["mem_off"] + nso.text["size"]
    page_end = align_up(text_end, 0x1000)

    print(f"cheat file : {Path(args.cheat).resolve()}")
    print(f"NSO        : {nso.path}")
    print(f"groups     : {len(groups)}")
    print(f"text end   : {text_end:#010x}; executable padding ends at {page_end:#010x} "
          f"({page_end - text_end:#x} bytes)")

    restore_ok = restore_bad = 0
    branch_count = 0
    cave_addrs: set[int] = set()
    roots: list[int] = []

    for name, codes in groups:
        for line in codes:
            r = parse_root(line)
            if r is not None:
                roots.append(r)
            w = parse_write32(line)
            if not w:
                continue
            addr, value = w
            if addr >= text_end:
                cave_addrs.add(addr)
            if name == "Restore code":
                try:
                    actual = nso.u32(addr)
                except ValueError as exc:
                    print(f"  [Restore code] {addr:#010x}: {exc}")
                    restore_bad += 1
                    continue
                if actual == value:
                    restore_ok += 1
                else:
                    restore_bad += 1
                    print(f"  MISMATCH [Restore code] {addr:#010x}: cheat={value:#010x} "
                          f"nso={actual:#010x}")
            if (value & 0xFC000000) in (0x14000000, 0x94000000) and 0 <= addr < len(nso.text_bytes):
                dec = decode_branch(addr, value)
                if dec:
                    branch_count += 1
                    print(f"  branch {addr:#010x}: {value:#010x} -> {dec[0]:#010x} "
                          f"({'BL' if dec[1] else 'B'}) [{name}]")

    print(f"[Restore code] checks: ok={restore_ok}, mismatched={restore_bad}")
    print(f"branch instructions found at text sites: {branch_count}")
    print("pointer roots (580F0000):", ", ".join(f"{r:#010x}" for r in sorted(set(roots))) or "(none)")

    if cave_addrs:
        print(f"cave addresses ({len(cave_addrs)}):",
              ", ".join(f"{a:#010x}" for a in sorted(cave_addrs)))
        bad = [a for a in sorted(cave_addrs) if not (text_end <= a < page_end) or a % 4]
        if bad:
            print("  WARNING: these cave addresses are outside text padding or unaligned:",
                  ", ".join(f"{a:#010x}" for a in bad))
        else:
            print("  all cave addresses are 4-byte aligned and inside the executable padding")
        zero_bad = []
        for a in sorted(cave_addrs):
            try:
                if nso.read_from_text_or_padding(a) != 0:
                    zero_bad.append(a)
            except ValueError:
                zero_bad.append(a)
        if zero_bad:
            print("  WARNING: cave slots are not zero in the NSO file:",
                  ", ".join(f"{a:#010x}" for a in zero_bad))
        else:
            print("  all cave slots are zero in the NSO file")

    return 0 if restore_bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("locate", help="find a new site from an old site")
    p.add_argument("old_nso")
    p.add_argument("new_nso")
    p.add_argument("old_site")
    p.add_argument("--radius", type=lambda x: int(x, 0), default=0x100)
    p.add_argument("--chunk", type=int, default=24)
    p.add_argument("--top", type=int, default=5)
    p.set_defaults(func=cmd_locate)

    p = sub.add_parser("decode", help="decode a B/BL instruction")
    p.add_argument("pc")
    p.add_argument("word")
    p.set_defaults(func=cmd_decode)

    p = sub.add_parser("encode", help="encode a B/BL instruction")
    p.add_argument("pc")
    p.add_argument("target")
    p.add_argument("--link", action="store_true")
    p.set_defaults(func=cmd_encode)

    p = sub.add_parser("verify", help="verify a cheat file against a new NSO")
    p.add_argument("cheat")
    p.add_argument("nso")
    p.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
