#!/usr/bin/env python3
"""Parse a Nintendo Switch ticket and (optionally) decrypt its common title key.

Usage:
  python ticket_info.py 0100...tik
  python ticket_info.py 0100...tik --keys prod.keys

Common tickets store a 16-byte block at ticket-body + 0x40, encrypted with
AES-ECB using titlekek[<key generation - 1>].  The *raw* block is what the
hactool build used in the original workflow expects in --titlekey.
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

SIGNATURES = {
    0x10000: (0x200, 0x3C),  # RSA-4096 SHA1
    0x10001: (0x100, 0x3C),  # RSA-2048 SHA1
    0x10002: (0x3C, 0x40),   # ECDSA SHA1
    0x10003: (0x200, 0x3C),  # RSA-4096 SHA256
    0x10004: (0x100, 0x3C),  # RSA-2048 SHA256
    0x10005: (0x3C, 0x40),   # ECDSA SHA256
    0x10006: (0x14, 0x28),   # HMAC-SHA1-160
}


def parse_keys(path: str) -> dict[str, bytes]:
    keys: dict[str, bytes] = {}
    for line in Path(path).read_text(errors="ignore").splitlines():
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        value = value.strip()
        try:
            keys[name.strip()] = bytes.fromhex(value)
        except ValueError:
            pass
    return keys


def parse_ticket(data: bytes) -> dict:
    if len(data) < 4:
        raise ValueError("ticket is too small")
    sig_type = struct.unpack_from("<I", data, 0)[0]
    if sig_type not in SIGNATURES:
        raise ValueError(f"unknown ticket signature type {sig_type:#x}")
    sig_len, pad = SIGNATURES[sig_type]
    body = 4 + sig_len + pad
    if len(data) < body + 0x180:
        raise ValueError(f"ticket body is truncated (len={len(data)}, body={body})")

    d = data[body:]
    return {
        "signature_type": sig_type,
        "signature_len": sig_len,
        "body_offset": body,
        "issuer": d[0:0x40].split(b"\0", 1)[0].decode("ascii", "replace"),
        "encrypted_title_key": d[0x40:0x50],
        "format_version": d[0x140],
        "title_key_type": d[0x141],
        "ticket_version": struct.unpack_from("<H", d, 0x142)[0],
        "license_type": d[0x144],
        "key_generation": d[0x145],
        "rights_id": d[0x160:0x170],
        "title_key_block_size": struct.unpack_from("<I", d, 0x178)[0],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ticket")
    ap.add_argument("--keys", help="prod.keys (for optional titlekek decryption)")
    args = ap.parse_args()

    t = parse_ticket(Path(args.ticket).read_bytes())
    print(f"file               : {Path(args.ticket).resolve()}")
    print(f"signature type     : {t['signature_type']:#x} "
          f"(sig_len={t['signature_len']:#x}, body_offset={t['body_offset']:#x})")
    print(f"issuer             : {t['issuer']}")
    print(f"format version     : {t['format_version']}")
    print(f"title key type     : {t['title_key_type']} "
          f"({'common' if t['title_key_type'] == 0 else 'personalized'})")
    print(f"ticket version     : {t['ticket_version']}")
    print(f"license type       : {t['license_type']}")
    print(f"key generation     : {t['key_generation']:#x}")
    print(f"rights id          : {t['rights_id'].hex().upper()}")
    print(f"enc title key      : {t['encrypted_title_key'].hex()}")

    if t["title_key_type"] != 0:
        print("note: personalized ticket; this script only decrypts common tickets.")
        return 0

    if not args.keys:
        print("(pass --keys prod.keys to decrypt the common title key)")
        return 0

    try:
        from Crypto.Cipher import AES
    except ImportError:
        print("pycryptodome is not installed; pip install pycryptodome")
        return 0

    keys = parse_keys(args.keys)
    kg = t["key_generation"]
    primary = kg - 1 if kg >= 1 else 0
    indices = [primary]
    for alt in (kg, 0):
        if alt not in indices:
            indices.append(alt)
    for idx in indices:
        name = f"titlekek_{idx:02x}"
        key = keys.get(name)
        if not key:
            print(f"{name:14s}: missing from keyset")
            continue
        dec = AES.new(key, AES.MODE_ECB).decrypt(t["encrypted_title_key"]).hex()
        label = "primary" if idx == primary else "alt"
        print(f"{name:14s}: {dec}   ({label})")

    print("Note: the raw encrypted block above is what the hactool build used in --titlekey; "
          "do not pass a pre-decrypted value unless your tool explicitly documents that.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
