#!/usr/bin/env python3
"""TEST ONLY: do two GGUF files hold the same tensors?

  gguf_compare.py A.gguf B.gguf

Prints the metadata keys that differ, then compares every tensor's type, shape
and data bytes. Exits 0 only when both files name the same tensors and every
tensor's bytes are equal. The digest it prints for each file is the SHA-256 of
all tensor data in the order of the tensors' names, so two files with equal
tensors print the same digest whatever their metadata.
"""
import hashlib
import struct
import sys

SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
STRING, ARRAY = 8, 9
# Bytes of N elements, for the types these models use; Q8_0 is 34 bytes for each block of 32.
SIZES = {0: lambda n: 4 * n, 1: lambda n: 2 * n, 8: lambda n: n // 32 * 34, 24: lambda n: n, 25: lambda n: 2 * n,
         26: lambda n: 4 * n, 27: lambda n: 8 * n, 28: lambda n: 8 * n, 30: lambda n: 2 * n}
NAMES = {0: "F32", 1: "F16", 8: "Q8_0", 24: "I8", 25: "I16", 26: "I32", 27: "I64", 28: "F64", 30: "BF16"}


def header(stream):
    def unpack(fmt):
        return struct.unpack("<" + fmt, stream.read(struct.calcsize("<" + fmt)))[0]

    def string():
        return stream.read(unpack("Q"))

    def value(kind):
        if kind == STRING:
            return string()
        if kind == ARRAY:
            item, count = unpack("I"), unpack("Q")
            return [value(item) for _ in range(count)]
        return unpack(SCALARS[kind])

    if stream.read(4) != b"GGUF":
        raise SystemExit("not a GGUF file")
    version, tensors, entries = unpack("I"), unpack("Q"), unpack("Q")
    if version != 3:
        raise SystemExit(f"GGUF version {version}, expected 3")
    metadata = {}
    for _ in range(entries):
        key = string().decode()
        metadata[key] = value(unpack("I"))
    table = {}
    for _ in range(tensors):
        name = string().decode()
        dims = [unpack("Q") for _ in range(unpack("I"))]
        table[name] = (dims, unpack("I"), unpack("Q"))
    align = metadata.get("general.alignment", 32)
    return metadata, table, (stream.tell() + align - 1) // align * align


def tensors(path):
    """The file's metadata and, for each tensor, its shape, type and the SHA-256 of its bytes."""
    with open(path, "rb") as stream:
        metadata, table, base = header(stream)
        end = stream.seek(0, 2)
        offsets = sorted(offset for _, _, offset in table.values()) + [end - base]
        result, whole = {}, hashlib.sha256()
        for name in sorted(table):
            dims, kind, offset = table[name]
            count = 1
            for dim in dims:
                count *= dim
            size = SIZES[kind](count) if kind in SIZES else offsets[offsets.index(offset) + 1] - offset
            stream.seek(base + offset)
            data = stream.read(size)
            if len(data) != size:
                raise SystemExit(f"{path}: tensor {name} is truncated")
            result[name] = (dims, kind, hashlib.sha256(data).hexdigest())
            whole.update(data)
    return metadata, result, whole.hexdigest()


def short(value):
    text = repr(value)
    if len(text) <= 60:
        return text
    raw = value if isinstance(value, bytes) else repr(value).encode()
    return f"{len(value)} items or bytes, sha256 {hashlib.sha256(raw).hexdigest()[:16]}"


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    (meta_a, a, digest_a), (meta_b, b, digest_b) = tensors(sys.argv[1]), tensors(sys.argv[2])
    for key in sorted(set(meta_a) | set(meta_b)):
        if meta_a.get(key) != meta_b.get(key):
            left = short(meta_a[key]) if key in meta_a else "absent"
            right = short(meta_b[key]) if key in meta_b else "absent"
            print(f"metadata {key}: {left} | {right}")
    only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    shaped = [name for name in sorted(set(a) & set(b)) if a[name][:2] != b[name][:2]]
    differ = [name for name in sorted(set(a) & set(b)) if a[name][:2] == b[name][:2] and a[name][2] != b[name][2]]
    for label, names in (("only in the first", only_a), ("only in the second", only_b),
                         ("of another type or shape", shaped), ("with other bytes", differ)):
        if names:
            print(f"{len(names)} tensors {label}: {', '.join(names[:6])}{' ...' if len(names) > 6 else ''}")
    kinds = {}
    for dims, kind, _ in a.values():
        kinds[NAMES.get(kind, kind)] = kinds.get(NAMES.get(kind, kind), 0) + 1
    same = len(set(a) & set(b)) - len(shaped) - len(differ)
    print(f"tensors: {len(a)} and {len(b)}; equal in type, shape and bytes: {same}; types of the first: {kinds}")
    print(f"tensor data sha256: {digest_a} | {digest_b}")
    return 0 if not (only_a or only_b or shaped or differ) else 1


if __name__ == "__main__":
    sys.exit(main())
