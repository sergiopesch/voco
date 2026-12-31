"""Terminal target that also says when its window gets and loses the keyboard: like term.py it logs every byte with the
time, and it asks the terminal for focus reports (CSI ? 1004 h), which it logs as {"w": ..., "f": 1 or 0}."""
import json, os, re, sys, termios, time, tty
old = termios.tcgetattr(0)
tty.setraw(0); os.write(1, b"READY\r\n\x1b[?1004h")
rest = ""
with open("/tmp/lab-term.jsonl", "a", buffering=1) as f:
    try:
        while b := os.read(0, 65536):
            now, text = time.time(), rest + b.decode("utf-8", "replace"); rest = ""
            for part in re.split(r"(\x1b\[[IO])", text):
                if part in ("\x1b[I", "\x1b[O"): f.write(json.dumps({"w": now, "b": "", "f": int(part == "\x1b[I")}) + "\n")
                elif part: f.write(json.dumps({"w": now, "b": part}) + "\n"); os.write(1, part.encode().replace(b"\x1b", b"^["))
    finally: os.write(1, b"\x1b[?1004l"); termios.tcsetattr(0, termios.TCSANOW, old)
    sys.exit(0)
