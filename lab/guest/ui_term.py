"""Terminal target of the ui_* scenarios: as term.py, it logs every byte it is given, with the time of day; and it asks
the terminal to say when it gains or loses the keyboard focus (ESC [ I and ESC [ O), which are logged the same way."""
import json, os, time, tty
tty.setraw(0); os.write(1, b"\x1b[?1004hREADY\r\n")
with open("/tmp/lab-term.jsonl", "a", buffering=1) as f:
    while b := os.read(0, 65536):
        f.write(json.dumps({"t": time.time(), "b": b.decode("utf-8", "replace")}) + "\n")
        os.write(1, b.replace(b"\x1b", b"^["))
