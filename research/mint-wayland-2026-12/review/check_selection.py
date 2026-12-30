"""Check the recorded races. Fresh trials may differ when the scheduler changes."""

from collections import Counter
from pathlib import Path
import csv

DATA = Path(__file__).resolve().parent / "selection"
CONTROL = {"primary", "clipboard", "pre_insert_primary", "targets"}
COMPETING = {"other_primary", "other_clipboard", "timestamp"}
OTHER = {"no_owner", "late_manager", "no_manager", "no_read"}


def audit(name):
    with (DATA / name).open() as source:
        trials = list(csv.DictReader(source))
    cases = CONTROL | COMPETING
    if name != "muffin.csv":
        cases |= OTHER
    if Counter(t["case"] for t in trials) != {k: 3 for k in cases}:
        raise ValueError(f"Unexpected cases in {name}")
    wrong = 0
    for t in trials:
        case = t["case"]
        result = t["target"].split("@")[0]
        if case in COMPETING:
            if result not in {"A", "B"} or not t["observer"].startswith("A@"):
                raise ValueError(t)
            if t["transaction_read"] not in {"primary", "clipboard"} or int(t["settle_ms"]):
                raise ValueError(t)
            wrong += result == "B"
        elif result != ("-" if case in {"no_read", "no_owner"} else "A"):
            raise ValueError(t)
        if case == "no_manager" and (
            int(t["release_ms"]) < 1000 or t["transaction_read"] != "unobserved"
        ):
            raise ValueError(t)
    print(f"{name} — 12/12 controls got A, {wrong}/9 competing trials got B")
    return wrong


if __name__ == "__main__":
    if [audit("results.csv"), audit("replay.csv"), audit("muffin.csv")] != [8, 9, 9]:
        raise SystemExit("Revisit the recorded counts")
