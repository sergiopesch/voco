"""Recount native traces from the captured bytes, including duplicate and stray output."""

import ast
from collections import Counter
import csv
from pathlib import Path
import re
import sys

DATA = Path(__file__).resolve().parent.parent / "validation" / "native"
INSERT = b"\x1b[2~"
TOKEN = re.compile(rb"voco-(\d{3})\.")
SUMMARY = re.compile(
    r"([\w-]+): asked (\d+) dispatched (\d+) arrived (\d+) "
    r"missing (\[.*?\]) plain-insert (\d+) other (b.*)"
)


def count(path):
    calls, pty, fields = [], bytearray(), []
    focus_losses = 0
    for line in path.read_text().splitlines():
        if line.startswith("LAB "):
            _, index, outcome, *_ = line.split()
            if int(index) != len(calls) or outcome not in {"dispatched", "refused"}:
                raise ValueError(f"{path.name} has an unexpected call {line}")
            calls.append(outcome)
        elif " pty " in line:
            _, _, hex_bytes, literal = line.split(maxsplit=3)
            raw = bytes.fromhex(hex_bytes)
            if raw != ast.literal_eval(literal):
                raise ValueError(f"{path.name} disagrees on bytes in {line}")
            pty.extend(raw)
        elif " field " in line:
            fields.append(ast.literal_eval(line.split(" field ", 1)[1]).encode())
        elif line.endswith(" focus-out-event"):
            focus_losses += 1
    if not calls:
        return None
    if fields and pty:
        raise ValueError(f"Mixed targets in {path}")
    raw = fields[-1] if fields else bytes(pty)
    seen = list(map(int, TOKEN.findall(raw)))
    counts = Counter(seen)
    expected = list(range(len(calls)))
    if counts.keys() - set(expected):
        raise ValueError(f"Unexpected token in {path}")
    missing = [i for i in expected if not counts[i]]
    once = sum(c == 1 for c in counts.values())
    extra = len(seen) - len(counts)
    other = TOKEN.sub(b"", raw).replace(INSERT, b"")
    summary = (len(calls), calls.count("dispatched"), once, missing, raw.count(INSERT), other)
    exact = raw == b"".join(b"voco-%03d." % i for i in expected)
    return summary, [path.stem, *summary[:3], len(missing), extra,
                     summary[4], other.hex(), focus_losses, int(exact)]


def main():
    recorded = {
        name: (int(n), int(sent), int(once), ast.literal_eval(missing),
               int(inserts), ast.literal_eval(other))
        for name, n, sent, once, missing, inserts, other in
        SUMMARY.findall((DATA / "results.txt").read_text())
    }
    if len(recorded) != 70:
        raise ValueError("Expected 70 recorded native paste trials")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["trial", "asked", "dispatched", "once", "missing", "extra_copies",
                     "bare_inserts", "other_hex", "focus_losses", "exact_stream"])
    for path in sorted(DATA.glob("*.txt")):
        result = count(path)
        if result is None:
            continue
        summary, row = result
        if recorded.pop(path.stem) != summary:
            raise ValueError(f"Summary mismatch for {path.name}, observed {summary}")
        writer.writerow(row)
    if recorded:
        raise ValueError(f"Missing traces for {sorted(recorded)}")


if __name__ == "__main__":
    main()
