"""Compare each VTE paste with the concurrent reader and inspect the order of requests."""
from pathlib import Path
import json
import sys


ROOT = Path(__file__).resolve().parent


def check(path):
    events = [json.loads(line) for line in path.read_text().splitlines()]
    inserts = [e for e in events if e["event"] == "Insert"]
    requests = [e for e in events if e["event"] == "request"]
    observers = [e for e in events if e["event"] == "observer"]
    results = [e for e in events if e["event"] == "pty"]
    compete = path.stem.startswith("race")
    if (not inserts or len(results) != len(inserts)
            or any(e["competitor"] != compete for e in inserts)
            or len(events) != len(inserts) * (4 if compete else 3)
            or [e["n"] for e in requests] != [e["n"] for e in inserts]
            or [e["n"] for e in observers] != [e["n"] for e in inserts if compete]):
        raise ValueError(f"Incomplete events for {path.name}")
    arrivals = [bytes.fromhex(e["hex"]) for e in results]
    observed = [bytes.fromhex(e["hex"]) for e in observers]
    for i, request in enumerate(requests):
        end = requests[i + 1]["t"] if i + 1 < len(requests) else float("inf")
        if not inserts[i]["t"] < request["t"] <= results[i]["t"] < end:
            raise ValueError(f"Ambiguous arrival at {request}")
        if compete and not inserts[i]["t"] <= observers[i]["t"] < request["t"]:
            raise ValueError(f"Observer out of order at {request}")
    overlaps = [i for i in range(len(inserts) - 1)
                if inserts[i + 1]["t"] < requests[i]["t"]]
    changes = [i for i, data in enumerate(observed) if data != arrivals[i]]
    print(path.name, len(inserts), "inserts", "overlap", overlaps,
          "observed", b"".join(observed) if compete else "-", "received", b"".join(arrivals))
    for i in changes:
        if i + 1 >= len(observed) or arrivals[i] != observed[i + 1]:
            raise ValueError(f"Unexpected replacement at {inserts[i]}")
    return len(inserts), bool(changes), bool(overlaps)


if __name__ == "__main__":
    n = 0
    totals = []
    for group in ("control", "race"):
        files = sorted(ROOT.glob(f"{group}-*.jsonl"))
        if len(files) != 5:
            raise ValueError("Expected five trials per group")
        cases = [check(path) for path in files]
        n += sum(size for size, _, _ in cases)
        changes = sum(changed for _, changed, _ in cases)
        overlaps = sum(overlap for _, _, overlap in cases)
        print(group, len(cases), "trials,", changes, "observed changes,", overlaps, "overlaps")
        totals.append((changes, overlaps))
    reports = [tuple(line.split()[1:]) for line in (ROOT / "keyboard.txt").read_text().splitlines()]
    if reports != [("42", "1"), ("110", "1"), ("110", "0"), ("42", "0")] * n:
        raise ValueError("The captured keyboard reports disagree with the Insert count")
    if "--strict" in sys.argv:
        if any(changes for changes, _ in totals):
            raise SystemExit("The terminal received different bytes from the observer")
    elif totals != [(0, 0), (5, 5)]:
        raise SystemExit("Recheck the recorded findings")
