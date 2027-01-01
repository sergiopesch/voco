"""Terminal target: raw tty; logs every byte it gets, with the time."""
import json, os, sys, termios, time, tty
tty.setraw(0); os.write(1, b"READY\r\n")
with open("/tmp/lab-term.jsonl", "a", buffering=1) as f:
    while b := os.read(0, 65536):
        f.write(json.dumps({"t": time.monotonic(), "b": b.decode("utf-8", "replace")}) + "\n")
        os.write(1, b.replace(b"\x1b", b"^["))
