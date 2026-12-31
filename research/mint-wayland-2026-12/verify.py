"""Check the saved December observations. Run without -O, even after a fix."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INSERT = b"\x1b[2~"


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def lines(name):
    return [json.loads(line) for line in read(name).splitlines()]


def terminal_bytes(row):
    mode, owners, gesture = row["mode"], row["owners"], row["gesture"]
    if gesture in ("insert", "earlyrelease", "group"):
        # In Readline we explicitly supplied Ctrl+G after quoted-insert.
        return b"\x07" if mode == "bash" else INSERT * row["count"]
    if gesture == "remap":
        return (b"t" + INSERT) * row["count"]
    if gesture == "shiftalone":
        return b""
    if gesture == "controlshiftv":
        if row["terminal"] == "xterm":
            return {"canonical": b"", "bash": b"\x07"}.get(mode, b"\x16")
        payload = {"both": b"ClipB", "same": b"SYNTH"}.get(owners, b"")
    else:
        assert gesture == "shift"
        payload = {"primary": b"PrimA", "both": b"PrimA", "same": b"SYNTH"}.get(
            owners, b""
        )
    if mode == "bracketed" and payload:
        return b"\x1b[200~" + payload + b"\x1b[201~"
    return payload


def terminals():
    rows = json.loads(read("terminal/trial3.json"))
    assert len(rows) == 112 and sum(r["count"] for r in rows) == 128
    for row in rows:
        assert bytes.fromhex(row["hex"]) == terminal_bytes(row), row
    for row in json.loads(read("terminal/tty-echo.json")):
        assert (
            bytes.fromhex(row["input_hex"]).replace(b"\x1b", b"^[").decode()
            == row["echo"]
        )
    print("112 terminal observations, 128 gestures and saved TTY echoes match")


def dictations():
    summaries = []
    editors = {}
    for row in json.loads(read("paste/dictations.json")):
        name, events = row["trial"], row["target"]
        keys = [list(map(int, s.split()[1:])) for s in row["emitted"]]
        assert keys == [[42, 1], [110, 1], [110, 0], [42, 0]] * 4, name
        ended = any(t["event"] == "dictation_stop_to_idle" for t in row["trace"])
        assert ended, name
        if name.startswith("entry-"):
            editors[name] = [s.split(" field ")[1] for s in events if " field " in s]
            continue
        data = b"".join(bytes.fromhex(s.split()[2]) for s in events if " pty " in s)
        states = [int(s.split()[-1]) for s in events if " key-press-event 118 " in s]
        summaries.append(
            {
                "trial": name,
                "paste_attempts": len(keys) // 4,
                "received_insert": len(states),
                "insert_with_shift": sum(state & 1 for state in states),
                "focus_out": sum("focus-out-event" in s for s in events),
                "esc_sequences": data.count(INSERT),
                "t_esc_sequences": data.count(b"t" + INSERT),
                "text": data.decode(),
                "end": ended,
            }
        )
        print(name, "Insert states", states, repr(data))
    assert len(summaries) == 6 and summaries == json.loads(
        read("paste/measurements.json")
    )
    assert editors.pop("entry-default")[-1] == "'Go do you hear? '"
    assert editors == {"entry-remap": [], "entry-switch": []}


def markers():
    rows = lines("paste/compare.jsonl") + lines("paste/repeat.jsonl")
    assert [r["marker"] for r in rows] == [
        f"{p}{i:02d}Z" for p in "QR" for i in range(30)
    ]
    field = read("paste/final-field.txt").split(" field '")[1].rstrip("'\n")
    assert field == "".join(r["marker"] for r in rows if r["applied"])
    for row in rows:
        events = row["seen"]
        assert row["received"] == any("key-press-event 118" in s for s in events)
        assert row["applied"] == any(
            " field " in s and row["marker"] in s for s in events
        )
        assert row["focus_changes"] == sum("focus-out-event" in s for s in events)
        if not row["received"]:
            restored = max(float(s.split()[0]) for s in events if "focus-in-event" in s)
            print(
                row["marker"],
                "focus returned after Insert (ms)",
                round(1000 * (restored - row["insert"]), 1),
            )
    for method, losses, misses in [
        ("wl-copy", 40, ["Q00Z", "R07Z"]),
        ("wl-wait", 40, []),
        ("xclip", 0, []),
    ]:
        group = [r for r in rows if r["method"] == method]
        assert len(group) == 20 and sum(r["focus_changes"] for r in group) == losses
        assert [r["marker"] for r in group if r["marker"] not in field] == misses
        print(method, 20 - len(misses), "of 20 delivered,", losses, "focus losses")


def shortcuts():
    for file in ("probe-1", "probe-2", "transition"):
        rows = {r["test"]: r for r in lines(f"shortcut/{file}.jsonl")}
        webkit = file == "transition"
        first, retry = rows["typed"], rows["retried" if webkit else "retry"]
        assert first["focus"] == "BODY" and not first["saves"]
        assert [e[-1 if webkit else 0] for e in retry["events"]] == ["BODY"] * 3 + [
            "INPUT"
        ] * 3
        patch = {"hotkey": "Ctrl+Alt+K"}
        assert retry["saves"] == ([patch] if webkit else [["saveConfigPatch", patch]])
        print(file, "BODY 0 saves, INPUT 1 save on retry")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions to check this evidence.")
    terminals()
    dictations()
    markers()
    shortcuts()
