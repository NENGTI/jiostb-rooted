#!/usr/bin/env python3
"""envpatch.py — flip the u-boot 'lock' env variable on Amlogic/Jio STB env dumps.

Usage:
  envpatch.py inspect  <env_part.bin>
  envpatch.py unlock   <env_part.bin> <out.bin>     # lock=10100000 (unlocked)
  envpatch.py lock     <env_part.bin> <out.bin>     # lock=10001000-ish (relock, keeps original bits)
  envpatch.py verify   <env_part.bin>               # exit 0 iff both copies CRC-valid

Env layout (Amlogic u-boot, verified on JHS D200 v3):
  two redundant 64 KiB copies at 0x00000 and 0x10000.
  copy = [crc32-le over copy[4:0x10000]] [NUL-separated key=value pairs]
  lock bitmask (per JFC-Group Housekeeping-PoC):
    10101000 locked/unlockable · 10100000 UNLOCKED · bit4 = LOCK STATE, bit2 = unlockable
Only the first 0x20000 bytes are ever written out (the rest of the partition is unused).
"""
import struct
import sys
import zlib

COPY_SIZE = 0x10000
CRC_LEN = 4
LOCKED = "10101000"
UNLOCKED = "10100000"


def crc_of(copy: bytes) -> int:
    return zlib.crc32(copy[CRC_LEN:COPY_SIZE]) & 0xFFFFFFFF


def stored_crc(copy: bytes) -> int:
    return struct.unpack("<I", copy[:CRC_LEN])[0]


def get_var(copy: bytes, key: str):
    data = copy[CRC_LEN:]
    for kv in data.split(b"\x00"):
        if kv.startswith(key.encode() + b"="):
            return kv.split(b"=", 1)[1].decode("latin-1")
    return None


def set_var(copy: bytes, key: str, value: str) -> bytes:
    data = copy[CRC_LEN:]
    out, found = [], False
    for kv in data.split(b"\x00"):
        if kv.startswith(key.encode() + b"="):
            out.append(f"{key}={value}".encode())
            found = True
        else:
            out.append(kv)
    if not found:
        raise SystemExit(f"error: variable {key!r} not present in env copy")
    body = b"\x00".join(out)
    if len(body) > COPY_SIZE - CRC_LEN:
        raise SystemExit("error: env copy overflow")
    body = body.ljust(COPY_SIZE - CRC_LEN, b"\x00")
    new = struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF) + body
    return new


def load(path: str) -> bytes:
    with open(path, "rb") as f:
        d = f.read()
    if len(d) < 2 * COPY_SIZE:
        raise SystemExit(f"error: {path} too small ({len(d)} bytes)")
    return d


def check_copies(d: bytes) -> None:
    for i, base in enumerate((0, COPY_SIZE)):
        copy = d[base:base + COPY_SIZE]
        if stored_crc(copy) != crc_of(copy):
            raise SystemExit(
                f"error: copy {i} CRC invalid (stored={stored_crc(copy):#x} "
                f"calc={crc_of(copy):#x}) — refusing to operate on a corrupt env"
            )


def cmd_inspect(path: str) -> None:
    d = load(path)
    check_copies(d)
    for i, base in enumerate((0, COPY_SIZE)):
        copy = d[base:base + COPY_SIZE]
        print(f"copy{i} @{hex(base)}: crc={stored_crc(copy):#010x} OK  "
              f"lock={get_var(copy, 'lock')}  "
              f"EnableSelinux={get_var(copy, 'EnableSelinux')}")


def cmd_patch(path: str, out: str, unlocked: bool) -> None:
    d = load(path)
    check_copies(d)
    orig = get_var(d[:COPY_SIZE], "lock")
    if orig is None:
        raise SystemExit("error: no lock variable — wrong partition image?")
    new_val = UNLOCKED if unlocked else LOCKED
    if not unlocked:
        # relock: restore original bits with lock-state bit set (bit4=1)
        bits = list(orig)
        bits[4] = "1"
        new_val = "".join(bits)
    print(f"lock: {orig} -> {new_val}")
    if orig == new_val:
        print("nothing to do (already in target state); writing identical image")
    out_d = bytearray(d[:2 * COPY_SIZE])
    for base in (0, COPY_SIZE):
        out_d[base:base + COPY_SIZE] = set_var(bytes(out_d[base:base + COPY_SIZE]), "lock", new_val)
    # re-verify patched copies
    for i, base in enumerate((0, COPY_SIZE)):
        copy = bytes(out_d[base:base + COPY_SIZE])
        assert stored_crc(copy) == crc_of(copy), f"copy{i} CRC bug"
        assert get_var(copy, "lock") == new_val
    with open(out, "wb") as f:
        f.write(bytes(out_d))
    print(f"wrote {out} ({len(out_d)} bytes), both copies lock={new_val}, CRCs valid")


def cmd_verify(path: str) -> None:
    d = load(path)
    check_copies(d)
    l0 = get_var(d[:COPY_SIZE], "lock")
    l1 = get_var(d[COPY_SIZE:2 * COPY_SIZE], "lock")
    if l0 != l1:
        raise SystemExit(f"error: copies disagree ({l0} vs {l1})")
    print(f"OK: both copies CRC-valid, lock={l0} "
          f"({'UNLOCKED' if l0 == UNLOCKED else 'locked' if l0 and l0[4] == '1' else 'unknown'})")


def main() -> None:
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    cmd = sys.argv[1]
    if cmd == "inspect":
        cmd_inspect(sys.argv[2])
    elif cmd == "verify":
        cmd_verify(sys.argv[2])
    elif cmd in ("unlock", "lock"):
        if len(sys.argv) < 4:
            raise SystemExit("usage: envpatch.py unlock|lock <in.bin> <out.bin>")
        cmd_patch(sys.argv[2], sys.argv[3], unlocked=(cmd == "unlock"))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
