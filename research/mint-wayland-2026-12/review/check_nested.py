"""Read archived results for f96254d1 only. No input events are sent."""

import ast
import collections
from pathlib import Path
import hashlib
import json
import sys

trace_root = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else Path(__file__).resolve().parent.parent
    / "validation"
    / "traces"
)
plans = {
    "letter-before": (14, "t", 50, 0, b"t\x1b[2~"),
    "letter-after": (14, "Shift_R", 62, 1, "Tb"),
    "switch-before": (8, "ISO_Next_Group", 50, 0, b"\x1b[2~"),
    "switch-after": (8, "Shift_R", 62, 1, "Nb"),
    "us-after": (8, "Shift_L", 50, 1, "Oa"),
    "delay45-before": (10, "Shift_L", 50, 0, b"\x1b[2~"),
    "delay45-after": (10, "Shift_L", 50, 1, "Rf"),
}
out = {}
if not __debug__:
    raise SystemExit("Run without -O to retain assertions")
for name, (n, key, code, ismod, payload) in plans.items():
    f = trace_root / (name + ".txt")
    data = f.read_bytes()
    chunks = []
    focus = collections.Counter()
    prev = -1
    for line in data.decode().splitlines():
        t, kind, *args = line.split()
        assert float(t) >= prev, (name, line)
        prev = float(t)
        if kind in ("focus-in-event", "focus-out-event"):
            focus[kind] += 1
            continue
        if kind == "key-press-event" and args[0] == str(code):
            chunks.append(dict(events=[], raw=b""))
        if kind == "pty":
            b = bytes.fromhex(args[0])
            assert ast.literal_eval(args[1]) == b, (name, line)
            chunks[-1]["raw"] += b
        else:
            chunks[-1]["events"].append((kind, *args[:2], int(args[2])))
    assert len(chunks) == n, (name, len(chunks), n)
    for i, c in enumerate(chunks, 1):
        assert [k[:3] for k in c["events"]] == [
            ("key-press-event", str(code), key),
            ("key-press-event", "118", "Insert"),
            ("key-release-event", "118", "Insert"),
            ("key-release-event", str(code), key),
        ], (name, i, c)
        assert c["events"][1][3] == ismod, (name, i, c)
        exp = (payload + f"{i:02}z").encode() if isinstance(payload, str) else payload
        assert c["raw"] == exp, (name, i, c, exp)
    out[name] = dict(
        sha256=hashlib.sha256(data).hexdigest(),
        gestures=n,
        firstKey=key,
        insertState=ismod,
        ptyHex=[c["raw"].hex() for c in chunks],
        **focus,
    )
print(json.dumps(out, indent=2))
